import re
import json
import asyncio
import hashlib
import redis.asyncio as redis  # <-- ДОБАВЛЕНО ДЛЯ КЭША
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, text, func, or_, case
from sqlalchemy.ext.asyncio import AsyncSession
from ..db import get_db
from ..schemas import SearchResponse, MaterialListOut
from ..models import Material
from ..config import settings # <-- ДЛЯ REDIS_URL
from ..ai_service import get_embedding, ask_gigachat, extract_search_keywords, reranker_model
from ..llm_client import provider_used
from ..services.chunk_filters import build_chunk_search_sql, build_search_filters, filter_levels
from ..services.material_types import normalize_material_type
from ..services.teacher_context import (
    build_teacher_context,
    detect_teachers,
    dossier_version,
    get_articles_for,
    load_dossier_by_pk,
    load_dossiers,
)

router = APIRouter(prefix="/search", tags=["search"])

# Инициализируем клиент Redis (он будет переиспользоваться)
redis_client = redis.from_url(settings.redis_url, decode_responses=True)


async def materials_version(db: AsyncSession) -> str:
    """Лёгкая версия готовых материалов для инвалидации кэша `/search/ai`.

    `count(*)` + `max(updated_at)` по `status='ready'`: после индексации нового
    PDF/DOCX (или переиндексации) версия меняется, и старый ответ из Redis
    (TTL 24 ч) больше не отдаётся — новый материал виден ИИ-поиску сразу.
    """
    row = (
        await db.execute(
            text(
                "SELECT count(*) AS cnt, "
                "coalesce(max(updated_at), 'epoch'::timestamptz) AS ts "
                "FROM materials WHERE status = 'ready'"
            )
        )
    ).one()
    return f"{row.cnt}:{int(row.ts.timestamp())}"

@router.get("", response_model=SearchResponse)
async def search(
    q: str = Query("", max_length=1000, description="query string"),
    discipline: str | None = None,
    type: str | None = None,
    course: int | None = Query(default=None, ge=1, le=6),
    institute: str | None = None,
    semester: int | None = Query(default=None, ge=1, le=12),
    teacher: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    offset = (page - 1) * page_size
    stmt = select(Material)

    # Тип нормализуем: «ДЗ»/«лаба»/«Лекция» → homework/lab/lecture; мусор → 400.
    normalized_type = None
    if type:
        normalized_type = normalize_material_type(type)
        if normalized_type is None:
            raise HTTPException(400, f"Unknown material type: {type}")


    if q.strip():
        clean_q = re.sub(r'[^\w\s]', '', q, flags=re.UNICODE)
        if clean_q.strip():
            search_query = " & ".join([f"{word}:*" for word in clean_q.split()])
            stmt = stmt.where(text("search_tsv @@ to_tsquery('russian', :q)").bindparams(q=search_query))

    filter_conditions = []
    score_expr = 0

    if discipline:
        cond = Material.discipline.ilike(f"%{discipline}%")
        filter_conditions.append(cond)
        score_expr += case((cond, 1), else_=0)
    if teacher:
        cond = Material.teacher.ilike(f"%{teacher}%")
        filter_conditions.append(cond)
        score_expr += case((cond, 1), else_=0)
    if institute:
        cond = Material.institute.ilike(f"%{institute}%")
        filter_conditions.append(cond)
        score_expr += case((cond, 1), else_=0)
    if course:
        cond = Material.course == course
        filter_conditions.append(cond)
        score_expr += case((cond, 1), else_=0)
    if semester:
        cond = Material.semester == semester
        filter_conditions.append(cond)
        score_expr += case((cond, 1), else_=0)
    if normalized_type:
        cond = Material.type == normalized_type
        filter_conditions.append(cond)
        score_expr += case((cond, 1), else_=0)

    fallback_message = None

    if filter_conditions:
        stmt = stmt.where(or_(*filter_conditions))
        stmt = stmt.add_columns(score_expr.label("match_score"))
        stmt = stmt.order_by(text("match_score DESC"), Material.created_at.desc())
        fallback_message = "Показаны наиболее подходящие варианты (не по всем фильтрам есть точное совпадение)."
    else:
        if q.strip() and clean_q.strip():
            stmt = stmt.order_by(text("ts_rank(search_tsv, to_tsquery('russian', :q)) DESC").bindparams(q=search_query))
        else:
            stmt = stmt.order_by(Material.created_at.desc())

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await db.execute(count_stmt)).scalar_one()

    stmt = stmt.offset(offset).limit(page_size)
    results = (await db.execute(stmt)).all()
    
    items = []
    for row in results:
        m = row[0]
        items.append(
            MaterialListOut(
                id=m.id, title=m.title, teacher=m.teacher or "",
                discipline=m.discipline, institute=m.institute or "",
                type=m.type, tags=m.tags or [], score=m.score,
                course=m.course, downloads=m.downloads or 0,
                status=m.status or "ready", created_at=m.created_at,
            )
        )
    
    return SearchResponse(
        items=items, 
        total=total, 
        page=page, 
        page_size=page_size,
        message=fallback_message if total > 0 else "Совсем ничего не найдено 😔"
    )

@router.get("/ai")
async def ai_search(
    q: str = Query(..., description="Ваш вопрос"),
    institute_id: int | None = Query(default=None, ge=1),
    subject_id: int | None = Query(default=None, ge=1),
    teacher_id: int | None = Query(default=None, ge=1),
    material_type: str | None = Query(
        default=None, description="lecture|lab|test|exam|report|homework|coursework|other"
    ),
    db: AsyncSession = Depends(get_db),
):
    # Явные теги контекста: ветка дерева, в которой ищем (фундамент «Решить своё ДЗ здесь»).
    requested = build_search_filters(
        institute_id=institute_id,
        subject_id=subject_id,
        teacher_id=teacher_id,
        material_type=material_type,
    )
    if material_type and requested.material_type is None:
        raise HTTPException(status_code=400, detail=f"Unknown material type: {material_type}")

    # 0. Досье преподавателей и статьи (данные только из БД).
    # Явный teacher_id приоритетнее текстового автодетекта: досье грузится по PK.
    # Версия библиотеки считается ВСЕГДА: от неё зависит ключ кэша `/search/ai`
    # (после индексации нового материала старый ответ больше не отдаётся).
    library_ver = await materials_version(db)
    teachers_ctx: list[dict] = []
    articles: list[dict] = []
    dossier_ver = ""
    if settings.ai_teacher_context:
        try:
            dossier_ver = await dossier_version(db)
            if requested.teacher_id is not None:
                dossier = await load_dossier_by_pk(db, requested.teacher_id)
                teachers_ctx = [dossier] if dossier else []
            else:
                briefs = await detect_teachers(db, q)
                teachers_ctx = await load_dossiers(db, briefs)
            articles = await get_articles_for(db, q)
        except Exception as e:
            print(f"[search/ai] контекст знаний недоступен: {e}")

    # 1. ПРОВЕРКА КЭША REDIS (ключ включает фильтры дерева и версию досье)
    cache_key = (
        f"ai_answer:{hashlib.md5(q.lower().encode()).hexdigest()}:{requested.key()}"
    )
    # Библиотека (готовые материалы) и досье — обе версии в ключе: индексация
    # нового PDF или правка досье сразу инвалидируют ответ, а не через 24 часа.
    cache_key += f":lib{library_ver}"
    if dossier_ver:
        cache_key += f":d{dossier_ver}"

    try:
        cached = await redis_client.get(cache_key)
        if cached:
            print(f"DEBUG: Отдаем ответ из кэша для вопроса: '{q}'")
            return json.loads(cached)
    except Exception as e:
        print(f"Ошибка Redis (чтение): {e}")

    # 1. Расширяем запрос через GigaChat
    search_keywords = await extract_search_keywords(q)
    query_vector = await asyncio.to_thread(get_embedding, search_keywords)
    
    # 2. ЖЕСТКАЯ ОЧИСТКА ОТ СТОП-СЛОВ
    STOP_WORDS = {"что", "такое", "как", "где", "когда", "почему", "зачем", "это", "в", "на", "и", "с", "по", "для", "из", "от", "до", "не", "ни", "но", "или", "а", "же", "бы", "ли", "то", "так", "вы", "мы", "они", "она", "оно"}
    words = re.findall(r'[а-яА-ЯёЁa-zA-Z0-9]+', search_keywords.lower())
    fts_words = [w for w in words if w not in STOP_WORDS and len(w) > 2]
    if not fts_words:
        fts_words = [w for w in words if len(w) > 2]
        
    fts_query = " OR ".join(fts_words) if fts_words else "ничего"

    # 3. Ищем 20 кандидатов в ветке дерева; при пустом узком фильтре расширяем контекст.
    rows: list = []
    applied = requested
    context_fallback = "none" if requested.is_empty else "global"
    for level_filters, level_name in filter_levels(requested):
        sql_text, sql_params = build_chunk_search_sql(level_filters)
        attempt = await db.execute(
            text(sql_text), {**sql_params, "vec": str(query_vector), "fts_q": fts_query}
        )
        attempt_rows = attempt.all()
        if attempt_rows:
            rows = attempt_rows
            applied = level_filters
            context_fallback = level_name
            break
    if context_fallback != ("none" if requested.is_empty else "global"):
        print(f"DEBUG: фильтры дерева {requested.key()} → ступень {context_fallback}")

    applied_context = applied.as_dict()
    requested_context = requested.as_dict()

    # Заглушка только если пусты ВСЕ источники: чанки, досье преподавателей и статьи.
    if not rows and not teachers_ctx and not articles:
        return {
            "answer": "В базе нет информации по этому запросу.",
            "sources": [],
            "teachers": [
                {"id": t["id"], "full_name": t["full_name"], "aliases": t.get("aliases", [])}
                for t in teachers_ctx
            ],
            "knowledge_articles": [
                {"id": a["id"], "title": a["title"], "url": a["url"]} for a in articles
            ],
            "applied_context": applied_context,
            "requested_context": requested_context,
            "context_fallback": context_fallback,
            # LLM не вызывался — провайдера нет.
            "llm_provider": None,
        }

    # 4. МАГИЯ РЕРАНКЕРА (только если в библиотеке есть чанки)
    if rows:
        pairs = [[q, r.content] for r in rows]
        rerank_scores = await asyncio.to_thread(reranker_model.predict, pairs)
        reranked_rows = sorted(zip(rows, rerank_scores), key=lambda x: x[1], reverse=True)

        # Берем ТОП-3 (исправлен баг, раньше было 5)
        top_rows = [item[0] for item in reranked_rows[:3]]
        print(f"DEBUG: Реранкер отобрал 3 лучших куска из {len(rows)} кандидатов.")
    else:
        # Чанков нет, но есть досье/статьи: отвечаем по ним, без реранкера.
        reranked_rows = []
        top_rows = []
        print("DEBUG: чанков в библиотеке нет — отвечаем по досье преподавателей и статьям.")

    # 5. Формируем контекст и отправляем в GigaChat
    context_chunks = [
        f"Источник: {r.title}\nТекст фрагмента:\n{r.content}" 
        for r in top_rows
    ]
    
    for article in articles:
        context_chunks.append(f"Источник (статья): {article['title']}\n{article['snippet']}")

    teacher_ctx = build_teacher_context(teachers_ctx)
    answer = await ask_gigachat(q, context_chunks, extra_instructions=teacher_ctx or None)
    sources = list({r.title for r in top_rows})
    
    result = {
        "answer": answer,
        # Какой провайдер реально ответил в ЭТОМ запросе (contextvars — без гонки
        # между параллельными /search/ai): "deepseek" | "gigachat" | None.
        "llm_provider": provider_used(),
        "sources": sources,
        "teachers": [
            {"id": t["id"], "full_name": t["full_name"], "aliases": t.get("aliases", [])}
            for t in teachers_ctx
        ],
        "knowledge_articles": [
            {"id": a["id"], "title": a["title"], "url": a["url"]} for a in articles
        ],
        "applied_context": applied_context,
        "requested_context": requested_context,
        "context_fallback": context_fallback,
        # Служебный блок с сырыми чанками — только для отладки (AI_DEBUG_CONTEXT).
        "debug_context": [
            {
                "rerank_score": round(float(score), 4), 
                "text": r.content[:300]
            } for r, score in reranked_rows[:3]
        ] if settings.ai_debug_context else []
    }

    # 6. СОХРАНЯЕМ В КЭШ НА 24 ЧАСА (86400 секунд)
    try:
        await redis_client.set(cache_key, json.dumps(result), ex=86400)
    except Exception as e:
        print(f"Ошибка Redis (запись): {e}")

    return result