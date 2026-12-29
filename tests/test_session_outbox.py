"""İstasyon yeniden açıldığında ve onay kaybolduğunda olayların korunması."""

import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from simulator.session_outbox import DeliveryError, SessionOutbox


def acknowledge(event: dict, retries: int = 0) -> tuple[int, dict]:
    return (200 if retries else 201), {
        "event_id": event["event_id"], "session": {"id": event["session_id"]},
        "duplicate": retries > 0, "retry_count": retries,
    }


class SessionOutboxTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "station" / "events.sqlite"
        self.queue = SessionOutbox(self.path)
        self.start = {
            "session_id": str(uuid4()), "event_id": str(uuid4()), "event_type": "START",
            "vehicle_id": 1, "meter_kwh": 100.125, "occurred_at": "2026-12-25T15:00:00Z",
        }
        self.stop = {**self.start, "event_id": str(uuid4()), "event_type": "STOP",
                     "meter_kwh": 118.125, "occurred_at": "2026-12-25T17:00:00Z"}

    def test_lost_ack_then_restart_replays_original_payload_in_order(self):
        self.queue.enqueue(self.stop)
        self.queue.enqueue(self.start)
        attempts = []

        def lost_ack(event):
            attempts.append(event.copy())
            event["meter_kwh"] = 0
            raise TimeoutError()

        self.assertEqual(self.queue.flush(lost_ack), 0)
        recovered = SessionOutbox(self.path)
        self.assertEqual(recovered.pending(), 2)

        def retry(event):
            attempts.append(event)
            return acknowledge(event, retries=1 if event == self.stop else 0)

        self.assertEqual(recovered.flush(retry), 2)
        self.assertEqual(attempts, [self.stop, self.stop, self.start])
        self.assertEqual(SessionOutbox(self.path).pending(), 0)

    def test_partial_delivery_only_retries_unconfirmed_events(self):
        self.queue.enqueue(self.start)
        self.queue.enqueue(self.stop)

        def disconnect(event):
            if event == self.stop:
                raise ConnectionError()
            return acknowledge(event)

        self.assertEqual(self.queue.flush(disconnect), 1)
        recovered = SessionOutbox(self.path)
        self.assertEqual(recovered.pending(), 1)

        def confirm_stop(event):
            self.assertEqual(event, self.stop)
            return acknowledge(event)

        self.assertEqual(recovered.flush(confirm_stop), 1)

    def test_errors_and_unrelated_acknowledgements_keep_the_head(self):
        self.queue.enqueue(self.start)
        self.queue.enqueue(self.stop)
        _, ack = acknowledge(self.start)
        for status, reply in (
            (409, {}), (503, {}), (201, {}), (200, ack),
            (201, dict(ack, event_id=self.stop["event_id"])),
            (201, dict(ack, session={"id": str(uuid4())})),
            (201, dict(ack, retry_count=1)), (201, dict(ack, duplicate=True)),
        ):
            with self.subTest(status=status, reply=reply):
                with self.assertRaises(DeliveryError):
                    self.queue.flush(lambda _: (status, reply))
                self.assertEqual(SessionOutbox(self.path).pending(), 2)

    def test_repeated_enqueue_conflict_and_unexpected_fields(self):
        self.queue.enqueue(self.start)
        self.queue.enqueue(dict(reversed(list(self.start.items()))))
        with self.assertRaises(ValueError):
            self.queue.enqueue(dict(self.start, meter_kwh=123))
        with self.assertRaises(ValueError):
            self.queue.enqueue(dict(self.stop, authorization="unwanted-header"))
        self.assertEqual(self.queue.pending(), 1)
        self.assertEqual(self.queue.flush(acknowledge), 1)
