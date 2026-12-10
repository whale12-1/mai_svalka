from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .routers import materials, search, votes, auth, threads  # <-- Добавили threads
from .routers import directory, teachers, scraper_admin, ingest
from .routers import tree

app = FastAPI(title="Student Hub API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(materials.router)
app.include_router(search.router)
app.include_router(votes.router)
app.include_router(auth.router)
app.include_router(threads.router) # <-- Подключили
app.include_router(directory.router)   # справочники МАИ
app.include_router(teachers.router)    # досье преподавателей
app.include_router(scraper_admin.router)  # управление парсером и модерация
app.include_router(ingest.router)      # внутренний приём файлов от scraper
app.include_router(tree.router)        # дерево знаний: институт → предмет → преподаватель

@app.get("/health")
async def health():
    return {"ok": True}