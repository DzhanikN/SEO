"""HTTP composition root for the admin and client dashboards."""
from __future__ import annotations

import hmac
import html
import re
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import markdown
import assistant_api
import integrations
from assistant_engine import Busy
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from audit import clean_url
from integrations import MODEL, messages
from llm import BRIEF_LIMIT, brief_template
from monitor import Monitor, context, generate
from storage import SESSION_HOURS, Store

ROOT = Path(__file__).resolve().parent
# Allow escaped Unicode in multi-field task forms. Keep Caddyfile in sync.
MAX_JSON_BYTES = 32_768


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Login(Input):
    login: str = Field(max_length=80)
    password: str = Field(max_length=128)


class Setup(Login):
    setup_code: str = Field(max_length=128)


class Password(Input):
    password: str = Field(max_length=128)
    current_password: str = Field(default="", max_length=128)


class Project(Input):
    name: str = Field(min_length=1, max_length=120)
    site: str = Field(min_length=1, max_length=255)
    region: str = Field(min_length=1, max_length=120)
    client_id: int | None = Field(default=None, ge=1, le=2**63-1)
    limit: int = Field(default=8, ge=1, le=20)
    daily: bool = False
    hour: int = Field(default=9, ge=0, le=23)

    def validated(self):
        values = self.model_dump()
        values["site"] = clean_url(self.site)
        if urlsplit(values["site"]).path != "/":
            raise ValueError("Введите домен сайта без пути.")
        return values


class Brief(Input):
    text: str = Field(max_length=BRIEF_LIMIT)


class ConnectionPatch(Input):
    wm_token: str = ""
    metrika_token: str = ""
    counter_id: str = ""
    folder: str = ""
    key: str = ""
    model: str = ""

    def changes(self):
        patch = {k: v.strip() for k, v in self.model_dump(exclude_unset=True).items()}
        for k, v in patch.items():
            if not v:
                continue
            if k in ("key", "metrika_token", "wm_token") and not re.fullmatch(r"[!-~]{10,1024}", v):
                raise ValueError("Вставьте ключ или OAuth-токен без пробелов и префикса.")
            if k == "counter_id" and not re.fullmatch(r"[1-9][0-9]{0,17}", v):
                raise ValueError("Введите номер счётчика цифрами.")
            if k == "folder" and not re.fullmatch(r"[a-zA-Z0-9_-]{3,100}", v):
                raise ValueError("Проверьте Folder ID каталога.")
            if k == "model" and not re.fullmatch(r"[\w./-]{1,100}", v, re.ASCII):
                raise ValueError("Укажите имя модели без префикса gpt:// и каталога.")
        return patch


def masked(config):
    return {**{k: bool(config.get(k)) for k in ("wm_token", "metrika_token", "key")},
            "folder": config.get("folder", ""), "counter_id": config.get("counter_id", ""),
            "model": config.get("model") or MODEL}


class Attempts:
    """Per-IP sliding window for expensive password checks."""
    def __init__(self):
        self.hits = defaultdict(deque)
        self.lock = threading.Lock()

    def count(self, request):
        ip = request.client.host if request.client else "local"
        now = time.monotonic()
        with self.lock:
            if len(self.hits) > 4096:
                self.hits = defaultdict(deque, {k: v for k, v in self.hits.items() if v[-1] > now - 60})
            hits = self.hits[ip]
            while hits and hits[0] <= now - 60:
                hits.popleft()
            if len(hits) >= 12:
                raise HTTPException(429, "Слишком много попыток. Подождите минуту.")
            hits.append(now)


def failure(status, msg):
    return JSONResponse({"error": msg}, status_code=status)


def create_app(store: Store, origin: str, setup_code: str, worker=None, background=True):
    server = origin.startswith("https://")
    cookie = "__Host-index" if server else "index_local_" + str(urlsplit(origin).port)
    worker = worker or Monitor(store)
    assistant = worker.assistant
    auth = Attempts()

    @asynccontextmanager
    async def lifespan(app):
        if background:
            worker.start()
        try:
            yield
        finally:
            if background:
                worker.close()

    app = FastAPI(title="Индекс · API", version="2.0.0", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def boundaries(request: Request, call_next):
        if request.headers.get("host", "").lower() != urlsplit(origin).netloc:
            return failure(403, "Неверный адрес приложения.")
        if request.method not in ("GET", "HEAD"):
            if request.headers.get("origin") != origin:
                return failure(403, "Откройте приложение по его основному адресу.")
            if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
                return failure(415, "Ожидается формат JSON.")
            size = request.headers.get("content-length", "")
            if not size.isascii() or not size.isdigit() or len(size) > 5 or int(size) > MAX_JSON_BYTES:
                return failure(413, "Уменьшите размер запроса.")
        response = await call_next(request)
        response.headers.update({
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
        })
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return failure(422, "Проверьте поля формы, типы значений и длину текста.")

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return failure(exc.status_code, exc.detail)

    @app.exception_handler(ValueError)
    async def invalid_input(request, exc):
        return failure(400, str(exc)[:400])

    @app.exception_handler(LookupError)
    async def missing(request, exc):
        return failure(404, "Запись не найдена.")

    @app.exception_handler(Busy)
    async def busy(request, exc):
        return failure(409, str(exc))

    @app.exception_handler(OverflowError)
    async def invalid_id(request, exc):
        return failure(400, "Недопустимый идентификатор.")

    def token(request):
        return request.cookies.get(cookie, "")

    def user(request: Request):
        who = store.session(token(request))
        if not who:
            raise HTTPException(401, "Войдите в кабинет.")
        return who

    def admin(who=Depends(user)):
        if who["role"] != "admin":
            raise HTTPException(403, "Нужны права администратора.")
        return who

    def check_access(who, project_id):
        p = store.project(project_id)
        if who["role"] != "admin" and p["client_id"] != who["id"]:
            raise LookupError()
        return p

    @app.get("/")
    def dashboard():
        return FileResponse(ROOT / "index.html", media_type="text/html")

    @app.get("/ui.css")
    def css():
        return FileResponse(ROOT / "ui.css", media_type="text/css")

    @app.get("/ui.js")
    def js():
        return FileResponse(ROOT / "ui.js", media_type="application/javascript")

    @app.get("/assistant.js")
    def assistant_js():
        return FileResponse(ROOT / "assistant.js", media_type="application/javascript")

    @app.get("/assistant.css")
    def assistant_css():
        return FileResponse(ROOT / "assistant.css", media_type="text/css")

    @app.get("/html_editor.js")
    def editor_js():
        return FileResponse(ROOT / "html_editor.js", media_type="application/javascript")

    @app.get("/example")
    def example(who=Depends(admin)):
        return FileResponse(ROOT / "example.json", media_type="application/json")

    def guide_page(text, title):
        body = markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists"])
        return HTMLResponse('<!doctype html><html lang="ru"><meta charset="utf-8">'
                            '<meta name="viewport" content="width=device-width,initial-scale=1">'
                            f'<title>{html.escape(title)} · Индекс</title><link rel="stylesheet" href="/guide.css">'
                            '<main><a href="/">← Вернуться в кабинет</a>' + body + '</main></html>')

    @app.get("/guide")
    def guide(who=Depends(admin)):
        text = (ROOT / "docs/YANDEX.md").read_text(encoding="utf-8")
        return guide_page(text, "Подключение Яндекса")

    @app.get("/assistant-guide")
    def assistant_guide(who=Depends(admin)):
        text = (ROOT / "docs/ASSISTANT.md").read_text(encoding="utf-8")
        text = text.split("## Подключение интерфейса")[0].replace("(YANDEX.md)", "(/guide)")
        text = text.replace("(VERIFICATION.md)", "(#verification)")
        checks = (ROOT / "docs/VERIFICATION.md").read_text(encoding="utf-8").split("## Подключение")[0]
        return guide_page(text + '\n\n<div id="verification"></div>\n\n' + checks, "Как работать с ИИ")

    @app.get("/guide.css")
    def guide_css():
        return FileResponse(ROOT / "guide.css", media_type="text/css")

    @app.get("/seo")
    def seo(who=Depends(user)):
        return FileResponse(ROOT / "docs/SEO.html", media_type="text/html")

    @app.get("/api/openapi.json")
    def schema(who=Depends(admin)):
        return app.openapi()

    @app.get("/api/me")
    def me(request: Request):
        return dict(user=store.session(token(request)), setup=not store.has_admin(),
                    mode="server" if server else "local")

    def issue(data, response, request):
        session_id, who = store.login(data.login, data.password)
        store.logout(token(request))
        response.set_cookie(cookie, session_id, max_age=3600*SESSION_HOURS,
                            path="/", secure=server, httponly=True, samesite="strict")
        return {"user": who}

    @app.post("/api/setup")
    def setup(data: Setup, request: Request, response: Response):
        auth.count(request)
        if store.has_admin():
            raise HTTPException(409, "Администратор уже зарегистрирован.")
        if not setup_code or not hmac.compare_digest(data.setup_code.strip().encode(), setup_code.encode()):
            raise HTTPException(403, "Проверьте код из последнего запуска. До создания администратора он меняется при перезапуске.")
        store.create_user(data.login, data.password, "admin")
        return issue(data, response, request)

    @app.post("/api/login")
    def login(data: Login, request: Request, response: Response):
        auth.count(request)
        return issue(data, response, request)

    @app.post("/api/logout")
    def logout(request: Request, response: Response):
        store.logout(token(request))
        response.delete_cookie(cookie, path="/", secure=server, httponly=True, samesite="strict")
        return {"ok": True}

    @app.get("/api/users")
    def users(who=Depends(admin)):
        return store.users()

    @app.post("/api/users")
    def add_user(data: Login, who=Depends(admin)):
        return store.create_user(data.login, data.password, "client")

    @app.post("/api/users/{uid}/password")
    def reset(uid: int, data: Password, request: Request, who=Depends(user)):
        auth.count(request)
        if uid == who["id"]:
            store.change_password(uid, data.password, current_password=data.current_password)
        elif who["role"] == "admin":
            store.change_password(uid, data.password)
        else:
            raise HTTPException(403, "Нельзя менять пароль другого пользователя.")
        return {"ok": True}

    @app.post("/api/users/{uid}/revoke")
    def revoke(uid: int, who=Depends(admin)):
        store.revoke_user(uid)
        return {"ok": True}

    @app.get("/api/projects")
    def projects(who=Depends(user)):
        return store.projects(who)

    @app.post("/api/projects")
    def create(data: Project, who=Depends(admin)):
        return store.save_project(data.validated())

    @app.get("/api/projects/{pid}")
    def project(pid: int, who=Depends(user)):
        return check_access(who, pid)

    @app.post("/api/projects/{pid}")
    def update(pid: int, data: Project, who=Depends(admin)):
        return store.save_project(data.validated(), pid)

    @app.get("/api/projects/{pid}/brief")
    def read_brief(pid: int, who=Depends(admin)):
        return {"text": store.config(pid).get("brief", ""), "template": brief_template(), "limit": BRIEF_LIMIT}

    @app.post("/api/projects/{pid}/brief")
    def write_brief(pid: int, data: Brief, who=Depends(admin)):
        text = data.text.strip()
        config = store.config(pid)
        if any(config.get(k) and config[k] in text for k in ("wm_token", "metrika_token", "key")):
            raise ValueError("В брифе найден сохранённый ключ. Удалите его перед сохранением.")
        store.update_config(pid, {"brief": text})
        return {"text": text}

    @app.get("/api/projects/{pid}/config")
    def read_config(pid: int, who=Depends(admin)):
        return masked(store.config(pid))

    @app.post("/api/projects/{pid}/config")
    def write_config(pid: int, data: ConnectionPatch, who=Depends(admin)):
        assistant.connections(pid, data.changes())
        return masked(store.config(pid))

    @app.get("/api/projects/{pid}/runs")
    def history(pid: int, who=Depends(user)):
        check_access(who, pid)
        return store.runs(pid)

    @app.post("/api/projects/{pid}/runs")
    def enqueue(pid: int, who=Depends(admin)):
        rid = store.enqueue(pid)
        worker.wake.set()
        return {"id": rid}

    @app.get("/api/runs/{rid}")
    def report(rid: int, who=Depends(user)):
        result = store.run(rid)
        check_access(who, result["project_id"])
        if who["role"] != "admin" and result["report"]:
            for page in result["report"].get("pages", []):
                page.pop("excerpt", None)
        return result

    @app.get("/api/runs/{rid}/preview")
    def preview(rid: int, who=Depends(admin)):
        run = store.run(rid)
        return messages(context(store, run, store.config(run["project_id"])))

    @app.post("/api/runs/{rid}/advice")
    def plan(rid: int, who=Depends(admin)):
        run = store.run(rid)
        pid = run["project_id"]
        with assistant.exclusive(pid):
            def send(report, settings):
                prepared = messages(report)
                assistant.ws.reserve(pid, rid, False)
                return integrations.complete(prepared, settings)
            return {"answer": generate(store, run, send)}

    assistant_api.install(app, admin, assistant)
    return app
