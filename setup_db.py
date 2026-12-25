"""GridSync geliştirici hesabını hazırlar. app.py çalıştırılmaz."""

import hashlib
import re
import secrets
import sys
from getpass import getpass
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import urlopen

import psycopg2
from dotenv import dotenv_values, set_key
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".env"
CA = ROOT / ".supabase-ca.crt"
CA_URL = "https://supabase-downloads.s3-ap-southeast-1.amazonaws.com/prod/ssl/prod-ca-2021.crt"
CA_SHA256 = "700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7"


def prepare_certificate():
    if CA.exists():
        data = CA.read_bytes()
    else:
        with urlopen(CA_URL, timeout=15) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != CA_SHA256:
        raise ValueError("Supabase kök sertifikasını doğrulayamadım.")
    if not CA.exists():
        CA.write_bytes(data)


def connection_url(raw_url, password):
    try:
        url = make_url(raw_url)
    except (ArgumentError, ValueError):
        raise ValueError("DATABASE_URL biçimini kontrol et.") from None
    role, _, project = (url.username or "").partition(".")
    if (
        url.drivername not in ("postgresql", "postgresql+psycopg2")
        or role not in ("gridsync_kerem", "gridsync_yunus")
        or not re.fullmatch(r"[a-z0-9]{20}", project)
        or not re.fullmatch(r"[a-z0-9-]+\.pooler\.supabase\.com", url.host or "")
        or url.port != 5432 or url.database != "postgres"
    ):
        raise ValueError("Session pooler adresini ve geliştirici rolünü kontrol et.")

    options = urlencode({"sslmode": "verify-full", "sslrootcert": CA.as_posix()})
    return (
        f"postgresql+psycopg2://{url.username}:{quote(password, safe='')}"
        f"@{url.host}:5432/postgres?{options}"
    )


def configure_access(uri: str) -> str:
    url = make_url(uri)
    if not url.username:
        raise ValueError("Bağlantı adresinde PostgreSQL rolü eksik.")
    role = url.username.partition(".")[0]
    sql = (ROOT / "sql" / "gridsync_access.sql").read_text(encoding="utf-8")
    conn = psycopg2.connect(
        host=url.host, port=url.port, dbname=url.database, user=url.username,
        password=url.password, connect_timeout=10,
        sslmode="verify-full", sslrootcert=CA.as_posix(),
    )
    try:
        with conn, conn.cursor() as cursor:
            cursor.execute("SELECT current_user")
            row = cursor.fetchone()
            if row is None or row[0] != role:
                raise ValueError("Bağlanan rol beklenen hesapla eşleşmiyor.")
            cursor.execute(sql)
    finally:
        conn.close()
    return role


def main():
    settings = dotenv_values(ENV, interpolate=False)
    raw_url = settings.get("DATABASE_URL")
    if not raw_url:
        raise ValueError("Önce .env dosyasındaki DATABASE_URL alanını hazırla.")
    if not sys.stdin.isatty():
        raise ValueError("Parolanın gizli kalması için komutu terminalde çalıştır.")

    # Önce adresi doğrula. Parola komut satırı argümanı veya SQL metni olmaz.
    connection_url(raw_url, "")
    prepare_certificate()
    password = getpass("Kendi GridSync rolünün parolası (gizli): ")
    if not password:
        raise ValueError("Parola boş olamaz.")
    uri = connection_url(raw_url, password)
    role = configure_access(uri)

    # Bağlantı ve izin işlemi başarılı olduktan sonra yerel ayarları kaydet.
    set_key(str(ENV), "DATABASE_URL", uri)
    if not settings.get("JWT_SECRET_KEY"):
        set_key(str(ENV), "JWT_SECRET_KEY", secrets.token_urlsafe(48))
    print(f"Bağlantı doğrulandı. {role} için gridsync izinleri ve .env hazır.")


if __name__ == "__main__":
    try:
        main()
    except psycopg2.Error as exc:
        code = exc.pgcode or "bağlantı"
        raise SystemExit(
            f"PostgreSQL hatası ({code}). Ağ, rol parolası ve şema izinlerini kontrol et."
        ) from None
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
