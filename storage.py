"""Persistence for Index. HTTP authorization belongs to the application layer."""
from __future__ import annotations

import hashlib
import hmac
import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import secrets
import sqlite3

from cryptography.fernet import Fernet, InvalidToken


_SCHEMA = """
CREATE TABLE IF NOT EXISTS metadata (
    name TEXT PRIMARY KEY, value BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    login TEXT NOT NULL,
    normalized TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL CHECK(role IN ('admin','client')),
    disabled INTEGER NOT NULL DEFAULT 0 CHECK(disabled IN (0,1)),
    salt BLOB NOT NULL,
    rounds INTEGER NOT NULL,
    digest BLOB NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_admin ON users(role) WHERE role='admin';
CREATE TABLE IF NOT EXISTS sessions (
    digest BLOB PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS session_expiry ON sessions(expires);
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    site TEXT NOT NULL,
    region TEXT NOT NULL,
    client_id INTEGER REFERENCES users(id),
    page_limit INTEGER NOT NULL CHECK(page_limit BETWEEN 1 AND 20),
    daily INTEGER NOT NULL CHECK(daily IN (0,1)),
    hour INTEGER NOT NULL CHECK(hour BETWEEN 0 AND 23),
    next_run TEXT,
    encrypted BLOB
);
CREATE INDEX IF NOT EXISTS by_client ON projects(client_id);
CREATE INDEX IF NOT EXISTS due ON projects(next_run) WHERE daily=1;
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK(status IN ('queued','running','done','failed')),
    created_at TEXT NOT NULL,
    error TEXT,
    listed INTEGER,
    pages INTEGER,
    urgent INTEGER,
    report TEXT,
    sources TEXT NOT NULL DEFAULT '{}',
    advice TEXT
);
CREATE INDEX IF NOT EXISTS history ON runs(project_id, id DESC);
CREATE INDEX IF NOT EXISTS waiting ON runs(id) WHERE status='queued';
CREATE UNIQUE INDEX IF NOT EXISTS one_active ON runs(project_id)
    WHERE status IN ('queued','running');
"""

_SUMMARY = "id, project_id, status, created_at, error, listed, pages, urgent"
_PROJECT = 'id, name, site, region, client_id, page_limit AS "limit", daily, hour, next_run'
_FIELDS = frozenset(("wm_token", "metrika_token", "counter_id", "folder", "key", "model", "brief", "competitors"))
_MSK = timezone(timedelta(hours=3))
_ROUNDS = 600_000
_RESET = object()
SESSION_HOURS = 12


def _now():
    return datetime.now(timezone.utc)


def _utc(t):
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


def _next(now, hour):
    target = now.astimezone(_MSK).replace(hour=hour, minute=0, second=0, microsecond=0)
    return _utc(target if target > now else target + timedelta(days=1))


def _required(row):
    if row is None:
        raise LookupError("Запись не найдена.")
    return row


def _hash(password, salt, rounds):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)


def _user(row):
    return dict(id=row["id"], login=row["login"], role=row["role"], disabled=bool(row["disabled"]))


def _password(password):
    if not isinstance(password, str) or not 12 <= len(password) <= 128 or not password.strip():
        raise ValueError("Длина пароля должна быть от 12 до 128 символов.")
    salt = secrets.token_bytes(16)
    return salt, _ROUNDS, _hash(password, salt, _ROUNDS)


def _session_hash(token):
    return hashlib.sha256(token.encode("utf-8")).digest()


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


class Store:
    """File-backed SQLite. Every transaction owns a connection in its calling thread."""

    def __init__(self, db_path, fernet_key: bytes):
        self.path = Path(db_path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._cipher = Fernet(fernet_key)
        with self._db(initialize=True) as db:
            # Detect configuration mistakes even when no projects have been created.
            db.execute("INSERT OR IGNORE INTO metadata VALUES('check', ?)",
                       (self._cipher.encrypt(b"index-v1"),))
            marker = db.execute("SELECT value FROM metadata WHERE name='check'").fetchone()
            if self._decrypt(marker[0]) != b"index-v1":
                raise ValueError("Проверьте ключ базы данных.")

    @contextmanager
    def _db(self, write=False, initialize=False):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            if initialize:
                db.execute("PRAGMA journal_mode=WAL")
                db.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA)
            else:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except sqlite3.Error as exc:
            raise ValueError("Ошибка SQLite. Проверьте доступ к базе данных и свободное место.") from exc
        finally:
            db.close()  # SQLite rolls back any unfinished transaction.

    def _decrypt(self, encrypted):
        try:
            return self._cipher.decrypt(encrypted)
        except InvalidToken:
            raise ValueError("Проверьте ключ шифрования и целостность настроек.") from None

    def has_admin(self):
        with self._db() as db:
            return db.execute("SELECT 1 FROM users WHERE role='admin'").fetchone() is not None

    def create_user(self, login, password, role):
        login = login.strip()
        if not re.fullmatch(r"[A-Za-z0-9@_.-]{3,80}", login):
            raise ValueError("Логин от 3 до 80 символов. Допустимы латиница, цифры и . _ @ -")
        if role not in ("admin", "client"):
            raise ValueError("Укажите роль администратора или заказчика.")
        credentials = _password(password)
        with self._db(write=True) as db:
            try:
                cur = db.execute("INSERT INTO users(login,normalized,role,salt,rounds,digest) "
                                 "VALUES(?,?,?,?,?,?)", (login, login.casefold(), role, *credentials))
            except sqlite3.IntegrityError:
                raise ValueError("Администратор уже создан или логин занят.") from None
            return {"id": cur.lastrowid, "login": login, "role": role, "disabled": False}

    def users(self):
        with self._db() as db:
            return [_user(r) for r in db.execute("SELECT id,login,role,disabled FROM users ORDER BY normalized")]

    def revoke_user(self, user_id):
        with self._db(write=True) as db:
            row = _required(db.execute("SELECT role FROM users WHERE id=?", (user_id,)).fetchone())
            if row["role"] != "client":
                raise ValueError("Отключить можно только кабинет заказчика.")
            db.execute("UPDATE users SET disabled=1 WHERE id=?", (user_id,))
            db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))

    def change_password(self, user_id, password, *, current_password=_RESET):
        if current_password is not _RESET:
            return self._change_own_password(user_id, current_password, password)
        credentials = _password(password)
        with self._db(write=True) as db:
            if not db.execute("UPDATE users SET salt=?, rounds=?, digest=?, disabled=0 WHERE id=?",
                              (*credentials, user_id)).rowcount:
                raise LookupError("Пользователь не найден.")
            db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))

    def check_password(self, user_id, password):
        if not isinstance(password, str) or len(password) > 128:
            return False
        with self._db() as db:
            row = db.execute("SELECT salt,rounds,digest FROM users WHERE id=? AND disabled=0",
                             (user_id,)).fetchone()
        return row is not None and hmac.compare_digest(
            _hash(password, row["salt"], row["rounds"]), row["digest"])

    def _change_own_password(self, user_id, current_password, password):
        # Derive the expensive hashes before locking. The conditional UPDATE
        # rechecks the old credential and account state atomically.
        with self._db() as db:
            row = db.execute("SELECT salt,rounds FROM users WHERE id=? AND disabled=0",
                             (user_id,)).fetchone()
        if row is None or not isinstance(current_password, str) or len(current_password) > 128:
            raise ValueError("Проверьте текущий пароль и доступ к кабинету.")
        previous = _hash(current_password, row["salt"], row["rounds"])
        credentials = _password(password)
        with self._db(write=True) as db:
            if not db.execute("UPDATE users SET salt=?,rounds=?,digest=? WHERE id=? AND digest=? AND disabled=0",
                              (*credentials, user_id, previous)).rowcount:
                raise ValueError("Проверьте текущий пароль и доступ к кабинету.")
            db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))

    def login(self, login, password):
        error = "Неверный логин или пароль."
        if not isinstance(password, str) or len(password) > 128:
            raise ValueError(error)
        with self._db() as db:
            row = db.execute("SELECT * FROM users WHERE normalized=?", (login.strip().casefold(),)).fetchone()
        # Hash outside the write lock. Recheck the digest at insert in case of a reset.
        digest = _hash(password, row["salt"] if row else bytes(16), row["rounds"] if row else _ROUNDS)
        if not row or not hmac.compare_digest(digest, row["digest"]) or row["disabled"]:
            raise ValueError(error)
        token = secrets.token_urlsafe(32)
        now = _now()
        with self._db(write=True) as db:
            db.execute("DELETE FROM sessions WHERE expires<=?", (_utc(now),))
            inserted = db.execute("INSERT INTO sessions SELECT ?,id,? FROM users WHERE id=? AND digest=? AND disabled=0",
                                  (_session_hash(token), _utc(now + timedelta(hours=SESSION_HOURS)),
                                   row["id"], digest))
            if not inserted.rowcount:
                raise ValueError(error)
        return token, _user(row)

    def session(self, token):
        if not token:
            return None
        with self._db() as db:
            row = db.execute("SELECT u.id,u.login,u.role,u.disabled FROM users u JOIN sessions s "
                             "ON s.user_id=u.id WHERE s.digest=? AND s.expires>? AND u.disabled=0",
                             (_session_hash(token), _utc(_now()))).fetchone()
            return _user(row) if row else None

    def logout(self, token):
        if token:
            with self._db(write=True) as db:
                db.execute("DELETE FROM sessions WHERE digest=?", (_session_hash(token),))

    @staticmethod
    def _project(db, row):
        project = dict(_required(row))
        project["daily"] = bool(project["daily"])
        latest = db.execute(f"SELECT {_SUMMARY} FROM runs WHERE project_id=? ORDER BY id DESC LIMIT 1",
                            (project["id"],)).fetchone()
        project["active_run"] = latest["id"] if latest and latest["status"] in ("queued", "running") else None
        project["last_run"] = dict(latest) if latest else None
        return project

    def projects(self, user):
        with self._db() as db:
            # User comes from session(); reload its role here to honor a concurrent revocation.
            rows = db.execute(f"SELECT {_PROJECT} FROM projects p WHERE EXISTS("
                              "SELECT 1 FROM users u WHERE u.id=? AND u.disabled=0 "
                              "AND (u.role='admin' OR u.id=p.client_id)) ORDER BY p.id DESC", (user["id"],))
            return [self._project(db, row) for row in rows]

    def project(self, project_id):
        with self._db() as db:
            return self._project(db, db.execute(f"SELECT {_PROJECT} FROM projects WHERE id=?",
                                                (project_id,)).fetchone())

    def save_project(self, data, project_id=None):
        try:
            name, site, region = (data[k].strip() for k in ("name", "site", "region"))
            limit, daily, hour = (data[k] for k in ("limit", "daily", "hour"))
            client_id = data.get("client_id")
        except (KeyError, AttributeError, TypeError):
            raise ValueError("Заполните поля проекта.") from None
        if (not name or not site or not region or type(limit) is not int or not 1 <= limit <= 20
                or type(daily) is not bool or type(hour) is not int or not 0 <= hour <= 23):
            raise ValueError("Проверьте параметры проекта.")
        with self._db(write=True) as db:
            old = None
            if project_id is not None:
                old = _required(db.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
                if old["site"] != site:
                    raise ValueError("Для другого адреса сайта создайте новый проект.")
                if old["client_id"] is not None and old["client_id"] != client_id:
                    raise ValueError("Нельзя передавать историю проекта другому заказчику.")
            if client_id is not None and not db.execute(
                    "SELECT 1 FROM users WHERE role='client' AND id=?", (client_id,)).fetchone():
                raise ValueError("Укажите существующий кабинет заказчика.")
            if old and old["daily"] == daily and old["hour"] == hour:
                next_run = old["next_run"]
            else:
                next_run = _next(_now(), hour) if daily else None
            values = (name, site, region, client_id, limit, daily, hour, next_run)
            if old:
                db.execute("UPDATE projects SET name=?,site=?,region=?,client_id=?,page_limit=?,"
                           "daily=?,hour=?,next_run=? WHERE id=?", (*values, project_id))
            else:
                project_id = db.execute("INSERT INTO projects(name,site,region,client_id,page_limit,"
                                        "daily,hour,next_run) VALUES(?,?,?,?,?,?,?,?)", values).lastrowid
            return self._project(db, db.execute(f"SELECT {_PROJECT} FROM projects WHERE id=?",
                                                (project_id,)).fetchone())

    def _config(self, db, project_id):
        row = _required(db.execute("SELECT encrypted FROM projects WHERE id=?", (project_id,)).fetchone())
        if row["encrypted"] is None:
            return {}
        payload = json.loads(self._decrypt(row["encrypted"]))
        if payload["project_id"] != project_id:
            raise ValueError("Настройки принадлежат другому проекту.")
        return payload["fields"]

    def config(self, project_id):
        with self._db() as db:
            return self._config(db, project_id)

    def update_config(self, project_id, patch):
        if not isinstance(patch, dict) or set(patch) - _FIELDS:
            raise ValueError("Неизвестные параметры интеграций.")
        with self._db(write=True) as db:
            config = self._config(db, project_id)
            for key, value in patch.items():
                if not isinstance(value, str):
                    raise ValueError("Параметры интеграций должны быть строками.")
                if value.strip():
                    config[key] = value.strip()
                else:
                    config.pop(key, None)
            payload = _json({"project_id": project_id, "fields": config}).encode("utf-8")
            db.execute("UPDATE projects SET encrypted=? WHERE id=?", (self._cipher.encrypt(payload), project_id))

    @staticmethod
    def _enqueue(db, project_id, now):
        active = db.execute("SELECT id FROM runs WHERE project_id=? AND status IN ('queued','running')",
                            (project_id,)).fetchone()
        if active:
            return active["id"]
        return db.execute("INSERT INTO runs(project_id,status,created_at) VALUES(?,'queued',?)",
                          (project_id, _utc(now))).lastrowid

    def enqueue(self, project_id):
        with self._db(write=True) as db:
            _required(db.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone())
            return self._enqueue(db, project_id, _now())

    def schedule(self):
        with self._db(write=True) as db:
            now = _now()
            due = db.execute("SELECT id,hour FROM projects WHERE daily=1 AND next_run<=? ORDER BY next_run,id",
                             (_utc(now),)).fetchall()
            for row in due:
                self._enqueue(db, row["id"], now)
                db.execute("UPDATE projects SET next_run=? WHERE id=?", (_next(now, row["hour"]), row["id"]))

    def recover(self):
        with self._db(write=True) as db:
            db.execute("UPDATE runs SET status='queued' WHERE status='running'")

    def claim(self):
        with self._db(write=True) as db:
            row = db.execute("SELECT id,project_id FROM runs WHERE status='queued' ORDER BY id LIMIT 1").fetchone()
            if row is None:
                return None
            db.execute("UPDATE runs SET status='running' WHERE id=?", (row["id"],))
            return dict(row)

    def finish(self, run_id, report, sources, error):
        listed = pages = urgent = None
        if report is not None:
            listed = report.get("listed")
            pages = len(report.get("pages", []))
            urgent = sum(task.get("priority") == 1 for task in report.get("tasks", []))
        fields = ("done" if report is not None else "failed", listed, pages, urgent, error,
                  _json(report) if report is not None else None, _json(sources), run_id)
        with self._db(write=True) as db:
            row = _required(db.execute("SELECT status FROM runs WHERE id=?", (run_id,)).fetchone())
            if row["status"] != "running":
                raise ValueError("Проверка не запущена.")
            db.execute("UPDATE runs SET status=?,listed=?,pages=?,urgent=?,error=?,report=?,sources=? "
                       "WHERE id=?", fields)

    def set_advice(self, run_id, answer):
        with self._db(write=True) as db:
            row = _required(db.execute("SELECT status FROM runs WHERE id=?", (run_id,)).fetchone())
            if row["status"] != "done":
                raise ValueError("Нет готового отчёта.")
            db.execute("UPDATE runs SET advice=? WHERE id=?", (answer, run_id))

    def previous_report(self, project_id, run_id):
        with self._db() as db:
            row = db.execute("SELECT report FROM runs WHERE project_id=? AND id<? AND status='done' "
                             "ORDER BY id DESC LIMIT 1", (project_id, run_id)).fetchone()
        return json.loads(row["report"]) if row else None

    def runs(self, project_id):
        with self._db() as db:
            _required(db.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone())
            rows = db.execute(f"SELECT {_SUMMARY} FROM runs WHERE project_id=? ORDER BY id DESC LIMIT 100",
                              (project_id,))
            return [dict(row) for row in rows]

    def run(self, run_id):
        with self._db() as db:
            entry = dict(_required(db.execute(f"SELECT {_SUMMARY},report,sources,advice FROM runs WHERE id=?",
                                              (run_id,)).fetchone()))
        if entry["report"] is not None:
            entry["report"] = json.loads(entry["report"])
        entry["sources"] = json.loads(entry["sources"])
        return entry
