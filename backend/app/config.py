from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str
    redis_url: str
    minio_endpoint: str
    minio_public_endpoint: str = "localhost:9000"
    minio_access_key: str
    minio_secret_key: str
    minio_bucket: str = "materials"
    cookie_secure: bool = False

    # --- Подсистема сбора знаний (scraper) ---
    # Токен для внутреннего эндпоинта приёма найденных файлов.
    # Должен совпадать с SCRAPER_INGEST_TOKEN в сервисе scraper.
    scraper_ingest_token: str = "dev-ingest-token"
    # Адрес сервиса scraper для /scraper/health (docker-сеть).
    scraper_health_url: str = "http://scraper:9100/health"
    # Опциональный токен админских ручек. Пусто = проверка выключена (локалка/Swagger).
    admin_api_token: str | None = None
    # Подмешивать досье преподавателей в /search/ai.
    ai_teacher_context: bool = True

    # --- LLM-провайдер: deepseek (основной) | gigachat (резерв) ---
    # Смена значения подхватывается только после пересоздания контейнеров
    # (docker compose up -d backend worker), поэтому кэш HF живёт в named volume hf_cache.
    llm_provider: str = "gigachat"
    deepseek_api_key: str | None = None
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"
    # Таймаут одного HTTP-запроса к DeepSeek (сек). GigaChat SDK таймаутит сам.
    deepseek_timeout: float = 60.0

    class Config:
        env_file = ".env"

settings = Settings()