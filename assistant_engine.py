"""Private project assistant. The model proposes work, the verifier evaluates observations."""
from __future__ import annotations

import json
import logging
import threading
import uuid
from collections import defaultdict
from contextlib import contextmanager
from urllib.parse import urlsplit

import audit
import assistant_prompt as prompt
import integrations
import verification
from workspace_store import Workspace

LOG = logging.getLogger("uvicorn.error")


class Busy(Exception):
    pass


class Assistant:
    def __init__(self, store, build_report):
        self.store = store
        self.build_report = build_report
        self.ws = Workspace(store)
        self.ws.init()
        self._locks = defaultdict(threading.RLock)
        self._calls = defaultdict(threading.Lock)
        with store._db(write=True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS assistant_sync ("
                       "project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,"
                       "run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE)")

    @contextmanager
    def exclusive(self, pid, wait=False):
        self.store.project(pid)
        lock = self._calls[pid]
        if not lock.acquire(blocking=wait):
            raise Busy("Дождитесь завершения запроса к ИИ в этом проекте.")
        try:
            yield
        finally:
            lock.release()

    def _sync(self, pid):
        """Backfill the most recent successful audit of pre-upgrade projects exactly once."""
        with self.store._db() as db:
            rid = db.execute("SELECT MAX(id) FROM runs WHERE project_id=? AND status='done'", (pid,)).fetchone()[0]
            last = db.execute("SELECT run_id FROM assistant_sync WHERE project_id=?", (pid,)).fetchone()
        if not rid or (last and last[0] >= rid):
            return rid
        report = self.store.run(rid)["report"]
        for item in verification.findings(report):
            self.ws.upsert_task(pid, {**item, "proof": item["detail"][:500]}, "audit", rid)
        for task in self.ws.audit_tasks(pid):
            if task["run_id"] == rid:
                continue
            verdict, proof = verification.verdict(task, report)
            status = task["status"]
            if verdict == "fixed":
                status = "done"
            elif verdict == "present" and status == "done":
                status = "todo"
            elif verdict == "unknown" and status == "done":
                # Preserve the last actual proof of a closed task.
                continue
            self.ws.update_task(pid, task["id"], dict(status=status, proof=proof, run_id=rid))
        with self.store._db(write=True) as db:
            db.execute("INSERT INTO assistant_sync VALUES(?,?) ON CONFLICT(project_id) DO UPDATE "
                       "SET run_id=excluded.run_id WHERE run_id<excluded.run_id", (pid, rid))
        return rid

    def state(self, pid):
        project = self.store.project(pid)
        with self._locks[pid]:
            rid = self._sync(pid)
            state = self.ws.state(pid)
            config = self.store.config(pid)
            state.update(events=self.ws.events(pid), focus=self.ws.focus(pid), run_id=rid, active_run=project["active_run"],
                         last_error_run=(project["last_run"] or {}).get("error") or "",
                         ready=bool(config.get("key") and config.get("folder")),
                         competitors=json.loads(config.get("competitors", "[]")))
            state["usage"]["busy"] = self._calls[pid].locked()
            return state

    def set_memory(self, pid, text):
        prompt.guard(self.store.config(pid), text)
        self.ws.save_memory(pid, text.strip())

    def connections(self, pid, patch):
        if any(patch.get(field) == "" for field in ("key", "folder")):
            # Reconnecting a model later must not silently resume paid background calls.
            settings = self.ws.state(pid)["settings"]
            if settings["auto"]:
                self.ws.settings(pid, False, settings["daily_limit"])
        self.store.update_config(pid, patch)

    def edit(self, pid, data, tid=None):
        prompt.guard(self.store.config(pid), data)
        with self._locks[pid]:
            self._sync(pid)
            if tid is None:
                return self.ws.upsert_task(pid, {**data, "key": "manual:" + uuid.uuid4().hex}, "manual")
            task = self.ws.task(pid, tid)
            if "status" in data and data["status"] != task["status"]:
                data["proof"] = "Статус изменён администратором вручную."
                data["run_id"] = None
            return self.ws.update_task(pid, tid, data)

    def competitor(self, pid, site, remove=False):
        project = self.store.project(pid)
        site = audit.clean_url(site)
        host = urlsplit(site).hostname.removeprefix("www.")
        if urlsplit(site).path != "/" or host == urlsplit(project["site"]).hostname.removeprefix("www."):
            raise ValueError("Введите домен другого сайта без пути.")
        def remaining():
            existing = json.loads(self.store.config(pid).get("competitors", "[]"))
            result = [c for c in existing if urlsplit(c["site"]).hostname.removeprefix("www.") != host]
            if len(result) >= 3 and not remove:
                raise ValueError("Можно сравнивать до трёх сайтов. Сначала удалите один из них.")
            return result
        remaining()
        if not remove:
            sample = audit.audit(site, project["region"], 1, home_only=True)
        with self._locks[pid]:
            values = remaining()
            if not remove:
                values.append(sample)
            self.store.update_config(pid, {"competitors": json.dumps(values, ensure_ascii=False)})

    def _prepare(self, pid, mode, text, task_id):
        project = self.store.project(pid)
        state = self.state(pid)
        config = self.store.config(pid)
        task = self.ws.task(pid, task_id) if task_id is not None else None
        messages = prompt.prepare(self.store, self.build_report, project, state, config, mode, text, task)
        return messages, state, config, task

    def preview(self, pid, mode, text, task_id):
        return self._prepare(pid, mode, text, task_id)[0]

    def chat(self, pid, mode, text, task_id=None, *, automatic_run=None):
        automatic = automatic_run is not None
        with self.exclusive(pid, wait=automatic):
            messages, state, config, task = self._prepare(pid, mode, text, task_id)
            rid = state["run_id"]
            if automatic and (automatic_run != rid or not state["settings"]["auto"]):
                return
            if not state["ready"]:
                raise ValueError("Заполните API-ключ и Folder ID в разделе «Интеграции».")
            if not self.ws.reserve(pid, rid, automatic):
                return
            try:
                settings = {k: config.get(k, "") for k in ("key", "folder", "model")}
                raw = integrations.complete(messages, settings, max_tokens=3200)
                answer, summary, tasks, focus = prompt.decode(raw, mode, state["tasks"])
                prompt.guard(config, [answer, summary, tasks])
                question = text.strip() or prompt.MODES[mode][0]
                if task:
                    question = f"№{task['id']} · {task['title']}\n{question}"
                if automatic:
                    question = f"Автоплан после проверки №{rid}"
                with self._locks[pid]:
                    self.ws.record(pid, rid, mode, question, answer, summary, proposals=tasks, focus=focus)
            except ValueError as exc:
                self.ws.fail(pid, str(exc)[:400])
                raise
            except Exception:
                msg = "Не удалось получить или записать ответ ИИ. Откройте историю и проверьте подключение."
                self.ws.fail(pid, msg)
                raise ValueError(msg) from None

    def after_run(self, pid, rid):
        """Never invalidate the original audit or contact a paid provider on a read."""
        try:
            with self._locks[pid]:
                latest = self._sync(pid)
                enabled = self.ws.state(pid)["settings"]["auto"]
            if enabled and latest == rid:
                self.chat(pid, "plan", "", automatic_run=rid)
        except ValueError as exc:
            self.ws.fail(pid, str(exc)[:400])
        except Exception as exc:
            LOG.error("Помощник после проверки %s (%s).", rid, type(exc).__name__)
            self.ws.fail(pid, "Не удалось обработать проверку. Сам отчёт доступен на вкладке «Обзор».")
