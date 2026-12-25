import os
from datetime import timedelta

from dotenv import load_dotenv

load_dotenv()


def postgresql_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    driver, separator, address = url.partition("://")
    if driver not in {"postgresql", "postgresql+psycopg2"} or not separator or not address:
        raise RuntimeError(
            "DATABASE_URL için bir PostgreSQL adresi gerekli. "
            ".env dosyasını kontrol et ve gerekiyorsa python setup_db.py çalıştır."
        )
    return "postgresql+psycopg2://" + address


class Config:
    SQLALCHEMY_DATABASE_URI = postgresql_url()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # Şemasız SQLAlchemy modelleri (User dahil) gridsync içinde çalışır.
    SQLALCHEMY_ENGINE_OPTIONS = {
        "execution_options": {"schema_translate_map": {None: "gridsync"}},
        "pool_pre_ping": True,
    }

    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "dev-only-insecure-secret-change-me-please")
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(
        minutes=int(os.getenv("JWT_ACCESS_TOKEN_MINUTES", "60"))
    )
