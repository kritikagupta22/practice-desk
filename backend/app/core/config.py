from functools import lru_cache
from pathlib import Path
from typing import List
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Practice Desk"
    APP_ENV: str = "development"
    DEBUG: bool = False
    ENABLE_DEMO_SEED: bool = False
    SECRET_KEY: str = "dev-insecure-secret-change-in-production-32chars"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 720
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Database
    DATABASE_URL: str = "sqlite:///./practice_desk.db"

    # Redis & Celery
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"
    USE_IN_PROCESS_WORKER: bool = True
    IN_PROCESS_WORKER_CONCURRENCY: int = 1

    # Storage
    STORAGE_BACKEND: str = "local"
    LOCAL_STORAGE_PATH: str = "./storage_data"
    S3_BUCKET: str = "practice-desk-documents"
    S3_REGION: str = "us-east-1"
    S3_ENDPOINT_URL: str = ""
    S3_ACCESS_KEY_ID: str = ""
    S3_SECRET_ACCESS_KEY: str = ""

    # Limits & Fairness
    MAX_UPLOAD_FILE_SIZE_BYTES: int = 26_214_400  # 25 MB
    MAX_BATCH_FILES: int = 20
    MAX_DOCUMENTS_PER_WORKSPACE: int = 50
    MAX_PDF_PAGES: int = 100
    PER_FIRM_CONCURRENT_JOBS: int = 3
    JOB_MAX_RETRIES: int = 3
    JOB_RETRY_BACKOFF_BASE_SECONDS: int = 2

    # Extraction & OCR ("auto", "rapidocr", or "tesseract")
    OCR_ENGINE: str = "auto"
    TESSERACT_CMD: str = "tesseract"
    OCR_MIN_TEXT_CHARS_PER_PAGE: int = 80
    OCR_LANGUAGE: str = "eng"
    OCR_TIMEOUT_SECONDS: int = 60
    OCR_RENDER_DPI: int = 220
    OCR_MAX_IMAGE_DIM: int = 2600
    OCR_ORIENTATION_PROBE_DIM: int = 1000

    # Embeddings & Retrieval ("hash" for <=512 MB low-memory mode, "sentence_transformers" for full ML mode)
    EMBEDDING_BACKEND: str = "hash"
    EMBEDDING_MODEL_NAME: str = "all-MiniLM-L6-v2"
    EMBEDDING_DIM: int = 384
    RETRIEVAL_MODEL_VERSION: str = "hybrid-minilm-v1"
    CACHE_TTL_SECONDS: int = 300
    TOP_K_RETRIEVAL: int = 8

    # LLM
    LLM_PROVIDER: str = "extractive_fallback"
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"
    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    LLM_TIMEOUT_SECONDS: int = 30

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _clean_cors(cls, v: str) -> str:
        return v or "http://localhost:5173"

    @model_validator(mode="after")
    def _validate_production_secret(self):
        if self.APP_ENV.lower() == "production":
            if len(self.SECRET_KEY.encode("utf-8")) < 32:
                raise ValueError(
                    "SECRET_KEY must be at least 32 bytes long when APP_ENV=production"
                )
        return self

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def is_postgres(self) -> bool:
        return self.DATABASE_URL.startswith("postgresql")

    @property
    def storage_root(self) -> Path:
        p = Path(self.LOCAL_STORAGE_PATH)
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()
