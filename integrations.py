"""Read-only, synchronous Yandex adapters. No database, shared credentials or redirects."""
import http.client
import json
import math
import re
from urllib.parse import urlencode, urlsplit

import llm


WM = "api.webmaster.yandex.net"
METRIKA = "api-metrika.yandex.net"
AI = "ai.api.cloud.yandex.net"
MODEL = "yandexgpt-5.1"
MAX_RESPONSE = 4_000_000


class _Error(ValueError):
    """Safe for a project report. Never wrap a remote error body or URL."""


def _call(host, path, token, *, folder=None, payload=None):
    if not isinstance(token, str) or not re.fullmatch(r"[!-~]{10,1024}", token.strip()):
        raise _Error("Проверьте ключ или токен. Вставьте только его значение без префикса.")
    headers = {"Authorization": ("Api-Key " if host == AI else "OAuth ") + token.strip(),
               "Accept": "application/json"}
    data = None
    if payload is not None:
        headers.update({"Content-Type": "application/json", "OpenAI-Project": folder})
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    conn = http.client.HTTPSConnection(host, timeout=90 if host == AI else 15)
    try:
        conn.request("POST" if data else "GET", path, body=data, headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            denied = ("Проверьте API-ключ, роль и каталог." if host == AI
                      else "Проверьте токен и доступ аккаунта к ресурсу.")
            guidance = {
                400: "Проверьте параметры запроса и настройки сервиса.",
                401: denied, 403: denied,
                404: "Ресурс не найден или недоступен этому аккаунту.",
                429: "Исчерпана квота. Повторите позже.",
            }.get(response.status, "Повторите запрос позже.")
            raise _Error(f"Яндекс вернул HTTP {response.status}. {guidance}")
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise _Error("Ответ Яндекса слишком велик.")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise _Error("Неожиданный формат ответа Яндекса.")
        return result
    except (OSError, http.client.HTTPException):
        raise _Error("Ошибка соединения с Яндексом. Проверьте доступ к сети и повторите позже.") from None
    finally:
        conn.close()


def _address(value):
    if isinstance(value, dict):
        value = value.get("site")
    if not isinstance(value, str) or not value:
        return None
    try:
        parts = urlsplit(value if "://" in value else "https://" + value)
        name = (parts.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
        if (parts.scheme not in ("http", "https") or parts.username is not None
                or parts.port not in (None, 443 if parts.scheme == "https" else 80)
                or not re.fullmatch(r"(?:[a-z0-9-]{1,63}\.)+[a-z0-9-]{2,63}", name)):
            return None
        return parts.scheme, name
    except ValueError:
        return None


def _count(value):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or value < 0 or int(value) != value):
        raise _Error("Нет достоверного значения показателя в ответе Яндекса.")
    return int(value)


def _webmaster(site, config):
    token = config["wm_token"]
    uid = str(_call(WM, "/v4/user", token)["user_id"])
    if not re.fullmatch("[0-9]{1,20}", uid):
        raise _Error("Не удалось определить пользователя Вебмастера.")
    path = f"/v4/user/{uid}/hosts"
    candidates = {}
    mirrors = set()
    for entry in _call(WM, path, token)["hosts"]:
        addr = _address(entry.get("ascii_host_url"))
        if not addr or addr[1].removeprefix("www.") != site[1].removeprefix("www."):
            continue
        if entry.get("verified") is not True:
            continue
        scheme, name = addr
        expected = f"{scheme}:{name}:{443 if scheme == 'https' else 80}"
        if entry.get("host_id") != expected:
            continue
        candidates[addr] = expected
        mirror = entry.get("main_mirror") or {}
        if mirror.get("ascii_host_url"):
            mirrors.add(_address(mirror["ascii_host_url"]))
    if not candidates:
        raise _Error("У аккаунта нет подтверждённого адреса этого домена в Вебмастере. Проверьте права.")
    # Prefer the verified main mirror for this domain, then the project's exact address.
    winner = max(candidates, key=lambda a: (a in mirrors, a == site, a[0] == "https", a[1] == site[1]))
    stats = _call(WM, f"{path}/{candidates[winner]}/summary", token)
    host = f"{winner[0]}://{winner[1]}/"
    found = _count(stats["searchable_pages_count"])
    excluded = _count(stats["excluded_pages_count"])
    return {"ok": True, "host": host, "searchable_pages_count": found,
            "excluded_pages_count": excluded,
            "summary": f"{host} · В поиске Яндекса {found} стр., исключено {excluded} стр."}


def _metrika(site, config):
    token = config["metrika_token"]
    counter_id = str(config.get("counter_id", "")).strip()
    if not re.fullmatch(r"[1-9][0-9]{0,17}", counter_id):
        raise _Error("Укажите номер счётчика Метрики цифрами.")
    path = f"/management/v1/counter/{counter_id}?field=mirrors"
    counter = _call(METRIKA, path, token)["counter"]
    if str(counter["id"]) != counter_id:
        raise _Error("Ответ не соответствует выбранному счётчику.")
    addresses = [counter.get("site2"), counter.get("site")]
    for field in ("mirrors2", "mirrors"):
        addresses.extend(counter.get(field) or [])
    name = site[1].removeprefix("www.")
    hosts = {name, "www." + name}
    if not any(addr[1] in hosts for value in addresses if (addr := _address(value))):
        raise _Error("Домен проекта отсутствует в адресах счётчика. Проверьте номер и настройки Метрики.")
    # A single counter may track multiple websites. Never expose the counter-wide aggregate.
    filters = ("ym:s:<attribution>TrafficSource=='organic' AND "
               f"ym:s:startURLDomain=.('{name}','www.{name}')")
    query = urlencode({"ids": counter_id, "metrics": "ym:s:visits", "attribution": "last",
                       "date1": "28daysAgo", "date2": "yesterday", "filters": filters,
                       "lang": "ru", "accuracy": "full"})
    data = _call(METRIKA, "/stat/v1/data?" + query, token)
    total = _count(data["totals"][0])
    sampled = data.get("sampled") is True
    note = " Оценка по выборке." if sampled else ""
    return {"ok": True, "organic_visits": total, "sampled": sampled,
            "summary": f"За 28 полных дней визитов из поиска по всем регионам — {total}.{note}"}


def sync(site: str, config: dict) -> dict:
    """Fetch enabled reports independently. No model calls, even if an AI key is set."""
    result = {}
    address = _address(site)
    for token_field, service, fetch in (("wm_token", "webmaster", _webmaster),
                                        ("metrika_token", "metrika", _metrika)):
        if not config.get(token_field):
            continue
        try:
            if not address:
                raise _Error("Проверьте домен проекта.")
            result[service] = fetch(address, config)
        except _Error as exc:
            result[service] = {"ok": False, "summary": str(exc)}
        except (ValueError, TypeError, AttributeError, LookupError, OverflowError, RecursionError):
            result[service] = {"ok": False, "summary": "Сервис вернул неполные или некорректные данные."}
    return result


def _facts(report):
    # Allowlisted fields only. In particular, never serialize a whole credential-bearing object.
    result = {k: report[k] for k in ("site", "region", "date", "listed", "limit", "tilda") if k in report}
    result["pages_checked"] = len(report["pages"])
    result["maps_read"] = len(report.get("maps", []))
    result["notes"] = [s[:180] for s in report.get("notes", [])[:4]]
    result["variants"] = [
        {"url": v["url"][:240], "code": v["code"], "target": v["target"][:240], "final": v.get("final")}
        for v in report.get("variants", [])[:4]
    ]
    if report.get("brief"):
        result["brief"] = report["brief"][:llm.BRIEF_LIMIT]
    if report.get("previous"):
        result["previous"] = {k: report["previous"][k] for k in
                              ("date", "pages_checked", "listed", "urgent", "same_pages", "same_maps")}
    result["urgent"] = sum(t.get("priority") == 1 for t in report["tasks"])
    result["pages"] = [
        {"url": p["url"][:240], "code": p["code"], "title": p["title"][:200],
         "h1": [v[:140] for v in p["h1"][:2]], "canonical": p["canonical"][:240],
         "directives": p["directives"][:80], "mapped": p.get("mapped"),
         "description": p.get("description", "")[:280], "error": p.get("error", "")[:120]}
        for p in report["pages"][:8]
    ]
    result["tasks"] = [{"priority": t.get("priority"), "title": t["title"][:120],
                        "evidence": [v[:180] for v in t["evidence"][:2]]}
                       for t in report["tasks"][:14]]
    for service, fields in (("webmaster", ("host", "searchable_pages_count", "excluded_pages_count")),
                            ("metrika", ("organic_visits", "sampled"))):
        data = report.get("integrations", {}).get(service, {})
        if data.get("ok") is True:
            result[service] = {k: data[k] for k in fields if k in data}
    return result


def messages(report):
    return [{"role": "system", "content": llm.instructions()},
            {"role": "user", "content": json.dumps(_facts(report), ensure_ascii=False)}]


def advice(report: dict, config: dict) -> str:
    """One explicit, potentially billable AI Studio call. Raise a safe ValueError on failure."""
    return complete(messages(report), config)


def complete(prepared: list, config: dict, *, max_tokens=1800) -> str:
    try:
        folder = (config.get("folder") or "").strip()
        model = (config.get("model") or MODEL).strip()
        if not re.fullmatch(r"[a-zA-Z0-9_-]{3,100}", folder):
            raise _Error("Укажите идентификатор каталога AI Studio.")
        if not re.fullmatch(r"[\w./-]{1,100}", model, re.ASCII):
            raise _Error("Введите имя модели без gpt:// и каталога.")
        payload = {"model": f"gpt://{folder}/{model}", "max_tokens": max_tokens,
                   "messages": prepared}
        data = _call(AI, "/v1/chat/completions", config.get("key"), folder=folder, payload=payload)
        choice = data["choices"][0]
        answer = choice["message"]["content"]
        if not isinstance(answer, str) or not answer.strip():
            raise _Error("Модель вернула пустой ответ.")
        for field in ("key", "wm_token", "metrika_token"):
            secret = (config.get(field) or "").strip()
            if secret:
                answer = answer.replace(secret, "[скрыто]")
        if choice.get("finish_reason") == "length":
            answer += "\n\nОтвет ограничен по длине. Проверьте, все ли разделы готовы."
        return answer.strip()
    except _Error:
        raise
    except (ValueError, TypeError, AttributeError, LookupError, RecursionError):
        raise ValueError("Проверьте формат отчёта и настройки AI Studio.") from None
