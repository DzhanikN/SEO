"""Build the exact previewable private prompt and validate data proposed by the model."""
import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone

import integrations
import llm

MSK = timezone(timedelta(hours=3))
MODES = {
    "chat": ("Вопрос", "Ответь на вопрос, опираясь на данные проекта."),
    "plan": ("Составить план", "Составь рабочий план на ближайшие 7 дней. Проверь прошлые задачи и предложи новые карточки только при необходимости."),
    "explain": ("Объяснить проблему", "Объясни простыми словами, что обнаружено, чем это мешает и как перепроверить."),
    "fix": ("Предложить исправление", "Дай конкретное исправление, как вернуть исходное состояние и как проверить. Если нужны тексты страницы, напиши их отдельными строками Title: ..., Description: ..., H1: ... без Markdown."),
    "developer": ("ТЗ разработчику", "Напиши готовое задание разработчику с адресом, текущим и ожидаемым результатом, порядком работ, критериями приёмки и откатом."),
    "keywords": ("Подобрать запросы", "Предложи поисковые фразы по намерению посетителя, географии и страницам. Отметь, какие проверить в Вордстате."),
    "clusters": ("Сгруппировать запросы", "Сгруппируй переданные фразы по намерению, сопоставь с URL и отметь пробелы. Явно пометь предложенные тобой фразы."),
    "content": ("Подготовить текст", "Разбери доступный фрагмент и подготовь оригинальный текст под потребность посетителя. Дай отдельными строками Title: ..., Description: ..., H1: ... без Markdown, затем текст и призыв к действию."),
    "competitors": ("Сравнить конкурентов", "Сравни загруженные главные страницы с нашей по тексту, заголовкам и задачам посетителя. Назови конкретные пробелы с примерами. Позиции в выдаче неизвестны."),
    "review": ("Проверить выполнение", "Сверь критерии готовности с доказательствами, укажи изменения, просрочки, пробелы, следующий шаг. Укажи, что нужно подтвердить вручную."),
    "monthly": ("Отчёт за 30 дней", "Составь готовый черновик для заказчика за последние 30 дней. Используй период period, даты замеров, изменения, выполненные задачи, оставшиеся риски и план. Отдели старые данные за пределами периода."),
}


def guard(config, value):
    if isinstance(value, dict):
        for item in value.values():
            guard(config, item)
    elif isinstance(value, list):
        for item in value:
            guard(config, item)
    elif isinstance(value, str) and any(config.get(k) and config[k] in value for k in ("key", "wm_token", "metrika_token")):
        raise ValueError("В данных обнаружен сохранённый ключ или токен. Удалите его из текста.")


def compact(task):
    return {k: task[k][:n] if n else task[k] for k, n in (
        ("id", 0), ("title", 160), ("url", 240), ("priority", 0), ("source", 0), ("status", 0),
        ("owner", 80), ("due", 0), ("proof", 180), ("check", 140), ("run_id", 0)) if task.get(k)}


def period(store, pid, today, events):
    since = datetime.combine(today - timedelta(days=29), datetime.min.time(), MSK).astimezone(timezone.utc)
    start = since.isoformat(timespec="seconds")
    with store._db() as db:
        rows = db.execute("SELECT id,created_at,status,pages,urgent FROM runs WHERE project_id=? AND "
                          "created_at>=? AND status IN ('done','failed') ORDER BY id", (pid, start)).fetchall()
        completed = db.execute("SELECT t.source,COUNT(*) FROM assistant_tasks t WHERE t.project_id=? "
                               "AND t.status='done' AND EXISTS (SELECT 1 FROM assistant_events e "
                               "WHERE e.project_id=t.project_id AND e.task_id=t.id AND e.status='done' "
                               "AND e.created_at>=?) GROUP BY t.source", (pid, since.isoformat(timespec="microseconds"))).fetchall()
    successful = [dict(r) for r in rows if r["status"] == "done"]
    samples = []
    for entry in (successful if len(successful) <= 2 else [successful[0], successful[-1]]):
        run = store.run(entry["id"])
        facts = integrations._facts(dict(run["report"], integrations=run["sources"]))
        samples.append({**entry, **{k: facts[k] for k in ("webmaster", "metrika", "maps_read", "listed", "date") if k in facts}})
    return dict(first_day=(today - timedelta(days=29)).isoformat(), last_day=today.isoformat(),
                successful=len(successful), failed=len(rows)-len(successful), samples=samples,
                tasks_done_in_period_still_closed_by_source=dict(completed),
                recent_events=[event for event in events if datetime.fromisoformat(event["created_at"]) >= since][:35])


def prepare(store, build_report, site, state, config, mode, text, selected):
    if mode not in MODES or (mode == "chat" and not text.strip()):
        raise ValueError("Выберите команду или задайте вопрос.")
    if mode == "competitors" and not state["competitors"]:
        raise ValueError("Сначала добавьте хотя бы один сайт в разделе «Конкуренты».")
    today = datetime.now(MSK).date()
    rid = state["run_id"]
    data = dict(request=text.strip(), command=mode, today_msk=today.isoformat(),
                project={k: site[k] for k in ("name", "site", "region")},
                memory=state["memory"], summary=state["summary"], brief=config.get("brief", ""))
    if site["last_run"]:
        data["latest_attempt"] = {k: site["last_run"][k] for k in ("id", "created_at", "status")}
    if rid:
        report = build_report(store, store.run(rid), config)
        facts = integrations._facts(report)
        facts.pop("brief", None)
        facts["run_id"] = rid
        pages = report["pages"]
        # Include any selected URL even if it is outside the eight-page summary.
        relevant = [p for p in pages if p["url"] in text or (selected and selected["url"] == p["url"])]
        if relevant:
            facts["pages"] = integrations._facts(dict(report, pages=relevant + [p for p in pages if p not in relevant]))["pages"]
        for page in facts["pages"][:3]:
            match = next((p for p in pages if p["url"] == page["url"]), {})
            if match.get("excerpt"):
                page["excerpt"] = match["excerpt"][:900 if mode in ("content", "competitors", "fix", "keywords") else 250]
        data["audit"] = facts
    if selected:
        data["selected_task"] = {**compact(selected), "detail": selected["detail"], "check": selected["check"],
                                 "proof": selected["proof"], "url": selected["url"]}
    if mode == "competitors":
        data["competitors"] = state["competitors"]
    data["task_count_in_view"] = len(state["tasks"])
    data["previous_focus"] = state["focus"]
    def rank(task):
        return (task["status"] in ("done", "dismissed"), not (task["due"] and task["due"] <= data["today_msk"]),
                task["id"] not in state["focus"], task["priority"], task["due"] or "9999")
    data["tasks"] = [compact(t) for t in sorted(state["tasks"], key=rank)[:24]]
    events = [{**e, "proof": e["proof"][:150]} for e in state["events"]]
    if mode == "monthly":
        data["period"] = period(store, site["id"], today, events)
    else:
        data["recent_events"] = events[:8]
        data["history"] = [dict(role=m["role"], text=m["text"][:850]) for m in state["messages"][-10:]]
    guard(config, data)
    return [{"role": "system", "content": llm.assistant_instructions() + "\n\nТекущая команда\n" + MODES[mode][1]},
            {"role": "user", "content": json.dumps(data, ensure_ascii=False, separators=(",", ":"))}]


def normalized(title):
    return " ".join(re.findall(r"\w+", title.casefold()))


def proposals(items, known):
    names = {normalized(t["title"]) for t in known}
    for item in items[:5]:
        if not isinstance(item, dict):
            continue
        task = {k: item[k].strip()[:size] if isinstance(item.get(k), str) else ""
                for k, size in (("title", 160), ("detail", 1800), ("check", 500), ("owner", 80))}
        name = normalized(task["title"])
        if not name or name in names or not task["detail"] or not task["check"]:
            continue
        names.add(name)
        task["key"] = "ai:" + hashlib.sha256(name.encode()).hexdigest()
        priority = item.get("priority")
        task["priority"] = priority if type(priority) is int and priority in (1, 2, 3) else 2
        try:
            due = date.fromisoformat(item.get("due")).isoformat()
            if due >= datetime.now(MSK).date().isoformat():
                task["due"] = due
        except (TypeError, ValueError):
            pass
        yield task


def decode(raw, mode, known):
    raw = raw.strip()
    match = re.fullmatch(r"\x60{3}(?:json)?\s*(.*?)\s*\x60{3}", raw, re.S | re.I)
    if match:
        raw = match[1]
    try:
        obj = json.loads(raw)
    except (ValueError, RecursionError):
        if raw and not raw.startswith(("{", "[")) and mode != "plan":
            return raw[:15000], None, [], []
        raise ValueError("Модель не вернула полный ответ в формате JSON. Карточки не добавлены.") from None
    if not isinstance(obj, dict) or not isinstance(obj.get("answer"), str) or not obj["answer"].strip():
        raise ValueError("Модель не вернула текст ответа. Карточки не добавлены.")
    answer = obj["answer"].strip()[:15000]
    summary = obj.get("summary")
    summary = (summary.strip()[:1500] or None) if isinstance(summary, str) else None
    tasks = []
    if mode == "plan":
        if not isinstance(obj.get("tasks"), list):
            raise ValueError("Модель не вернула список задач. Карточки не добавлены.")
        tasks = list(proposals(obj["tasks"], known))
    focus = []
    if mode == "plan" and isinstance(obj.get("focus"), list):
        ids = {task["id"] for task in known if task["status"] not in ("done", "dismissed")}
        focus = [n for n in obj["focus"][:10] if type(n) is int and n in ids]
    return answer, summary, tasks, focus
