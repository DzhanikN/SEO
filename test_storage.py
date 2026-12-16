"""Hermetic persistence checks with temporary SQLite files and synthetic accounts."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
from storage import Store


BASE = datetime(2026, 12, 16, 19, 10, tzinfo=timezone.utc)  # 22:10 Moscow
SAMPLE = dict(name="Тестовый проект", site="https://example.org/", region="Москва",
              client_id=None, limit=8, daily=False, hour=0)
PASSWORD = "пример-только-для-теста"


class StorageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.sqlite3"
        self.key = Fernet.generate_key()
        self.db = Store(self.path, self.key)
        # Only the test fixture lowers the PBKDF2 cost.
        rounds = patch("storage._ROUNDS", 1000)
        rounds.start()
        self.addCleanup(rounds.stop)

    def test_user_lifecycle(self):
        db = self.db
        self.assertFalse(db.has_admin())
        admin = db.create_user("Owner", PASSWORD, "admin")
        self.assertTrue(db.has_admin())
        self.assertEqual(set(admin), {"id", "login", "role", "disabled"})
        self.assertEqual(db.users(), [admin])
        for args in [("second", PASSWORD, "admin"), ("owner", PASSWORD, "client"),
                     ("client", "short", "client"), ("кириллица", PASSWORD, "client")]:
            with self.assertRaises(ValueError):
                db.create_user(*args)
        with self.assertRaises(ValueError):
            db.revoke_user(admin["id"])
        with self.assertRaises(ValueError):
            db.login("owner", "wrong")
        with patch("storage._now", return_value=BASE):
            token, user = db.login("oWnEr", PASSWORD)
            self.assertEqual(user, admin)
            self.assertEqual(db.session(token), admin)
            self.assertIsNone(db.session("mock"))
        with patch("storage._now", return_value=BASE + timedelta(hours=12)):
            self.assertIsNone(db.session(token))
        self.assertNotIn(PASSWORD.encode(), self.path.read_bytes())
        self.assertNotIn(token.encode(), self.path.read_bytes())

    def test_password_and_revocation(self):
        db = self.db
        uid = db.create_user("client", PASSWORD, "client")["id"]
        a = db.login("client", PASSWORD)[0]
        b = db.login("client", PASSWORD)[0]
        c = db.login("client", PASSWORD)[0]
        db.logout(c)
        self.assertIsNone(db.session(c))
        with self.assertRaises(ValueError):
            db.change_password(uid, PASSWORD + "x", current_password="wrong")
        with self.assertRaises(ValueError):
            db.change_password(uid, PASSWORD + "x", current_password=None)
        self.assertIsNotNone(db.session(a))
        self.assertTrue(db.check_password(uid, PASSWORD))
        db.change_password(uid, PASSWORD + "x", current_password=PASSWORD)
        self.assertFalse(db.check_password(uid, PASSWORD))
        self.assertIsNone(db.session(a))
        self.assertIsNone(db.session(b))
        token = db.login("client", PASSWORD + "x")[0]
        db.revoke_user(uid)
        self.assertTrue(db.users()[0]["disabled"])
        self.assertIsNone(db.session(token))
        self.assertFalse(db.check_password(uid, PASSWORD + "x"))
        with self.assertRaises(ValueError):
            db.change_password(uid, PASSWORD, current_password=PASSWORD + "x")
        with self.assertRaises(ValueError):
            db.login("client", PASSWORD + "x")
        db.change_password(uid, PASSWORD + "y")
        self.assertFalse(db.login("client", PASSWORD + "y")[1]["disabled"])
        self.assertIsNone(db.session(token))

    def test_access_scope(self):
        db = self.db
        admin = db.create_user("owner", PASSWORD, "admin")
        a = db.create_user("client1", PASSWORD, "client")
        b = db.create_user("client2", PASSWORD, "client")
        pid = db.save_project(SAMPLE)["id"]
        self.assertEqual(db.projects(a), [])
        with self.assertRaises(ValueError):
            db.save_project(dict(SAMPLE, client_id=admin["id"]), pid)
        new = dict(SAMPLE, client_id=a["id"])
        project = db.save_project(new, pid)
        db.save_project(dict(SAMPLE, site="https://example.net/", client_id=b["id"]))
        self.assertEqual(len(db.projects(admin)), 2)
        self.assertEqual(db.projects(a), [project])
        self.assertNotIn(project, db.projects(b))
        self.assertEqual(db.projects(dict(a, role="admin")), [project])
        for changed in [dict(new, client_id=b["id"]), SAMPLE, dict(new, site="https://example.net/")]:
            with self.assertRaises(ValueError):
                db.save_project(changed, pid)
        db.revoke_user(a["id"])
        self.assertEqual(db.projects(a), [])

    def test_config_integrity(self):
        db = self.db
        pid = db.save_project(SAMPLE)["id"]
        pid2 = db.save_project(SAMPLE)["id"]
        self.assertEqual(db.config(pid), {})
        db.update_config(pid, {"wm_token": "fake-token-123", "folder": "test-folder-123"})
        db.update_config(pid, {"folder": "", "counter_id": "12345"})
        with self.assertRaises(ValueError):
            db.update_config(pid, {"unknown": "1"})
        restored = Store(self.path, self.key)
        self.assertEqual(restored.config(pid), {"wm_token": "fake-token-123", "counter_id": "12345"})
        self.assertNotIn("encrypted", db.project(pid))
        self.assertEqual(db.config(pid2), {})
        self.assertNotIn(b"fake-token-123", self.path.read_bytes())
        with self.assertRaises(ValueError):
            Store(self.path, Fernet.generate_key())
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            conn.execute("UPDATE projects SET encrypted=(SELECT encrypted FROM projects WHERE id=?) "
                         "WHERE id=?", (pid, pid2))
        conn.close()
        with self.assertRaises(ValueError):
            db.config(pid2)

    def test_moscow_daily(self):
        db = self.db
        with patch("storage._now", return_value=BASE):
            p = db.save_project(dict(SAMPLE, daily=True))
            self.assertEqual(p["next_run"], "2026-12-16T21:00:00+00:00")
            db.schedule()
            self.assertIsNone(db.claim())
        with patch("storage._now", return_value=BASE + timedelta(days=4)):
            db.save_project(dict(SAMPLE, daily=True, region="Новый регион"), p["id"])
            db.schedule()
            db.schedule()
            self.assertEqual(db.project(p["id"])["next_run"], "2026-12-20T21:00:00+00:00")
            self.assertEqual(len(db.runs(p["id"])), 1)
        with patch("storage._now", return_value=BASE.replace(day=20, hour=21, minute=0)):
            db.schedule()
            self.assertEqual(db.project(p["id"])["next_run"], "2026-12-21T21:00:00+00:00")
            self.assertEqual(len(db.runs(p["id"])), 1)
            self.assertIsNone(db.save_project(SAMPLE, p["id"])["next_run"])

    def test_concurrent_worker_and_recovery(self):
        db = self.db
        pid = db.save_project(SAMPLE)["id"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = list(pool.map(db.enqueue, [pid] * 12))
            self.assertEqual(len(set(ids)), 1)
            jobs = list(pool.map(lambda _: db.claim(), range(8)))
        rid = ids[0]
        self.assertEqual([j for j in jobs if j], [{"id": rid, "project_id": pid}])
        self.assertEqual(db.enqueue(pid), rid)
        self.assertEqual(db.project(pid)["active_run"], rid)
        other = db.save_project(SAMPLE)["id"]
        next_id = db.enqueue(other)
        db.recover()
        self.assertEqual(db.claim()["id"], rid)
        result = {"listed": 42, "pages": [{}, {}], "tasks": [{"priority": 1}, {"priority": 2}]}
        db.finish(rid, result, {"test": True}, None)
        db.set_advice(rid, "Сводка")
        summary = db.runs(pid)[0]
        self.assertEqual(db.project(pid)["last_run"], summary)
        self.assertIsNone(db.project(pid)["active_run"])
        self.assertEqual((summary["listed"], summary["pages"], summary["urgent"]), (42, 2, 1))
        self.assertEqual(db.run(rid), dict(summary, report=result, sources={"test": True}, advice="Сводка"))
        self.assertEqual(db.claim()["id"], next_id)
        db.finish(next_id, None, {}, "Ошибка")
        self.assertEqual(db.run(next_id)["status"], "failed")
        with self.assertRaises(ValueError):
            db.set_advice(next_id, "test")
        with self.assertRaises(ValueError):
            db.finish(rid, None, {}, None)
        self.assertIsNone(db.claim())

    def test_missing(self):
        for method in ("run", "project", "runs", "config", "enqueue", "revoke_user"):
            with self.assertRaises(LookupError):
                getattr(self.db, method)(1234)
