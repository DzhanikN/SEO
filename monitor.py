"""Single durable FIFO worker. Scheduling and deduplication are handled by Store."""
from __future__ import annotations

import logging
import threading
from copy import deepcopy

import integrations
from assistant_engine import Assistant
from audit import audit
from storage import Store

LOG = logging.getLogger("uvicorn.error")


class Monitor:
    def __init__(self, store: Store, scan=audit, sync=integrations.sync):
        self.store = store
        self.assistant = Assistant(store, context)
        self.scan = scan
        self.sync = sync
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread = threading.Thread(target=self._loop, name="daily-monitor", daemon=True)

    def start(self):
        self.store.recover()
        self.thread.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        self.thread.join(timeout=3)

    def _loop(self):
        while not self.stop.is_set():
            self.wake.clear()
            try:
                if self.tick():
                    continue
            except Exception as exc:
                # Deliberately avoid logging external responses, settings or tokens.
                LOG.error("Ошибка очереди (%s), повтор через 15 секунд.", type(exc).__name__)
            self.wake.wait(timeout=15)

    def tick(self):
        self.store.schedule()
        job = self.store.claim()
        if not job:
            return False
        try:
            self._run(job)
        except Exception as exc:
            LOG.error("Проверка %s прервана (%s).", job["id"], type(exc).__name__)
            self.store.finish(job["id"], None, {}, "Ошибка обработки. Проверьте настройки проекта и повторите аудит.")
        return True

    def _run(self, job):
        project = self.store.project(job["project_id"])
        report, error = None, None
        try:
            report = self.scan(project["site"], project["region"], project["limit"])
        except ValueError as exc:
            error = str(exc)[:400]
        except Exception:
            error = "Не удалось проверить сайт. Проверьте его доступность и повторите попытку."
        try:
            config = self.store.config(project["id"])
            # Analytics adapters have no access to the AI key or private workspace.
            settings = {k: config.get(k, "") for k in ("wm_token", "counter_id", "metrika_token")}
            sources = self.sync(project["site"], settings) if any(settings.values()) else {}
        except Exception:
            sources = {"integrations": {"ok": False, "summary": "Не удалось прочитать настройки или получить данные Яндекса."}}
        if report and sources.get("webmaster", {}).get("ok"):
            # Aggregate statistics do not establish index status for individual URLs.
            for task in report["tasks"]:
                if task["title"] == "Проверить присутствие в поиске":
                    task["evidence"] = ["Есть сводка Яндекса. Статус каждого адреса нужно проверить отдельно."]
        self.store.finish(job["id"], report, sources, error)
        if report is not None:
            try:
                self.assistant.after_run(project["id"], job["id"])
            except Exception as exc:
                LOG.error("Помощник недоступен (%s). Отчёт сохранён.", type(exc).__name__)


def context(store, run, config):
    if run["status"] != "done" or not run["report"]:
        raise ValueError("Сначала дождитесь успешного завершения проверки.")
    report = deepcopy(run["report"])
    report["integrations"] = run["sources"]
    report["brief"] = config.get("brief", "")
    if any(config.get(k) and config[k] in report["brief"] for k in ("wm_token", "metrika_token", "key")):
        raise ValueError("Удалите сохранённый ключ из брифа проекта.")
    previous = store.previous_report(run["project_id"], run["id"])
    if previous:
        def urls(data, field):
            return sorted(item["url"] for item in data.get(field, []))
        report["previous"] = {
            "date": previous["date"], "pages_checked": len(previous["pages"]),
            "listed": previous["listed"] if previous.get("maps") else None,
            "urgent": sum(t.get("priority") == 1 for t in previous["tasks"]),
            "same_pages": urls(previous, "pages") == urls(report, "pages"),
            "same_maps": bool(previous.get("maps")) and urls(previous, "maps") == urls(report, "maps"),
        }
    return report


def generate(store, run, provider=integrations.advice):
    config = store.config(run["project_id"])
    report = context(store, run, config)
    if not config.get("key") or not config.get("folder"):
        raise ValueError("Заполните API-ключ и Folder ID в разделе «Интеграции».")
    settings = {k: config.get(k, "") for k in ("key", "model", "folder")}
    text = provider(report, settings)
    if not text or not text.strip():
        raise ValueError("Модель вернула пустой ответ.")
    store.set_advice(run["id"], text)
    return text
