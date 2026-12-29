"""Kerem'in sayaç senaryosu. Yalnızca yerel test sunucusuna HTTP isteği gönderir."""

import json
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import uuid4

from flask import Flask
from werkzeug.serving import make_server

from simulator.session_outbox import SessionOutbox


def simulate_recovery(app: Flask, token: str, vehicle_id: int) -> dict:
    """Ölçümleri diske yaz, ilk yanıtı kaybet, kuyruğu tekrar açarak uzlaştır."""
    session_id = str(uuid4())
    start = dict(session_id=session_id, vehicle_id=vehicle_id, plan_version=1,
                 event_id=str(uuid4()), event_type="START", meter_kwh=100,
                 occurred_at="2026-12-25T16:00:00Z")
    stop = dict(start, event_id=str(uuid4()), event_type="STOP", meter_kwh=110,
                occurred_at="2026-12-25T17:00:00Z")

    # Aynı tek bağlantılı pg_temp test uygulaması kullanılır. Gerçek istemci,
    # sunucudan ayrı çalışır ve HTTP dışında veritabanına erişmez.
    with TemporaryDirectory() as folder, make_server("127.0.0.1", 0, app) as server:
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}

        def send(payload: dict, lose_reply=False) -> tuple[int, dict]:
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=15)) as client:
                client.request("POST", "/api/sessions/events", json.dumps(payload), headers)
                if lose_reply:
                    # İstek gönderildi. HTTP yanıtını okumadan bağlantıyı kapat.
                    raise ConnectionAbortedError("İstasyon ilk yanıtı alamadı")
                with client.getresponse() as response:
                    return response.status, json.load(response)

        path = Path(folder) / "station.sqlite"
        queue = SessionOutbox(path)
        # Bağlantı yokken iki ölçüm de istasyonda saklanır.
        queue.enqueue(start)
        queue.enqueue(stop)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            queue.flush(lambda payload: send(payload, lose_reply=True))
            recovered = SessionOutbox(path)
            if recovered.pending() != 2:
                raise RuntimeError("Onaysız olaylar istasyonda kayboldu")
            if recovered.flush(send) != 2 or recovered.pending() != 0:
                raise RuntimeError("Bekleyen olayların ikisi de onaylanmadı")
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=15)) as client:
                client.request("GET", "/api/sessions/" + session_id, headers=headers)
                with client.getresponse() as response:
                    detail = json.load(response)
            if (detail.get("status") != "CLOSED" or detail.get("energy_kwh") != 10
                    or [(e["event_id"], e["retry_count"]) for e in detail["events"]]
                    != [(start["event_id"], 1), (stop["event_id"], 0)]):
                raise RuntimeError("Kayıp yanıt sonrası sayaç sonuçları tutarsız")
        finally:
            server.shutdown()
            worker.join()
    return {"recoverySessionId": session_id, "recoveryStartId": start["event_id"],
            "recoveryStopId": stop["event_id"], "recoveryVehicleId": str(vehicle_id)}
