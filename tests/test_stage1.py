"""Yerel sınamalar. Ortak veritabanı veya uygulama başlangıç kodu kullanılmaz."""

import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from dotenv import dotenv_values
from flask import Flask
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

import setup_db
from extensions import db
from models import Session, SessionEvent, Station, Vehicle


class ConnectionTests(unittest.TestCase):
    template = (
        "postgresql+psycopg2://gridsync_kerem.abcdefghijklmnopqrst"
        "@aws-1-eu-west-1.pooler.supabase.com:5432/postgres"
    )

    def test_app_requires_postgresql(self):
        config_path = str(setup_db.ROOT / "config.py")
        # Gerçek .env dosyasını okumadan uygulamanın açılış ayarlarını sına.
        with patch("dotenv.load_dotenv"), patch.dict(os.environ, clear=True):
            for url in (None, "", "sqlite:///local.db", "mysql://localhost/dev"):
                with self.subTest(url=url):
                    if url is not None:
                        os.environ["DATABASE_URL"] = url
                    with self.assertRaisesRegex(RuntimeError, "PostgreSQL"):
                        run_path(config_path)
            os.environ["DATABASE_URL"] = self.template.replace("+psycopg2", "")
            config = run_path(config_path)["Config"]
            self.assertEqual(config.SQLALCHEMY_DATABASE_URI, self.template)
            options = config.SQLALCHEMY_ENGINE_OPTIONS["execution_options"]
            self.assertEqual(options["schema_translate_map"], {None: "gridsync"})

    def test_setup_checks_role_and_tls_before_granting_access(self):
        with patch.object(setup_db.psycopg2, "connect") as connect:
            with self.assertRaises(ValueError):
                setup_db.configure_access("postgresql://localhost/postgres")
            connect.assert_not_called()
            uri = setup_db.connection_url(self.template, "example@/#")
            cursor = connect.return_value.cursor.return_value.__enter__.return_value
            cursor.fetchone.return_value = None
            with self.assertRaises(ValueError):
                setup_db.configure_access(uri)
            cursor.execute.assert_called_once_with("SELECT current_user")
            self.assertEqual(connect.call_args.kwargs["sslmode"], "verify-full")
            self.assertEqual(connect.call_args.kwargs["sslrootcert"], setup_db.CA.as_posix())
            self.assertEqual(connect.call_args.kwargs["password"], "example@/#")
            connect.return_value.close.assert_called_once()

    def test_password_and_certificate_path_round_trip(self):
        password = "example:@ /?#%+ü'${TEST}"
        with patch.object(setup_db, "CA", Path("test dir/ca.crt")):
            url = make_url(setup_db.connection_url(self.template, password))
        self.assertEqual(url.password, password)
        self.assertEqual(url.query["sslmode"], "verify-full")
        self.assertEqual(url.query["sslrootcert"], "test dir/ca.crt")

    def test_reject_admin_wrong_host_and_transaction_pooler(self):
        for old, new in (("gridsync_kerem", "postgres"), ("5432", "6543"),
                         ("supabase.com", "supabase.com.example.org")):
            with self.subTest(new=new), self.assertRaises(ValueError):
                setup_db.connection_url(self.template.replace(old, new), "example")

    def test_save_settings_only_after_success(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / ".env"
            path.write_text(f"DATABASE_URL={self.template}\nJWT_SECRET_KEY=\n", encoding="utf8")
            original = path.read_bytes()
            with (
                patch.object(setup_db, "ENV", path),
                patch.object(setup_db, "prepare_certificate"),
                patch.object(setup_db.sys.stdin, "isatty", return_value=True),
                patch.object(setup_db, "getpass", return_value="example@/#"),
                patch.object(setup_db, "configure_access") as grant,
                patch("builtins.print"),
            ):
                grant.side_effect = ValueError("role mismatch")
                with self.assertRaises(ValueError):
                    setup_db.main()
                self.assertEqual(path.read_bytes(), original)
                grant.side_effect = None
                grant.return_value = "gridsync_kerem"
                setup_db.main()
                saved = dotenv_values(path)
                saved_url = saved.get("DATABASE_URL")
                if not saved_url:
                    self.fail("DATABASE_URL was not saved")
                self.assertEqual(make_url(saved_url).password, "example@/#")
                self.assertTrue(saved["JWT_SECRET_KEY"])
                setup_db.main()
                self.assertEqual(saved, dotenv_values(path))


class ModelTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        db.init_app(app)
        ctx = app.app_context()
        ctx.push()
        self.addCleanup(db.engine.dispose)
        self.addCleanup(ctx.pop)
        db.session.execute(db.text("PRAGMA foreign_keys = ON"))
        db.create_all()
        self.now = datetime.now(timezone.utc)
        db.session.add(Station(id="S1", name="Depot", rated_power_kw=22))
        db.session.flush()
        self.vehicle = Vehicle(
            plate_number="TEST-01", station_id="S1", required_energy_kwh=15,
            available_from=self.now, departure_time=self.now + timedelta(hours=2),
        )
        db.session.add(self.vehicle)
        db.session.commit()

    def add_stop(self):
        session = Session(
            id=uuid4(), station_id="S1", vehicle_id=self.vehicle.id,
            stopped_at=self.now + timedelta(hours=1), stop_meter_kwh=115,
        )
        db.session.add(session)
        db.session.flush()
        return session

    def test_stop_before_start_and_archive(self):
        session = self.add_stop()
        self.assertEqual(session.status, "PENDING")
        session.started_at, session.start_meter_kwh = self.now, 100
        self.vehicle.archived_at = self.now + timedelta(hours=3)
        db.session.commit()
        self.assertEqual(session.status, "CLOSED")
        self.assertEqual(session.stop_meter_kwh - session.start_meter_kwh, 15)
        self.assertEqual(session.vehicle_id, self.vehicle.id)

    def test_event_id_unique_across_sessions(self):
        first, second = self.add_stop(), self.add_stop()
        event_id = uuid4()

        def stop_event(session):
            return SessionEvent(
                session_id=session.id, event_id=event_id, event_type="STOP",
                meter_kwh=115, occurred_at=session.stopped_at,
            )

        db.session.add(stop_event(first))
        db.session.commit()
        db.session.add(stop_event(second))
        with self.assertRaises(IntegrityError):
            db.session.flush()
        db.session.rollback()
        self.assertEqual(db.session.query(SessionEvent).count(), 1)

    def test_inconsistent_meter_readings_rejected(self):
        session = self.add_stop()
        session.started_at, session.start_meter_kwh = self.now, 116
        with self.assertRaises(IntegrityError):
            db.session.flush()

    def test_foreign_key_and_departure_window(self):
        for field, value in (("station_id", "UNKNOWN"), ("departure_time", self.now)):
            with self.subTest(field=field):
                setattr(self.vehicle, field, value)
                with self.assertRaises(IntegrityError):
                    db.session.flush()
                db.session.rollback()
