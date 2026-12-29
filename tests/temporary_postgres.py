"""Paralel testler için her çalıştırmada bağımsız, yerel bir PostgreSQL kümesi."""

import os
import secrets
import shutil
import socket
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest import SkipTest

from sqlalchemy.engine import URL


def _postgres_bin() -> Path:
    configured = os.environ.get("PG_BIN")
    if configured:
        folders = [Path(configured)]
    else:
        folders = []
        pg_ctl = shutil.which("pg_ctl")
        if pg_ctl:
            folders.append(Path(pg_ctl).parent)
        if os.name == "nt":
            folders.append(Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
                           / "PostgreSQL" / "18" / "bin")
    for folder in folders:
        if all(shutil.which(tool, path=str(folder)) for tool in ("postgres", "initdb", "pg_ctl")):
            return folder.resolve()
    raise SkipTest("Yerel PostgreSQL araçları bulunamadı. PG_BIN ile bin klasörünü belirtin.")


@contextmanager
def temporary_postgres() -> Iterator[URL]:
    binaries = _postgres_bin()
    # Kullanıcının PostgreSQL bağlantı ayarlarını ve veri dizinini devralma.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PG")}
    parent = Path(tempfile.gettempdir()).resolve()
    root = Path(tempfile.mkdtemp(prefix="gridsync-pg-", dir=parent))
    data = root / "data"
    password = secrets.token_urlsafe(32)
    pwfile = root / "password"

    def run(program: str, *args: str) -> None:
        # Windows'ta sunucu, pg_ctl'nin çıktı kanalını açık tutabilir.
        with (root / f"{program}.log").open("ab") as log:
            subprocess.run(
                [str(binaries / program), "-D", str(data), *args],
                cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=log,
                stderr=subprocess.STDOUT, check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

    safe_to_remove = True
    try:
        pwfile.write_text(password + "\n", encoding="ascii")
        run("initdb", "--no-locale", "--encoding=UTF8", "--no-sync",
            "--auth=scram-sha-256", "--username=gridsync_test", f"--pwfile={pwfile}")
        pwfile.unlink()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with (data / "postgresql.conf").open("a", encoding="ascii") as config:
            config.write(f"\nlisten_addresses = '127.0.0.1'\nport = {port}\nunix_socket_directories = ''\n")

        safe_to_remove = False
        try:
            run("pg_ctl", "-w", "-l", str(root / "postgres.log"), "start")
            yield URL.create("postgresql+psycopg2", username="gridsync_test", password=password,
                             host="127.0.0.1", port=port, database="postgres")
        finally:
            # Başlatma zaman aşımına uğrasa bile yalnız bu kümeyi durdur.
            if (data / "postmaster.pid").exists():
                run("pg_ctl", "-w", "-m", "fast", "stop")
                safe_to_remove = True
    finally:
        if (safe_to_remove and root.resolve() == root and root.parent == parent
                and root.name.startswith("gridsync-pg-")):
            shutil.rmtree(root)
