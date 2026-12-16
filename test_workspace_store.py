"""The assistant store is exercised only against a temporary, synthetic database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from storage import Store
from workspace_store import Workspace


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.key = Fernet.generate_key()
        self.store = Store(Path(tmp.name) / "test.db", self.key)
        self.a, self.b = [self.store.save_project(dict(
            name=name, site=f"https://{name}.example.org", region="Любой",
            limit=5, daily=False, hour=1))["id"] for name in ("a", "b")]
        self.w = Workspace(self.store)
        self.w.init()

    def finish(self, pid, success=True):
        rid = self.store.enqueue(pid)
        self.assertEqual(self.store.claim()["id"], rid)
        self.store.finish(rid, {} if success else None, {}, None)
        return rid

    def test_existing_projects_and_restart(self):
        self.assertEqual(self.w.state(self.a), dict(
            messages=[], tasks=[], memory="", summary="",
            settings=dict(auto=False, daily_limit=5),
            usage=dict(today=0, last_error="", last_at=None)))
        with self.assertRaises(LookupError):
            self.w.state(999)
        self.w.save_memory(self.a, "Совет владельца")
        self.w.record(self.a, None, "chat", "Вопрос", "Ответ", "Цели")
        self.w.settings(self.a, True, 9)
        self.w.upsert_task(self.a, dict(key="key", title="Важное"), "manual")
        restarted = Workspace(Store(self.store.path, self.key))
        restarted.init()
        restarted.init()
        self.assertEqual(restarted.state(self.a), self.w.state(self.a))
        self.assertEqual(restarted.events(self.a), self.w.events(self.a))

    def test_chat_window_summary_errors_and_clear(self):
        self.w.save_memory(self.a, "Памятка")
        self.w.record(self.b, None, "chat", "Другое", "Сообщение", "Итог")
        other = self.w.state(self.b)
        self.w.reserve(self.a, None, False)
        self.w.fail(self.a, "Временная ошибка")
        self.assertEqual(self.w.state(self.a)["usage"]["last_error"], "Временная ошибка")
        for i in range(31):
            self.w.record(self.a, None, "chat", str(i), "Ответ", "Резюме" if i == 0 else None)
        state = self.w.state(self.a)
        self.assertEqual(state["summary"], "Резюме")
        self.assertEqual(state["usage"]["last_error"], "")
        self.assertEqual(len(state["messages"]), 60)
        self.assertEqual([m["text"] for m in state["messages"][::2]], list(map(str, range(1, 31))))
        self.assertEqual([m["role"] for m in state["messages"]], ["user", "assistant"] * 30)
        self.w.clear_chat(self.a)
        state = self.w.state(self.a)
        self.assertEqual((state["messages"], state["memory"], state["summary"]), ([], "Памятка", ""))
        self.assertEqual(state["usage"]["today"], 1)
        self.assertEqual(self.w.state(self.b), other)

    def test_private_text_and_project_binding(self):
        marker = "workspace-private-данные"
        self.w.save_memory(self.a, marker)
        self.w.record(self.a, None, "chat", marker, marker, marker)
        self.w.fail(self.a, marker)
        self.w.upsert_task(self.a, dict(key="number", title=marker, proof=marker), "ai")
        with self.store._db() as db:
            for table in ("assistant_state", "assistant_messages", "assistant_tasks", "assistant_events"):
                for row in db.execute("SELECT * FROM " + table):
                    for value in row:
                        if isinstance(value, bytes):
                            self.assertNotIn(marker.encode(), value)
                        else:
                            self.assertNotIn(marker, str(value))
        self.w.save_memory(self.b, "Другое")
        with self.store._db(write=True) as db:
            db.execute("UPDATE assistant_state SET memory=(SELECT memory FROM assistant_state "
                       "WHERE project_id=?) WHERE project_id=?", (self.a, self.b))
        with self.assertRaises(ValueError):
            self.w.state(self.b)

    def test_half_turn_and_orphaned_status_are_rolled_back(self):
        with patch.object(self.w, "_seal", side_effect=[b"partial", ValueError("encryption failed")]):
            with self.assertRaises(ValueError):
                self.w.record(self.a, None, "chat", "Вопрос", "Ответ", None)
        self.assertEqual(self.w.state(self.a)["messages"], [])
        task = self.w.upsert_task(self.a, dict(key="x", title="Контроль"), "manual")
        with patch.object(self.w, "_log", side_effect=ValueError("failed")):
            with self.assertRaises(ValueError):
                self.w.update_task(self.a, task["id"], {"status": "done"})
        self.assertEqual(self.w.task(self.a, task["id"]), task)

    def test_plan_counts_real_insertions_and_preserves_user_work(self):
        rid = self.finish(self.a)
        old = self.w.upsert_task(self.a, dict(key="same", title="Сделано", status="done"), "manual")
        proposal = dict(key="other", title="Заголовок", priority=1, due="2028-02-29", owner="Редактор",
                        detail="Проверить", check="Один H1", status="done", proof="Без подтверждения")
        proposals = [dict(key="same", title="Дубль"), proposal, proposal]
        self.w.record(self.a, rid, "plan", "Что дальше?", "План", "Цель", proposals=proposals)
        state = self.w.state(self.a)
        self.assertEqual(state["messages"][-1]["text"], "План\n\nНовых задач в плане — 1.")
        self.assertEqual(state["summary"], "Цель")
        new, closed = state["tasks"]
        self.assertEqual(closed, old)
        self.assertEqual((new["source"], new["run_id"], new["status"], new["proof"]), ("ai", rid, "todo", ""))
        for field in ("key", "title", "detail", "check", "priority", "owner", "due"):
            self.assertEqual(new[field], proposal[field])
        self.w.record(self.a, rid, "plan", "Повтор", "План", None, proposals=proposals)
        self.assertEqual(self.w.state(self.a)["messages"][-1]["text"], "План\n\nНовых задач в плане — 0.")
        self.assertEqual(len(self.w.events(self.a)), 2)

    def test_invalid_plan_rolls_back_tasks_history_and_dialog(self):
        proposals = [dict(key="valid", title="Сделать"), dict(key="bad", title="Ошибка", priority=42)]
        self.w.fail(self.a, "Тест")
        before = self.w.state(self.a)
        with self.assertRaises(ValueError):
            self.w.record(self.a, None, "plan", "Вопрос", "Ответ", "Резюме", proposals=proposals)
        self.assertEqual(self.w.state(self.a), before)
        self.assertEqual(self.w.events(self.a), [])

    def test_budget_is_shared_and_resets_at_moscow_midnight(self):
        rid = self.finish(self.a)
        self.assertFalse(self.w.reserve(self.a, rid, True))
        self.w.settings(self.a, True, 2)
        with patch("workspace_store._now") as clock:
            clock.return_value = datetime(2026, 1, 1, 20, 59, 59, tzinfo=timezone.utc)
            self.assertTrue(self.w.reserve(self.a, rid, True))
            self.w.fail(self.a, "Лимит провайдера")
            self.assertFalse(self.w.reserve(self.a, rid, True))
            self.assertTrue(self.w.reserve(self.a, rid, False))
            with self.assertRaises(ValueError):
                self.w.reserve(self.a, None, False)
            self.assertFalse(self.w.reserve(self.a, self.finish(self.a), True))
            self.assertEqual(self.w.state(self.a)["usage"]["today"], 2)
            self.assertEqual(self.w.state(self.b)["usage"]["today"], 0)
            clock.return_value = datetime(2026, 1, 1, 21, 0, tzinfo=timezone.utc)
            self.assertEqual(self.w.state(self.a)["usage"]["today"], 0)
            self.assertFalse(self.w.reserve(self.a, rid, True))
            self.assertTrue(self.w.reserve(self.a, None, False))
            self.assertEqual(self.w.state(self.a)["usage"]["today"], 1)

    def test_automatic_needs_successful_project_run(self):
        self.w.settings(self.a, True, 2)
        other = self.finish(self.b)
        failed = self.finish(self.a, success=False)
        queued = self.store.enqueue(self.a)
        for rid in (None, failed, queued, other, 999):
            self.assertFalse(self.w.reserve(self.a, rid, True))
        with self.assertRaises(LookupError):
            self.w.reserve(self.a, other, False)
        with self.assertRaises(LookupError):
            self.w.record(self.a, other, "chat", "Вопрос", "Ответ", None)
        with self.assertRaises(LookupError):
            self.w.upsert_task(self.a, dict(key="x", title="Вопрос"), "ai", other)
        self.assertEqual(self.w.state(self.a)["usage"]["today"], 0)

    def test_parallel_reservations_and_task_creation(self):
        rid = self.finish(self.a)
        self.w.settings(self.a, True, 4)

        def manual(_):
            try:
                return self.w.reserve(self.a, None, False)
            except ValueError as exc:
                self.assertIn("лимит", str(exc))
                return False

        def create(i):
            return self.w.upsert_task(self.a, dict(key="a", title=str(i)), "ai")

        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(sum(pool.map(lambda _: self.w.reserve(self.a, rid, True), range(8))), 1)
            self.assertEqual(sum(pool.map(manual, range(8))), 3)
            self.assertEqual(len({task["id"] for task in pool.map(create, range(8))}), 1)
        self.assertEqual(self.w.state(self.a)["usage"]["today"], 4)
        self.assertEqual(len(self.w.events(self.a)), 1)

    def test_user_edits_history_and_isolation(self):
        data = dict(key="same", title="Указать заголовок", url="https://a.example.org")
        t = self.w.upsert_task(self.a, data, "audit")
        tid = t["id"]
        self.w.upsert_task(self.b, data, "ai")
        with self.assertRaises(LookupError):
            self.w.task(self.b, tid)
        with self.assertRaises(LookupError):
            self.w.update_task(self.b, tid, {"status": "done"})
        with self.assertRaises(LookupError):
            self.w.update_task(self.a, tid, {"run_id": self.finish(self.b)})
        self.w.update_task(self.a, tid, dict(title="Новое", priority=1, due="2028-02-29", owner="Катя"))
        self.w.update_task(self.a, tid, dict(status="doing"))
        self.w.update_task(self.a, tid, dict(status="review"))
        self.w.update_task(self.a, tid, dict(status="review", proof="Проверить"))
        done = self.w.update_task(self.a, tid, dict(status="done", run_id=self.finish(self.a), proof="ОК"))
        self.assertEqual(self.w.update_task(self.a, tid, dict(status="done", proof="ОК")), done)
        self.assertEqual(self.w.upsert_task(self.a, data, "ai"), done)
        self.assertEqual(self.w.audit_tasks(self.a), [done])
        events = self.w.events(self.a)
        self.assertEqual([e["status"] for e in events], ["done", "review", "review", "doing", "todo"])
        self.assertEqual(events[0]["proof"], "ОК")
        self.assertEqual(events[-1]["title"], data["title"])
        self.assertEqual(len(self.w.events(self.b)), 1)
        dismissed = self.w.update_task(self.a, tid, dict(status="dismissed"))
        self.assertEqual(self.w.audit_tasks(self.a), [])
        self.assertEqual(self.w.upsert_task(self.a, data, "audit"), dismissed)

    def test_closed_window_does_not_hide_active_tasks_or_regressions(self):
        self.w.upsert_task(self.a, dict(key="active", title="В работе"), "manual")
        for i in range(102):
            self.w.upsert_task(self.a, dict(key=str(i), title="Архив", status="done"), "audit")
        tasks = self.w.state(self.a)["tasks"]
        self.assertEqual(len(tasks), 101)
        self.assertEqual(tasks[0]["key"], "active")
        self.assertEqual(tasks[1]["key"], "101")
        self.assertEqual(len(self.w.audit_tasks(self.a)), 102)
        self.assertEqual(len(self.w.events(self.a)), 30)
        self.assertEqual(len(self.w.events(self.a, 3)), 3)

    def test_invalid_inputs(self):
        for flag, limit in ((1, 5), (True, 0), (False, 21), (True, True), (False, 2.5)):
            with self.assertRaises(ValueError):
                self.w.settings(self.a, flag, limit)
        task = self.w.upsert_task(self.a, dict(key="x", title="Начать"), "ai")
        for fields in (dict(priority=True), dict(priority=4), dict(status="closed"), dict(owner=None),
                       dict(title=" "), dict(due="2026-02-29"), dict(due="20261201"), dict(due=None),
                       dict(key="new"), dict(url="new"), dict(source="audit")):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.w.update_task(self.a, task["id"], fields)
        self.assertEqual(self.w.task(self.a, task["id"]), task)


if __name__ == "__main__":
    unittest.main()
