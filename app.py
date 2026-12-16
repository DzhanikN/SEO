"""Entrypoint for a single local or hosted Index process."""
from __future__ import annotations

import argparse
import getpass
import os
import secrets
import sqlite3
import string
import threading
import webbrowser
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from cryptography.fernet import Fernet

from api import ROOT, create_app
from audit import clean_url
from storage import Store


def locations():
    data = Path(os.getenv("INDEX_DATA", ROOT / "data")).resolve()
    keys = Path(os.getenv("INDEX_KEYS", ROOT / ".secrets")).resolve()
    return data, keys


def open_store(data: Path, keys: Path):
    data.mkdir(parents=True, exist_ok=True, mode=0o700)
    keys.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = data / "index.sqlite3"
    key = keys / "master.key"
    if not key.exists():
        if db.exists():
            raise RuntimeError("База уже есть. Восстановите исходный master.key из защищённой копии.")
        with os.fdopen(os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
            file.write(Fernet.generate_key())
    return Store(db, key.read_bytes().strip())


@contextmanager
def exclusive(data):
    """Prevent a second worker from recovering the first worker's live jobs."""
    data.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (data / "instance.lock").open("a+b") as file:
        file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("Эта база уже открыта другим экземпляром приложения.") from None
        yield


def backup(data):
    db = data / "index.sqlite3"
    if not db.is_file():
        raise RuntimeError("Сначала запустите приложение.")
    dest = data / "backups"
    dest.mkdir(mode=0o700, exist_ok=True)
    output = dest / datetime.now().strftime("index-%Y%m%d-%H%M%S-%f.sqlite3")
    source = sqlite3.connect(db)
    target = sqlite3.connect(output)
    try:
        source.backup(target)
        target.execute("DELETE FROM sessions")
        target.commit()
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Ошибка проверки копии.")
    finally:
        target.close()
        source.close()
    return output


def server_origin(value):
    url = clean_url(value)
    if not value.startswith("https://") or urlsplit(url).path != "/":
        raise ValueError("INDEX_ORIGIN должен содержать https:// и домен без пути.")
    return url.rstrip("/")


def main():
    parser = argparse.ArgumentParser(description="Индекс · кабинет SEO")
    parser.add_argument("action", choices=("start", "backup", "reset-admin"), nargs="?", default="start")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    data, keys = locations()
    os.umask(0o077)
    if args.action == "backup":
        print("Копия без активных сессий:", backup(data))
        return
    if args.action == "reset-admin":
        if not (data / "index.sqlite3").is_file():
            raise RuntimeError("База отсутствует.")
        store = open_store(data, keys)
        administrator = next((u for u in store.users() if u["role"] == "admin"), None)
        if not administrator:
            raise RuntimeError("Создайте администратора при первом входе.")
        password = getpass.getpass("Новый пароль администратора: ")
        if password != getpass.getpass("Повторите пароль: "):
            raise ValueError("Пароли не совпали.")
        store.change_password(administrator["id"], password)
        print("Пароль изменён. Сеансы администратора завершены.")
        return

    mode = os.getenv("INDEX_MODE", "local")
    if mode not in ("local", "server"):
        raise ValueError("Режим должен быть local или server.")
    server = mode == "server"
    port = int(os.getenv("INDEX_PORT", "8765"))
    if not 1 <= port <= 65535:
        raise ValueError("Недопустимый порт.")
    origin = server_origin(os.getenv("INDEX_ORIGIN", "")) if server else f"http://127.0.0.1:{port}"
    bind = "0.0.0.0" if server else "127.0.0.1"
    with exclusive(data):
        store = open_store(data, keys)
        code = ""
        if not store.has_admin():
            code = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(12))
            print("\nКод первой настройки (только для владельца)  " + code +
                  "\nВведите код один раз при создании администратора. Для входа он больше не понадобится.\n", flush=True)
        app = create_app(store, origin, code)
        print("Индекс  " + origin + "\nОстановка — Ctrl+C", flush=True)
        config = uvicorn.Config(app, host=bind, port=port, workers=1, access_log=False,
                                server_header=False, proxy_headers=server,
                                forwarded_allow_ips="*" if server else "",
                                ws="none", limit_concurrency=80, timeout_graceful_shutdown=8)
        instance = uvicorn.Server(config)
        if not server and not args.no_browser:
            def show():
                if instance.started:
                    webbrowser.open(origin)
                elif not instance.should_exit:
                    threading.Timer(0.25, show).start()
            opener = threading.Timer(0.3, show)
            opener.daemon = True
            opener.start()
        instance.run()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc))
