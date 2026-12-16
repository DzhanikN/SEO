"""Exercise the real API, SQLite, cookie boundaries, scheduler and restarts offline."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import create_app
from app import ROOT, open_store, backup, server_origin
from monitor import Monitor, generate
from storage import Store


class ApplicationTests(unittest.TestCase):
    origin = "https://index.example.org"
    pw = "A_test_password_456"
    code = "temporaryCode"
    data = dict(name="Test", site="example.org", region="Без привязки к региону", daily=True, hour=10, limit=3)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.keys = self.dir / "secrets"
        self.db = open_store(self.dir, self.keys)
        self.fixture = json.loads((ROOT / "example.json").read_text(encoding="utf8"))
        self.worker = Monitor(self.db, scan=lambda *args: self.fixture)
        self.app = create_app(self.db, self.origin, self.code, self.worker, background=False)
        self.admin = self.browser()
        self.assertTrue(self.admin.get("/api/me").json()["setup"])
        self.owner = self.admin.post("/api/setup", json={"login":"director", "password":self.pw,
                                                          "setup_code":self.code}).json()["user"]

    def browser(self):
        c = TestClient(self.app, base_url=self.origin, headers={"Origin":self.origin})
        self.addCleanup(c.close)
        return c

    def customer(self, name):
        client = self.browser()
        data = dict(login=name, password=self.pw)
        created = self.admin.post("/api/users",json=data).json()
        self.assertEqual(client.post("/api/login",json=data).json()["user"], created)
        return client, created["id"]

    def test_clients_and_config(self):
        client, uid = self.customer("customer01")
        other, _ = self.customer("customer02")
        project = self.admin.post("/api/projects",json=dict(self.data,client_id=uid)).json()
        base = f"/api/projects/{project['id']}"
        for endpoint in (base, base+"/runs"):
            self.assertEqual(other.get(endpoint).status_code, 404)
        self.assertEqual(other.get("/api/projects").json(), [])
        self.assertEqual(client.get("/api/projects").json(), [project])
        self.assertEqual(client.get("/api/users").status_code,403)
        self.assertEqual(client.get(base+"/config").status_code,403)
        secret = "hidden-secret-token"
        response = self.admin.post(base+"/config",json={"key":secret,"folder":"my_folder"})
        self.assertTrue(response.json()["key"])
        self.assertNotIn(secret, response.text)
        self.assertNotIn(secret, self.admin.get(base+"/config").text)
        self.assertEqual(client.post(base+"/runs",json={}).status_code,403)
        rid = self.admin.post(base+"/runs",json={}).json()["id"]
        self.assertEqual(self.admin.post(base+"/runs",json={}).json()["id"],rid)
        self.worker.tick()
        path = f"/api/runs/{rid}"
        self.assertEqual(other.get(path).status_code,404)
        self.assertEqual(client.get(path).json()["status"], "done")
        self.assertEqual(client.post(path+"/advice",json={}).status_code,403)
        self.assertNotIn(secret,client.get(path).text)
        self.admin.post(f"/api/users/{uid}/revoke",json={})
        self.assertEqual(client.get(path).status_code,401)
        self.assertEqual(self.admin.post(base+"/config",json={"key":""}).json()["key"],False)

    def test_setup_and_credentials(self):
        self.assertEqual(self.admin.post("/api/setup",json={"login":"boss","password":self.pw,
                                                               "setup_code":self.code}).status_code,409)
        self.assertIn("/api/projects",self.admin.get("/api/openapi.json").json()["paths"])
        self.assertIn("AI Studio", self.admin.get("/guide").text)
        self.assertEqual(self.browser().get("/seo").status_code, 401)
        self.assertIn("Первая проверка сайта", self.admin.get("/seo").text)
        self.assertEqual(self.admin.post("/api/projects",json=self.data,headers={"origin":"https://other.org"}).status_code,403)
        self.assertEqual(self.admin.get("/api/me",headers={"host":"other.org"}).status_code,403)
        self.assertEqual(self.admin.post("/api/projects",json=dict(self.data,site="127.0.0.1")).status_code,400)
        self.assertEqual(self.admin.post("/api/projects",json=dict(self.data,limit=21)).status_code,422)
        self.assertEqual(self.admin.get("/api/me").json()["mode"],"server")
        uid = self.owner["id"]
        path = f"/api/users/{uid}/password"
        self.assertEqual(self.admin.post(path,json={"password":self.pw}).status_code,400)
        self.assertEqual(self.admin.post(path,json={"password":self.pw+"x","current_password":self.pw}).status_code,200)
        self.assertEqual(self.admin.get("/api/users").status_code,401)
        with self.assertRaises(ValueError):
            server_origin("http://example.org")
        self.assertEqual(server_origin(self.origin), self.origin)

    def test_scheduled_restart_and_ai(self):
        with patch("storage._now",return_value=datetime(2026,1,1,6,50,tzinfo=timezone.utc)):
            pid=self.db.save_project(self.data)["id"]
        self.db.update_config(pid,dict(folder="my_folder",key="demo_secret",wm_token="demo_oauth"))
        def stats(site, settings):
            self.assertNotIn("key",settings)
            return {"webmaster":{"ok":True,"searchable_pages_count":1,"summary":"one"}}
        self.worker.sync=stats
        with patch("storage._now",return_value=datetime(2026,1,3,7,5,tzinfo=timezone.utc)):
            self.assertTrue(self.worker.tick())
            self.assertFalse(self.worker.tick())
        self.assertEqual(len(self.db.runs(pid)),1)
        rid=self.db.runs(pid)[0]["id"]
        def model(report,settings):
            self.assertNotIn("wm_token",settings)
            self.assertEqual(report["integrations"]["webmaster"]["searchable_pages_count"],1)
            return "Result"
        self.assertIsNone(self.db.run(rid)["advice"])
        generate(self.db,self.db.run(rid),model)
        self.assertEqual(open_store(self.dir,self.keys).run(rid)["advice"],"Result")
        restored=Store(backup(self.dir),(self.keys/"master.key").read_bytes())
        self.assertEqual(restored.run(rid)["advice"],"Result")
        self.assertEqual(restored.config(pid)["key"],"demo_secret")
        self.assertIsNone(restored.session(self.admin.cookies.get("__Host-index")))
        with self.assertRaises(RuntimeError):
            open_store(self.dir,self.dir/"missing-key")

    def test_failed_check_keeps_history(self):
        pid=self.db.save_project(self.data)["id"]
        self.db.enqueue(pid)
        self.worker.tick()
        rid=self.db.enqueue(pid)
        self.worker.scan=lambda *args: (_ for _ in ()).throw(ValueError("Недоступно"))
        self.worker.tick()
        self.assertEqual(self.db.run(rid)["error"],"Недоступно")
        self.assertEqual([r["status"] for r in self.db.runs(pid)],["failed","done"])

    def test_json_bytes_and_brief_characters(self):
        pid = self.db.save_project(self.data)["id"]
        path = f"/api/projects/{pid}/brief"

        def send(body):
            return self.admin.post(path, content=body, headers={"Content-Type": "application/json"})

        for escaped in (True, False):
            for length, status in ((3000, 200), (3001, 422)):
                with self.subTest(escaped=escaped, length=length):
                    body = json.dumps({"text": "я" * length}, ensure_ascii=escaped).encode("utf-8")
                    self.assertEqual(send(body).status_code, status)
        body = b'{"text":"valid"}'.ljust(32768)
        self.assertEqual(send(body).status_code, 200)
        self.assertEqual(send(body + b" ").status_code, 413)

    @patch("integrations.http.client.HTTPSConnection")
    def test_brief_preview_and_history_scope(self, network):
        client, uid = self.customer("visitor")
        pid = self.db.save_project(dict(self.data,client_id=uid))["id"]
        second = self.db.save_project(dict(self.data,site="elsewhere.example"))["id"]
        path = f"/api/projects/{pid}/brief"
        secret = "test-demo-only-secret"
        self.db.update_config(pid, {"key":secret, "folder":"folder"})
        self.db.update_config(second, {"brief":"OTHER_PROJECT"})
        self.assertEqual(client.get(path).status_code,403)
        self.assertEqual(client.post(path,json={"text":"changed"}).status_code,403)
        self.assertEqual(self.admin.post(path,json={"text":secret}).status_code,400)
        self.assertEqual(self.admin.post(path,json={"text":"я"*3001}).status_code,422)
        brief = "Онлайн-курс. Цель — записаться. TEST_PROJECT"
        self.assertTrue(self.admin.get(path).json()["template"])
        self.admin.post(path,json={"text":brief})
        self.assertEqual(self.admin.get(path).json()["text"],brief)
        def completed(project, listed):
            rid = self.db.enqueue(project)
            self.db.claim()
            self.db.finish(rid,dict(self.fixture,listed=listed),{},None)
            return f"/api/runs/{rid}"
        first = completed(pid,3)
        completed(second,19)
        selected = completed(pid,4)
        completed(pid,30)
        self.assertEqual(client.get(selected+"/preview").status_code,403)
        self.assertNotIn("TEST_PROJECT",client.get(selected).text)
        self.assertNotIn("previous",json.loads(self.admin.get(first+"/preview").json()[1]["content"]))
        preview = self.admin.get(selected+"/preview").json()
        network.assert_not_called()
        self.assertEqual([m["role"] for m in preview],["system","user"])
        self.assertNotIn("OTHER_PROJECT",str(preview))
        self.assertNotIn(secret,str(preview))
        self.assertNotIn("TEST_PROJECT",preview[0]["content"])
        facts = json.loads(preview[1]["content"])
        self.assertEqual(facts["brief"],brief)
        self.assertEqual(facts["previous"]["listed"],3)
        self.assertEqual(facts["listed"],4)
        stub=network.return_value.getresponse.return_value
        stub.status=200
        stub.read.return_value=b'{"choices":[{"message":{"content":"ok"}}]}'
        self.assertEqual(self.admin.post(selected+"/advice",json={}).json(),{"answer":"ok"})
        self.assertEqual(json.loads(network.return_value.request.call_args.kwargs["body"])["messages"],preview)
        self.admin.post(path,json={"text":""})
        self.assertNotIn("brief",json.loads(self.admin.get(selected+"/preview").json()[1]["content"]))
