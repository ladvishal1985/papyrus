from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # PostgreSQL
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "papyrus"
    postgres_user: str = "papyrus"
    postgres_password: str = "papyrus"

    # Redis
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0

    # MinIO
    minio_endpoint: str = "http://localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_bucket_raw: str = "raw-uploads"
    minio_bucket_parsed: str = "parsed-docs"
    minio_bucket_summaries: str = "summaries"
    minio_bucket_vectors: str = "vectors"

    # Celery
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"

    # Streams
    stream_parse: str = "docs:parse"
    stream_summarize: str = "docs:summarize"
    stream_vectorize: str = "docs:vectorize"

    consumer_group_parser: str = "parser-workers"
    consumer_group_summarizer: str = "summarize-workers"
    consumer_group_vectorizer: str = "vectorize-workers"

    stream_block_ms: int = 5000

    # App
    log_level: str = "INFO"
    api_url: str = "http://localhost:8000"
    parser_backend: str = "pymupdf"   # options: pymupdf | docling

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg2://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def redis_url(self) -> str:
        return f"redis://{self.redis_host}:{self.redis_port}/{self.redis_db}"


settings = Settings()
