"""İstasyonun henüz onaylanmamış sayaç olayları için yerel, kalıcı FIFO kuyruğu."""

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from uuid import UUID


class DeliveryError(RuntimeError):
    """Sunucu olayı reddetti veya gönderilen olayla eşleşen bir onay vermedi."""


class SessionOutbox:
    """Her istasyon ayrı bir dosya ve tek bir gönderici kullanır."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS outbox (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    payload TEXT NOT NULL
                )
            """)

    def enqueue(self, payload: dict) -> None:
        """Aynı olay tekrar eklenebilir. Bekleyen kimliğin içeriği değiştirilemez."""
        # JWT ve HTTP başlıkları göndericide kalır.
        required = {"session_id", "event_id", "event_type", "vehicle_id", "meter_kwh", "occurred_at"}
        if not required <= payload.keys() or payload.keys() - required - {"plan_version", "station_id"}:
            raise ValueError("Geçersiz sayaç olayı alanları")
        event = payload.copy()
        for key in ("session_id", "event_id"):
            event[key] = str(UUID(str(event[key])))
        body = json.dumps(event, sort_keys=True, allow_nan=False)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            added = conn.execute(
                "INSERT INTO outbox(event_id, payload) VALUES (?, ?) ON CONFLICT(event_id) DO NOTHING",
                (event["event_id"], body),
            )
            if not added.rowcount:
                previous = conn.execute(
                    "SELECT payload FROM outbox WHERE event_id = ?", (event["event_id"],)
                ).fetchone()
                if previous[0] != body:
                    raise ValueError("Aynı event_id farklı içerikle bekliyor")

    def pending(self) -> int:
        with closing(sqlite3.connect(self.path)) as conn:
            return conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

    def flush(self, send: Callable[[dict], tuple[int, dict]]) -> int:
        """Sırayla teslim edilen olay sayısını döndürür.

        OSError aktarımı durdurur. HTTP hatası veya tutarsız onay DeliveryError
        üretir. Her iki durumda da ilk onaysız olay sonraki flush için korunur.
        """
        delivered = 0
        with closing(sqlite3.connect(self.path)) as conn:
            while row := conn.execute(
                "SELECT seq, event_id, payload FROM outbox ORDER BY seq LIMIT 1"
            ).fetchone():
                seq, event_id, body = row
                payload = json.loads(body)
                session_id = payload["session_id"]
                try:
                    status, ack = send(payload)
                except OSError:
                    break
                if status not in (200, 201):
                    raise DeliveryError(f"Sayaç olayı reddedildi (HTTP {status})")
                session = ack.get("session") if isinstance(ack, dict) else None
                retries = ack.get("retry_count") if isinstance(ack, dict) else None
                if not (
                    isinstance(session, dict) and session.get("id") == session_id
                    and ack.get("event_id") == event_id
                    and ack.get("duplicate") is (status == 200)
                    and type(retries) is int and (retries > 0 if status == 200 else retries == 0)
                ):
                    raise DeliveryError("Olay onayı eksik veya tutarsız")
                # Ağ çağrısı sırasında yazma kilidi tutulmaz. Her onay ayrı kaydedilir.
                with conn:
                    delivered += conn.execute("DELETE FROM outbox WHERE seq = ?", (seq,)).rowcount
        return delivered
