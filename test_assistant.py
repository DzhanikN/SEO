"""Private assistant integration tests. No requests to any external service."""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import audit
from api import create_app
from app import ROOT, open_store
from monitor import Monitor

ORIGIN = "https://index.example.org"
KEY = "test-project-api-key"
PROPOSAL = dict(title="Уточнить график работы", detail="Сверить с владельцем", check="График согласован",
                owner="Редактор", due="2099-02-01", priority=2, status="done", proof="untrusted")
REPLY = dict(answer="Проверьте раздел о компании.", summary="Решение владельца", tasks=[PROPOSAL, PROPOSAL])


def completion(response):
    return {"choices": [{"message": {"content": json.dumps(response, ensure_ascii=False)}}]}


class AssistantTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name)
        self.store = open_store(path, path / "keys")
        self.report = json.loads((ROOT / "example.json").read_text(encoding="utf-8"))
        self.report["pages"][0]["excerpt"] = "Короткий текст страницы"
        self.worker = Monitor(self.store, scan=lambda *args: deepcopy(self.report), sync=lambda *args: {})
        self.engine = self.worker.assistant
        app = create_app(self.store, ORIGIN, "code", self.worker, background=False)
        self.admin = TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN})
        self.addCleanup(self.admin.close)
        self.admin.post("/api/setup", json=dict(login="director", password="example_password23", setup_code="code")).raise_for_status()
        self.data = dict(name="Тест", site="https://example.org/", region="Любой регион", daily=False, hour=12, limit=8)
        self.pid = self.store.save_project(self.data)["id"]
        self.base = f"/api/projects/{self.pid}/assistant"
        self.store.update_config(self.pid, dict(key=KEY, folder="folder1", wm_token="demo_wm_other_token", brief="Для читателей"))
        calls = patch("integrations._call", return_value=completion(REPLY))
        self.network = calls.start()
        self.addCleanup(calls.stop)

    def post(self, action, expected=200, **params):
        response = self.admin.post(self.base + "/" + action, json=params)
        self.assertEqual(expected, response.status_code, response.text[:250])
        return response.json()

    def check(self):
        rid = self.store.enqueue(self.pid)
        self.assertTrue(self.worker.tick())
        return rid

    def state(self):
        response = self.admin.get(self.base)
        response.raise_for_status()
        return response.json()

    def test_isolated_chat_and_preview(self):
        self.assertFalse(self.state()["settings"]["auto"])
        self.post("memory", text="Продвигать справочник")
        self.post("memory", 400, text=KEY)
        self.post("chat", 400, text="  ")
        self.post("chat", 400, text="доступ " + KEY)
        self.post("tasks", 400, title="demo_wm_other_token")
        self.post("chat", 422, text="abc", system="do something")
        preview = self.post("preview", text="Помоги начать")
        self.network.assert_not_called()
        self.assertEqual(self.state()["usage"]["today"], 0)
        self.assertNotIn(KEY, str(preview))
        self.assertNotIn("demo_wm_other_token", str(preview))
        self.assertIn("Продвигать справочник", preview[1]["content"])
        state = self.post("chat", text="Помоги начать")
        self.assertEqual(preview, self.network.call_args.kwargs["payload"]["messages"])
        self.assertEqual(state["messages"][-1]["text"], REPLY["answer"])
        self.assertFalse(state["tasks"])  # model-supplied actions are ignored in chat
        self.assertEqual(state["summary"], REPLY["summary"])
        more = json.loads(self.post("preview", text="Что дальше?")[1]["content"])
        self.assertEqual(more["history"][0]["text"], "Помоги начать")
        self.assertEqual(more["summary"], REPLY["summary"])
        other = self.store.save_project(dict(self.data, site="https://other.org/"))["id"]
        scope = f"/api/projects/{other}/assistant"
        isolated = self.admin.post(scope + "/preview", json={"text": "с чего начать"}).json()
        self.assertNotIn("Продвигать справочник", str(isolated))
        self.assertNotIn("Помоги начать", str(isolated))
        self.assertEqual(self.admin.post(scope + "/chat", json={"mode": "plan"}).status_code, 400)
        cleared = self.post("clear")
        self.assertEqual(cleared["memory"], state["memory"])
        self.assertEqual(cleared["messages"], [])
        self.assertEqual(cleared["summary"], "")
        self.assertEqual(cleared["usage"]["today"], 1)

    def test_auto_plan_idempotence_budget_public_and_private(self):
        self.check()
        self.network.assert_not_called()
        self.post("memory", text="Это закрытый план")
        self.post("settings", auto=True, daily_limit=2)
        rid = self.check()
        self.engine.after_run(self.pid, rid)
        state = self.state()
        self.assertEqual(self.network.call_count, 1)
        self.assertIn("Автоплан", state["messages"][0]["text"])
        self.assertIn("Новых задач в плане — 1", state["messages"][1]["text"])
        ai, = [t for t in state["tasks"] if t["source"] == "ai"]
        self.assertEqual((ai["status"], ai["owner"], ai["proof"]), ("todo", "Редактор", ""))
        self.assertIsNone(self.store.run(rid)["advice"])
        self.post(f"tasks/{ai['id']}", status="review", owner="Владелец")
        self.network.return_value = {"choices": [{"message": {"content": "Публичный план"}}]}
        public = self.admin.post(f"/api/runs/{rid}/advice", json={})
        self.assertEqual(public.json()["answer"], "Публичный план")
        self.assertNotIn("Это закрытый план", str(self.network.call_args))
        self.assertNotIn("Короткий текст страницы", str(self.network.call_args))
        self.post("chat", 400, mode="plan")
        self.check()
        self.assertEqual(self.network.call_count, 2)
        self.assertEqual(self.state()["usage"]["today"], 2)
        self.post("settings", auto=False, daily_limit=3)
        self.network.return_value = completion(REPLY)
        updated = self.post("chat", mode="plan")
        self.assertIn("Новых задач в плане — 0", updated["messages"][-1]["text"])
        self.assertEqual(self.engine.ws.task(self.pid, ai["id"])["owner"], "Владелец")

    def test_observation_regression_omission_and_legacy_upgrade(self):
        # An installation with a successful report predating assistant tables.
        rid = self.store.enqueue(self.pid)
        self.store.claim()
        self.store.finish(rid, self.report, {}, None)
        task, = [t for t in self.state()["tasks"] if t["key"].startswith("noindex:")]
        tid = task["id"]
        path = f"tasks/{tid}"
        self.post(path, status="doing", owner="Специалист")
        self.post(path, 422, proof="Ложное доказательство")
        self.post(path, 422, run_id=rid)
        self.post(path, 400, due="2099-02-30")
        self.assertEqual(self.post("tasks", title="Проверить звонок")["tasks"][-1]["source"], "manual")
        page = self.report["pages"].pop(1)
        self.check()
        self.assertEqual(self.engine.ws.task(self.pid, tid)["status"], "doing")
        page["directives"] = ""
        self.report["pages"].append(page)
        self.check()
        self.assertEqual(self.engine.ws.task(self.pid, tid)["status"], "done")
        page["directives"] = "robots: noindex"
        self.check()
        current = self.engine.ws.task(self.pid, tid)
        self.assertEqual((current["status"], current["owner"]), ("todo", "Специалист"))
        self.post(path, status="dismissed")
        self.check()
        self.assertEqual(self.engine.ws.task(self.pid, tid)["status"], "dismissed")
        self.network.assert_not_called()

    def test_failed_model_does_not_break_audit(self):
        self.post("settings", auto=True, daily_limit=3)
        self.network.side_effect = RuntimeError("secret-response")
        rid = self.check()
        self.assertEqual(self.store.run(rid)["status"], "done")
        self.assertNotIn("secret-response", str(self.state()))
        self.assertTrue(self.state()["usage"]["last_error"])
        self.network.side_effect = None
        self.network.return_value = {"choices": [{"message": {"content": '{"answer":"partial'}}]}
        self.post("chat", 400, mode="plan")
        self.assertFalse(self.state()["messages"])
        self.assertEqual(self.state()["usage"]["today"], 2)
        self.worker.scan = lambda *args: (_ for _ in ()).throw(ValueError("Недоступно"))
        self.check()
        self.assertEqual(self.state()["last_error_run"], "Недоступно")
        self.assertEqual(self.network.call_count, 2)
        with self.engine.exclusive(self.pid):
            self.assertTrue(self.state()["usage"]["busy"])
            self.post("clear", 409)
            self.post("chat", 409, text="повтор")
        self.network.return_value = completion(REPLY)
        self.assertFalse(self.post("chat", text="попробовать снова")["usage"]["last_error"])

    def test_modes_and_competitor_home(self):
        self.check()
        task = self.state()["tasks"][0]
        for mode in ("explain", "developer", "fix", "content", "review", "clusters", "keywords", "monthly"):
            messages = self.post("preview", mode=mode, task_id=task["id"])
            facts = json.loads(messages[1]["content"])
            self.assertEqual(facts["selected_task"]["id"], task["id"])
            self.assertEqual(facts["command"], mode)
            self.assertIn("Короткий текст страницы", messages[1]["content"])
            if mode == "monthly":
                self.assertEqual(facts["period"]["successful"], 1)
        self.post("preview", 400, mode="competitors")
        self.post("competitors", 400, site="127.0.0.1")
        self.post("competitors", 400, site="www.example.org")
        self.post("competitors", 400, site="other.org/login")
        def get(url):
            if url.endswith("robots.txt"):
                return audit.Response(url, 404)
            return audit.Response(url, 200, "<title>Другой сайт</title><script>private</script><form>secret</form>"
                                  "<h1>Сервис</h1><p>Условия доставки test@example.org</p>")
        home = audit.audit("other.org", "Везде", get=get, pause=0, home_only=True)
        self.assertIn("Условия доставки", home["summary"])
        for word in ("private", "secret", "@"):
            self.assertNotIn(word, home["summary"])
        with patch("audit.audit", return_value=home) as scan:
            self.post("competitors", site="other.org")
            scan.assert_called_once_with("https://other.org/", self.data["region"], 1, home_only=True)
        self.assertIn("Другой сайт", str(self.post("preview", mode="competitors")))
        self.assertNotIn("Другой сайт", str(self.post("preview", mode="content")))
        self.assertEqual(self.post("competitors/remove", site="other.org")["competitors"], [])
        self.network.assert_not_called()

    def test_customer_cannot_access_private_workspace(self):
        self.assertIn("Первый сеанс", self.admin.get("/assistant-guide").text)
        who = dict(login="client01", password="client_password_12345")
        uid = self.store.create_user(who["login"], who["password"], "client")["id"]
        self.store.save_project(dict(self.data, client_id=uid), self.pid)
        rid = self.check()
        self.post("chat", text="приватное сообщение")
        tid = self.state()["tasks"][0]["id"]
        other = self.store.save_project(dict(self.data, site="https://other.org/"))["id"]
        path = f"/api/projects/{other}/assistant"
        self.assertEqual(self.admin.post(path + "/preview", json={"mode": "review", "task_id": tid}).status_code, 404)
        self.assertEqual(self.admin.post(path + f"/tasks/{tid}", json={"status":"done"}).status_code, 404)
        self.admin.post("/api/login", json=who).raise_for_status()
        self.assertEqual(self.admin.get(self.base).status_code, 403)
        self.assertEqual(self.admin.get("/assistant-guide").status_code, 403)
        for endpoint in ("chat", "memory", "preview", "settings", "clear", "tasks", "competitors", f"tasks/{tid}"):
            self.post(endpoint, 403)
        run_response = self.admin.get(f"/api/runs/{rid}")
        run_response.raise_for_status()
        client_run = run_response.text
        for value in (KEY, "Короткий текст страницы", "приватное сообщение", REPLY["answer"]):
            self.assertNotIn(value, client_run)

    def test_focus_only_active_project_ids(self):
        task = self.post("tasks", title="Страница услуги", priority=3, owner="Отдел")["tasks"][0]
        other = self.store.save_project(dict(self.data, site="https://other.org/"))["id"]
        foreign = self.engine.edit(other, {"title":"Другое действие"})
        self.network.return_value = completion(dict(REPLY, focus=[foreign["id"], task["id"], task["id"], -4, "1"]))
        state = self.post("chat", mode="plan")
        suggestion, = [t for t in state["tasks"] if t["source"] == "ai"]
        self.assertEqual(state["focus"], [task["id"], suggestion["id"]])
        state = self.post(f"tasks/{task['id']}", status="done")
        self.assertEqual(state["focus"], [suggestion["id"]])
        self.assertEqual(self.engine.ws.task(self.pid, task["id"])["priority"], 3)
        self.assertEqual(self.engine.ws.focus(other), [])
        period = json.loads(self.post("preview", mode="monthly")[1]["content"])["period"]
        self.assertEqual(period["tasks_done_in_period_still_closed_by_source"], {"manual":1})

    def test_disconnect_disables_paid_followups(self):
        self.post("settings", auto=True, daily_limit=4)
        config = f"/api/projects/{self.pid}/config"
        self.admin.post(config, json=dict(key="")).raise_for_status()
        self.post("settings", 400, auto=True, daily_limit=4)
        self.admin.post(config, json=dict(key=KEY)).raise_for_status()
        self.check()
        self.network.assert_not_called()
        self.assertEqual(self.state()["settings"], dict(auto=False, daily_limit=4))
