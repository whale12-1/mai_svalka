"""Промпты GigaChat для классификатора и профилировщика."""
from __future__ import annotations

CLASSIFIER_SYSTEM = (
    "Ты — методист вуза (МАИ). Определяешь, является ли найденный файл учебным материалом.\n"
    "Отвечай СТРОГО одним JSON-объектом, без markdown и пояснений.\n"
    "Правила:\n"
    "1. Новости приёмной комиссии, реклама, расписания, приказы, вакансии, страницы оплаты, "
    "опросы, галереи и меню столовой — is_educational=false.\n"
    "2. Предмет выбирай ТОЛЬКО из предоставленного списка; если подходящего нет — "
    "canonical_subject='new_subject' и заполни new_subject_suggestion.\n"
    "3. Не выдумывай данные: неизвестные поля оставляй null.\n"
    "4. clean_title — короткое человеческое название без мусорных префиксов и расширения файла.\n"
    "5. material_type: 'дз' — домашние задания и домашние работы, 'курсовая' — курсовые "
    "работы и курсовые проекты; не путай их с 'типовик' (типовой расчёт) и 'контрольная'.\n"
    "6. Ответ — валидный JSON-объект по схеме ниже (слово JSON обязательно)."
)

CLASSIFIER_SCHEMA = (
    '{"is_educational": bool, "confidence": 0..1, '
    '"material_type": "конспект|контрольная|лаба|типовик|билеты|методичка|дз|курсовая|другое", '
    '"canonical_subject": "строка из списка или new_subject", '
    '"new_subject_suggestion": "строка|null", "course": 1..6|null, '
    '"institute_number": 1..12|null, "teacher_name": "ФИО|null", "clean_title": "строка"}'
)


def build_classifier_user(
    *,
    url: str,
    page_title: str,
    anchor_text: str,
    filename: str,
    mime: str,
    size_kb: int,
    subjects: list[str],
    context: str = "",
) -> str:
    subject_list = "\n".join(f"- {name}" for name in subjects) or "- (список пуст)"
    return (
        f"URL файла: {url}\n"
        f"Заголовок страницы: {page_title}\n"
        f"Текст ссылки: {anchor_text}\n"
        f"Имя файла: {filename}\n"
        f"Тип: {mime}, размер: {size_kb} КБ\n"
        f"Контекст страницы: {context[:800]}\n\n"
        f"СПИСОК ДОПУСТИМЫХ ПРЕДМЕТОВ:\n{subject_list}\n\n"
        f"СХЕМА ОТВЕТА:\n{CLASSIFIER_SCHEMA}"
    )


PROFILER_SYSTEM = (
    "Ты — аналитик студенческого сообщества МАИ. По официальной биографии преподавателя "
    "и отзывам студентов составь его досье. Отвечай СТРОГО одним JSON-объектом, без markdown.\n"
    "Правила:\n"
    "1. Не оскорбляй преподавателя и не выдумывай факты, которых нет в данных.\n"
    "2. Если данных мало — ставь confidence<=0.4 и заполняй поля осторожно.\n"
    "3. ai_assistant_instructions — 2–4 императивных пункта для ИИ-ассистента: как оформлять "
    "решение задач этого преподавателя, что обязательно писать, чего избегать, на что смотреть "
    "при подготовке к сдаче.\n"
    "4. nicknames — прозвища и сокращения, которыми студенты НАЗЫВАЮТ преподавателя "
    "(например «Чеча», «Михалыч»). Извлекай их ТОЛЬКО если они явно упомянуты в тексте "
    "отзывов; ничего не выдумывай. Если прозвищ нет — пустой список. Максимум 5 штук, "
    "только имя/прозвище, без пояснений и без слов «препод», «преподаватель», «дед».\n"
    "5. Пиши по-русски, кратко и по делу."
)

PROFILER_SCHEMA = (
    '{"teaching_style": "старая классическая школа|строгий теоретик|практик|лояльный|смешанный", '
    '"strictness_score": 1..5, "requirements_summary": "строка до 600 символов", '
    '"exam_tips": "строка до 600 символов", '
    '"ai_assistant_instructions": ["пункт", "пункт"], "nicknames": ["прозвище"], '
    '"confidence": 0..1}'
)


def build_profiler_user(
    *,
    full_name: str,
    department_code: str | None,
    academic_degree: str | None,
    bio: str | None,
    reviews: list[str],
) -> str:
    bio_text = (bio or "").strip()[:3000] or "(биография отсутствует)"
    reviews_text = "\n".join(
        f"{index}. {text[:500]}" for index, text in enumerate(reviews[:25], start=1)
    )[:4000] or "(отзывов нет)"
    return (
        f"ФИО: {full_name}\n"
        f"Кафедра: {department_code or 'неизвестна'}\n"
        f"Учёная степень/звание: {academic_degree or 'неизвестно'}\n\n"
        f"Официальная биография:\n{bio_text}\n\n"
        f"Отзывы студентов ({len(reviews)}):\n{reviews_text}\n\n"
        f"СХЕМА ОТВЕТА:\n{PROFILER_SCHEMA}"
    )


STUB_CLASSIFICATION = {
    "is_educational": True,
    "confidence": 0.9,
    "material_type": "методичка",
    "canonical_subject": "Математический анализ",
    "new_subject_suggestion": None,
    "course": 1,
    "institute_number": 8,
    "teacher_name": None,
    "clean_title": "Демонстрационная методичка",
}

STUB_PROFILE = {
    "teaching_style": "строгий теоретик",
    "strictness_score": 4.0,
    "requirements_summary": "Требует полного письменного обоснования решения и аккуратного оформления.",
    "exam_tips": "Повторить теорию по конспекту, быть готовым объяснить каждый шаг решения.",
    "ai_assistant_instructions": [
        "Оформляй решение по шагам с пояснением каждого перехода.",
        "Всегда указывай используемые теоремы и условия их применимости.",
        "Избегай громоздких выкладок: сначала общая схема, затем подстановка чисел.",
    ],
    # Stub ничего не выдумывает: прозвища берутся только из реальных отзывов.
    "nicknames": [],
    "confidence": 0.5,
}
