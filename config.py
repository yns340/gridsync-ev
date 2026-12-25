import os
from datetime import timedelta

from dotenv import load_dotenv

load_dotenv()


class Config:
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", "sqlite:///gridsync_dev.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    if SQLALCHEMY_DATABASE_URI.startswith(("postgresql://", "postgresql+")):
        # Şemasız SQLAlchemy modelleri (User dahil) gridsync içinde çalışır.
        SQLALCHEMY_ENGINE_OPTIONS = {
            "execution_options": {"schema_translate_map": {None: "gridsync"}},
            "pool_pre_ping": True,
        }

    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "dev-only-insecure-secret-change-me-please")
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(
        minutes=int(os.getenv("JWT_ACCESS_TOKEN_MINUTES", "60"))
    )
