"""Per-project persistence for the assistant. Only trusted application code calls these methods."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import json


_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS assistant_state (
        project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
        auto INTEGER NOT NULL DEFAULT 0 CHECK(auto IN (0,1)),
        daily_limit INTEGER NOT NULL DEFAULT 5 CHECK(daily_limit BETWEEN 1 AND 20),
        memory BLOB, summary BLOB, last_error BLOB
    )""",
    """CREATE TABLE IF NOT EXISTS assistant_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        role TEXT NOT NULL CHECK(role IN ('user','assistant')),
        text BLOB NOT NULL, mode TEXT NOT NULL,
        run_id INTEGER REFERENCES runs(id), created_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS assistant_chat ON assistant_messages(project_id,id DESC)",
    """CREATE TABLE IF NOT EXISTS assistant_usage (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        run_id INTEGER REFERENCES runs(id),
        automatic INTEGER NOT NULL CHECK(automatic=0 OR (automatic=1 AND run_id IS NOT NULL)),
        day TEXT NOT NULL, created_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS assistant_day ON assistant_usage(project_id,day)",
    "CREATE INDEX IF NOT EXISTS assistant_last ON assistant_usage(project_id,id DESC)",
    """CREATE UNIQUE INDEX IF NOT EXISTS assistant_auto_run
       ON assistant_usage(project_id,run_id) WHERE automatic=1""",
    """CREATE TABLE IF NOT EXISTS assistant_tasks (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        key TEXT NOT NULL, private BLOB NOT NULL,
        priority INTEGER NOT NULL CHECK(priority BETWEEN 1 AND 3),
        status TEXT NOT NULL CHECK(status IN ('todo','doing','review','done','dismissed')),
        source TEXT NOT NULL CHECK(source IN ('audit','ai','manual')),
        due TEXT NOT NULL, run_id INTEGER REFERENCES runs(id), updated_at TEXT NOT NULL,
        UNIQUE(project_id,key)
    )""",
    """CREATE INDEX IF NOT EXISTS assistant_closed
       ON assistant_tasks(project_id,updated_at DESC,id DESC) WHERE status IN ('done','dismissed')""",
    """CREATE TABLE IF NOT EXISTS assistant_events (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        task_id INTEGER NOT NULL REFERENCES assistant_tasks(id) ON DELETE CASCADE,
        status TEXT NOT NULL, private BLOB NOT NULL, created_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS assistant_log ON assistant_events(project_id,id DESC)",
    "CREATE INDEX IF NOT EXISTS assistant_task_events ON assistant_events(project_id,task_id,status,created_at)",
    """CREATE TABLE IF NOT EXISTS assistant_focus (
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        task_id INTEGER NOT NULL REFERENCES assistant_tasks(id) ON DELETE CASCADE,
        rank INTEGER NOT NULL, PRIMARY KEY(project_id,task_id)
    )""",
)
_MSK = timezone(timedelta(hours=3))
_PRIVATE = ("title", "detail", "check", "url", "owner", "proof")
_EDITABLE = {"title", "detail", "check", "priority", "status", "owner", "due", "proof", "run_id"}
_PROPOSAL = {"key", "title", "detail", "check", "priority", "owner", "due"}


def _now():
    return datetime.now(timezone.utc)


def _utc(t):
    return t.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _required(row):
    if row is None:
        raise LookupError("Запись не найдена.")
    return row


def _check_run(db, pid, run_id):
    if run_id is not None:
        if type(run_id) is not int:
            raise ValueError("Неверный номер проверки.")
        _required(db.execute("SELECT 1 FROM runs WHERE project_id=? AND id=? AND status='done'",
                             (pid, run_id)).fetchone())


def _used(db, pid, day):
    return db.execute("SELECT COUNT(*) FROM assistant_usage WHERE project_id=? AND day=?",
                      (pid, day)).fetchone()[0]


class Workspace:
    def __init__(self, store):
        self.store = store

    def init(self):
        # executescript() would implicitly commit an existing transaction.
        with self.store._db(write=True) as db:
            for statement in _SCHEMA:
                db.execute(statement)

    @contextmanager
    def _db(self, pid, write=False):
        if type(pid) is not int:
            raise ValueError("Неверный номер проекта.")
        with self.store._db(write=write) as db:
            _required(db.execute("SELECT 1 FROM projects WHERE id=?", (pid,)).fetchone())
            if write:
                db.execute("INSERT OR IGNORE INTO assistant_state(project_id) VALUES(?)", (pid,))
            yield db

    def _seal(self, pid, kind, data):
        encoded = json.dumps([pid, kind, data], ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        return self.store._cipher.encrypt(encoded.encode("utf-8"))

    def _unseal(self, pid, kind, encrypted):
        payload = json.loads(self.store._decrypt(encrypted))
        if not isinstance(payload, list) or len(payload) != 3 or payload[:2] != [pid, kind]:
            raise ValueError("Не удалось проверить принадлежность записи проекту.")
        return payload[2]

    def state(self, pid):
        with self._db(pid) as db:
            row = db.execute("SELECT * FROM assistant_state WHERE project_id=?", (pid,)).fetchone()

            def text(field):
                return self._unseal(pid, field, row[field]) if row and row[field] is not None else ""

            messages = []
            for entry in db.execute("SELECT id,role,text,mode,run_id,created_at FROM assistant_messages "
                                    "WHERE project_id=? ORDER BY id DESC LIMIT 60", (pid,)):
                message = dict(entry)
                message["text"] = self._unseal(pid, message["role"], message["text"])
                messages.append(message)
            messages.reverse()
            active = db.execute("SELECT * FROM assistant_tasks WHERE project_id=? "
                                "AND status NOT IN ('done','dismissed') ORDER BY priority,id", (pid,))
            closed = db.execute("SELECT * FROM assistant_tasks WHERE project_id=? "
                                "AND status IN ('done','dismissed') ORDER BY updated_at DESC,id DESC LIMIT 100",
                                (pid,))
            tasks = [self._task(pid, task) for rows in (active, closed) for task in rows]
            settings = dict(auto=bool(row and row["auto"]), daily_limit=row["daily_limit"] if row else 5)
            last = db.execute("SELECT created_at FROM assistant_usage WHERE project_id=? ORDER BY id DESC LIMIT 1",
                              (pid,)).fetchone()
            usage = dict(today=_used(db, pid, _now().astimezone(_MSK).date().isoformat()),
                         last_error=text("last_error"), last_at=last[0] if last else None)
            return dict(messages=messages, memory=text("memory"), summary=text("summary"),
                        tasks=tasks, settings=settings, usage=usage)

    def settings(self, pid, auto, daily_limit):
        if type(auto) is not bool or type(daily_limit) is not int or not 1 <= daily_limit <= 20:
            raise ValueError("Проверьте режим ИИ и дневной лимит от 1 до 20.")
        with self._db(pid, write=True) as db:
            db.execute("UPDATE assistant_state SET auto=?,daily_limit=? WHERE project_id=?",
                       (auto, daily_limit, pid))

    def save_memory(self, pid, memory):
        if not isinstance(memory, str):
            raise ValueError("Память проекта должна быть текстом.")
        with self._db(pid, write=True) as db:
            db.execute("UPDATE assistant_state SET memory=? WHERE project_id=?",
                       (self._seal(pid, "memory", memory), pid))

    def clear_chat(self, pid):
        with self._db(pid, write=True) as db:
            db.execute("DELETE FROM assistant_messages WHERE project_id=?", (pid,))
            db.execute("UPDATE assistant_state SET summary=NULL WHERE project_id=?", (pid,))

    def focus(self, pid):
        with self._db(pid) as db:
            return [r[0] for r in db.execute(
                "SELECT t.id FROM assistant_focus f JOIN assistant_tasks t "
                "ON t.id=f.task_id AND t.project_id=f.project_id "
                "WHERE f.project_id=? AND t.status NOT IN ('done','dismissed') ORDER BY f.rank", (pid,))]

    def reserve(self, pid, run_id, automatic):
        """Claim a potentially billable call before network I/O. Failed calls still count."""
        if type(automatic) is not bool:
            raise ValueError("Проверьте режим ИИ.")
        with self._db(pid, write=True) as db:
            settings = db.execute("SELECT auto,daily_limit FROM assistant_state WHERE project_id=?",
                                  (pid,)).fetchone()
            if automatic and (not settings["auto"] or run_id is None):
                return False
            try:
                _check_run(db, pid, run_id)
            except LookupError:
                if automatic:
                    return False
                raise
            now = _now()
            day = now.astimezone(_MSK).date().isoformat()
            if _used(db, pid, day) >= settings["daily_limit"]:
                if automatic:
                    return False
                raise ValueError("Дневной лимит запросов к ИИ исчерпан. Обновление в 00:00 МСК.")
            cur = db.execute("INSERT INTO assistant_usage(project_id,run_id,automatic,day,created_at) "
                             "VALUES(?,?,?,?,?) ON CONFLICT(project_id,run_id) WHERE automatic=1 DO NOTHING",
                             (pid, run_id, automatic, day, _utc(now)))
            return cur.rowcount == 1

    def fail(self, pid, error):
        """Only pass a user-safe description, never a raw provider exception."""
        if not isinstance(error, str):
            raise ValueError("Ошибка должна быть текстом.")
        with self._db(pid, write=True) as db:
            db.execute("UPDATE assistant_state SET last_error=? WHERE project_id=?",
                       (self._seal(pid, "last_error", error), pid))

    def record(self, pid, run_id, mode, question, answer, summary, proposals=(), focus=()):
        if not all(isinstance(s, str) for s in (mode, question, answer)) or (
                summary is not None and not isinstance(summary, str)):
            raise ValueError("Проверьте формат диалога.")
        with self._db(pid, write=True) as db:
            _check_run(db, pid, run_id)
            created = 0
            candidates = list(focus)
            for proposal in proposals:
                if not isinstance(proposal, dict):
                    raise ValueError("Проверьте задачу в плане ИИ.")
                data = {field: proposal[field] for field in _PROPOSAL if field in proposal}
                task, added = self._upsert_task(db, pid, data, "ai", run_id)
                created += added
                if added:
                    candidates.append(task["id"])
            if mode == "plan":
                db.execute("DELETE FROM assistant_focus WHERE project_id=?", (pid,))
                rank = 0
                for tid in candidates:
                    if type(tid) is not int or not 0 < tid < 2**63:
                        continue
                    rank += db.execute("INSERT OR IGNORE INTO assistant_focus(project_id,task_id,rank) "
                                       "SELECT project_id,id,? FROM assistant_tasks WHERE project_id=? AND id=? "
                                       "AND status NOT IN ('done','dismissed')", (rank, pid, tid)).rowcount
                    if rank >= 3:
                        break
                answer += f"\n\nНовых задач в плане — {created}."
            stamp = _utc(_now())
            for role, text in (("user", question), ("assistant", answer)):
                db.execute("INSERT INTO assistant_messages(project_id,role,text,mode,run_id,created_at) "
                           "VALUES(?,?,?,?,?,?)", (pid, role, self._seal(pid, role, text), mode, run_id, stamp))
            encrypted = self._seal(pid, "summary", summary) if summary is not None else None
            db.execute("UPDATE assistant_state SET summary=COALESCE(?,summary),last_error=NULL WHERE project_id=?",
                       (encrypted, pid))

    def _task(self, pid, row):
        task = dict(_required(row))
        del task["project_id"]
        task.update(self._unseal(pid, "task", task.pop("private")))
        return task

    def task(self, pid, tid):
        with self._db(pid) as db:
            return self._get_task(db, pid, tid)

    def _get_task(self, db, pid, tid):
        if type(tid) is not int:
            raise ValueError("Неверный номер задачи.")
        row = db.execute("SELECT * FROM assistant_tasks WHERE project_id=? AND id=?", (pid, tid)).fetchone()
        return self._task(pid, row)

    def audit_tasks(self, pid):
        with self._db(pid) as db:
            rows = db.execute("SELECT * FROM assistant_tasks WHERE project_id=? "
                              "AND source='audit' AND status!='dismissed' ORDER BY id", (pid,))
            return [self._task(pid, row) for row in rows]

    def _task_fields(self, db, pid, task):
        private = {field: task[field] for field in _PRIVATE}
        if not all(isinstance(v, str) for v in private.values()) or not private["title"].strip():
            raise ValueError("Проверьте название и текст задачи.")
        if type(task["priority"]) is not int or task["priority"] not in (1, 2, 3):
            raise ValueError("Приоритет должен быть от 1 до 3.")
        if task["status"] not in ("todo", "doing", "review", "done", "dismissed"):
            raise ValueError("Неизвестный статус задачи.")
        due = task["due"]
        if due != "":
            try:
                if date.fromisoformat(due).isoformat() != due:
                    raise ValueError
            except (TypeError, ValueError):
                raise ValueError("Укажите срок в формате ГГГГ-ММ-ДД.") from None
        _check_run(db, pid, task["run_id"])
        task["updated_at"] = _utc(_now())
        return (self._seal(pid, "task", private), task["priority"], task["status"],
                due, task["run_id"], task["updated_at"])

    def upsert_task(self, pid, data, source, run_id=None):
        """A duplicate key preserves all current fields, including completed work."""
        with self._db(pid, write=True) as db:
            task, _ = self._upsert_task(db, pid, data, source, run_id)
            return task

    def _upsert_task(self, db, pid, data, source, run_id):
        if source not in ("audit", "ai", "manual"):
            raise ValueError("Неизвестный источник задачи.")
        if not isinstance(data, dict) or not isinstance(data.get("key"), str) or not data["key"].strip():
            raise ValueError("Укажите ключ задачи.")
        key = data["key"].strip()
        row = db.execute("SELECT * FROM assistant_tasks WHERE project_id=? AND key=?", (pid, key)).fetchone()
        if row:
            _check_run(db, pid, run_id)
            return self._task(pid, row), False
        task = {field: data.get(field, "") for field in _PRIVATE}
        task.update(key=key, priority=data.get("priority", 2), status=data.get("status", "todo"),
                    due=data.get("due", ""), source=source, run_id=run_id)
        fields = self._task_fields(db, pid, task)
        task["id"] = db.execute(
            "INSERT INTO assistant_tasks(project_id,key,source,private,priority,status,due,run_id,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)", (pid, key, source, *fields)).lastrowid
        self._log(db, pid, task)
        return task, True

    def update_task(self, pid, tid, patch):
        if not isinstance(patch, dict) or set(patch) - _EDITABLE:
            raise ValueError("Указаны недоступные для изменения поля задачи.")
        with self._db(pid, write=True) as db:
            old = self._get_task(db, pid, tid)
            task = {**old, **patch}
            fields = self._task_fields(db, pid, task)
            if all(old[key] == value for key, value in patch.items()):
                return old
            db.execute("UPDATE assistant_tasks SET private=?,priority=?,status=?,due=?,run_id=?,updated_at=? "
                       "WHERE project_id=? AND id=?", (*fields, pid, tid))
            if task["status"] != old["status"] or task["proof"] != old["proof"]:
                self._log(db, pid, task)
            return task

    def _log(self, db, pid, task):
        snapshot = dict(title=task["title"], proof=task["proof"])
        db.execute("INSERT INTO assistant_events(project_id,task_id,status,private,created_at) VALUES(?,?,?,?,?)",
                   (pid, task["id"], task["status"], self._seal(pid, "event", snapshot), task["updated_at"]))

    def events(self, pid, limit=30):
        if type(limit) is not int or limit < 0:
            raise ValueError("Проверьте количество записей журнала.")
        with self._db(pid) as db:
            events = []
            for row in db.execute("SELECT task_id,status,private,created_at FROM assistant_events "
                                  "WHERE project_id=? ORDER BY id DESC LIMIT ?", (pid, limit)):
                event = dict(row)
                event.update(self._unseal(pid, "event", event.pop("private")))
                events.append(event)
            return events
