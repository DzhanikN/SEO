"""Evidence-based, offline checks against audit.audit reports. No LLM or I/O."""
from __future__ import annotations

from hashlib import sha256
from itertools import combinations
import re
from urllib.parse import urljoin, urlsplit

from audit import clean_compare, clean_url


# Each check describes just the measurable condition, not the business outcome.
# Its identity depends on the rule and exact address, never the editable prose.
_RULES = {
    "http": (1, "Проверить ответ страницы",
             "Этот адрес возвращает HTML с кодом 200. Для намеренно удалённого материала решение принимается вручную."),
    "noindex": (1, "Уточнить запрет индексации",
                "В ответе этого адреса больше нет noindex или none. Если запрет нужен, оставьте его и отметьте задачу вручную."),
    "canonical": (2, "Проверить основной адрес страницы",
                  "В HTML указан один canonical на этот же адрес. Если выбрана другая основная страница, сверьте её вручную."),
    "title": (2, "Проверить отсутствующий Title",
              "В HTML этой страницы появился непустой Title. Смысл заголовка оцените вручную."),
    "duplicate": (2, "Разобрать повторяющиеся Title",
                  "Оба исходных адреса проверены, их заголовки заполнены и различаются."),
    "h1": (3, "Проверить основной заголовок H1",
           "На этой странице в исходном HTML есть H1 с текстом. Видимость проверьте в браузере."),
    "contact": (2, "Проверить разметку кнопок связи",
                "При повторном разборе HTML нет предупреждений о формате ссылок. Переходы проверьте вручную."),
    "variants": (1, "Согласовать версии главной страницы",
                 "Из четырёх вариантов один основной HTTPS-адрес возвращает 200, три других ведут на него через 301 или 308."),
    "https": (1, "Проверить переход с HTTP на HTTPS",
              "Исходная главная перенаправляет через 301 или 308 на действующий HTTPS-адрес с кодом 200."),
    "sitemap": (2, "Проверить доступность карты сайта",
                "Эта XML-карта повторно прочитана, она непустая и в проверенных картах найдены адреса страниц."),
    "map_http": (1, "Проверить HTTP-адреса в карте сайта",
                 "В том же непустом XML-файле больше не обнаружено адресов страниц с http://."),
    "robots_map": (1, "Проверить ссылку на карту в robots.txt",
                   "В проверенном robots.txt карты указаны по HTTPS, объявленные файлы прочитаны и содержат данные."),
}


def _rows(items):
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _valid(url):
    if not isinstance(url, str) or len(url) > 2048:
        return False
    try:
        return clean_url(url) == url
    except ValueError:
        return False


def _digest(url):
    return sha256(url.encode("utf-8")).hexdigest()[:24]


def _key(rule, url, other=None):
    key = rule + ":" + _digest(url)
    return key + ":" + _digest(other) if other else key


def _legacy(report, title, url, delimiter=" · "):
    """Older audit versions kept some positive observations only in task evidence."""
    for task in _rows(report.get("tasks")):
        if task.get("title") == title and isinstance(task.get("evidence"), list):
            for evidence in task["evidence"]:
                if isinstance(evidence, str) and evidence.startswith(url + delimiter):
                    return True
    return False


def _page_checks(report, url, page):
    code = page.get("code")
    if type(code) is not int or not 100 <= code < 600 or page.get("error"):
        return
    if code != 200:
        yield "http", True, f"Получен код {code}. Уточните назначение адреса и проверьте ведущие на него ссылки."
        return
    yield "http", False, "Страница ответила кодом 200, HTML прочитан."

    directive = page.get("directives")
    flag = page.get("noindex")
    if flag is True or (flag is None and isinstance(directive, str) and re.search(r"\b(noindex|none)\b", directive, re.I)):
        yield "noindex", True, "Обнаружен запрет индексации. Уточните, для каких роботов он действует и нужна ли эта страница в поиске."
    elif flag is False or (flag is None and isinstance(directive, str) and len(directive) < 300):
        yield "noindex", False, "В проверенных метатегах и X-Robots-Tag запрет не найден. Участие в поиске сверяйте отдельно."
    elif _legacy(report, "Проверить запрет индексации", url):
        yield "noindex", True, "Аудит отметил запрет индексации. Проверьте полный набор директив для этого адреса."

    canonical = page.get("canonical")
    count = page.get("canonical_count")
    if (type(count) is int and count > 1) or (count is None and _legacy(report, "Проверить canonical", url, " → ")):
        yield "canonical", True, "Аудит отметил неоднозначный или другой canonical. Для дубля ссылка на другой адрес может быть намеренной."
    elif isinstance(canonical, str) and 0 < len(canonical) < 500:
        if clean_compare(canonical) != url:
            yield "canonical", True, f"В canonical указан другой адрес — {canonical}. Для дубля это может быть намеренным решением."
        elif type(count) is int and count == 1:
            yield "canonical", False, "В HTML найден один canonical на проверенный адрес."

    title = page.get("title")
    if isinstance(title, str):
        yield "title", not title.strip(), "Title заполнен." if title.strip() else "Уточните тему страницы и добавьте Title, если страница нужна посетителям."
    headings = page.get("h1")
    if isinstance(headings, list) and all(isinstance(h, str) for h in headings):
        found = any(h.strip() for h in headings)
        yield "h1", not found, "В HTML есть H1 с текстом." if found else "В исходном HTML не найден текст H1. Проверьте страницу с включённым JavaScript."

    warnings = page.get("contact_warnings")
    if isinstance(warnings, list) and all(isinstance(w, str) for w in warnings):
        if warnings:
            yield "contact", True, f"Проверьте адрес ссылки и работу кнопки. Пример из отчёта — {warnings[0][:200]}."
        else:
            yield "contact", False, "В HTML подозрительных форматов ссылок больше нет. Проверьте наличие кнопок и переходы вручную."
    elif _legacy(report, "Проверить кнопки связи", url):
        yield "contact", True, "Аудит отметил подозрительную ссылку. Проверьте кнопки связи на этой странице."


def _home_checks(report, root, domain, pages):
    expected = {f"{scheme}://{host}/" for scheme in ("https", "http") for host in (domain, "www." + domain)}
    variants = {v["url"]: v for v in _rows(report.get("variants")) if _valid(v.get("url")) and v["url"] in expected}
    direct = [url for url, v in variants.items() if v.get("code") == 200]
    home = pages.get(report["site"], {})
    loaded = home.get("code") == 200 and not home.get("error")
    if len(direct) > 1:
        yield "variants", root, True, f"Версий главной с ответом 200 — {len(direct)}. Сравните содержимое, прежде чем объединять адреса."
    elif loaded and len(direct) == 1 and set(variants) == expected and root == direct[0] and root.startswith("https:"):
        if all(v.get("final") == 200 and v.get("target") == root and
               (url == root or v.get("code") in (301, 308)) for url, v in variants.items()):
            # The original home may itself be one of the measured redirects.
            for url in variants:
                yield "variants", url, False, "Одна главная по HTTPS отвечает 200. Остальные три версии постоянно перенаправляют на неё."

    if root.startswith("http:"):
        yield "https", report["site"], True, "Итоговый адрес главной открывается по HTTP. Проверьте сертификат и загрузку ресурсов по HTTPS."
    elif loaded:
        for url, v in variants.items():
            if (url.startswith("http:") and v.get("code") in (301, 308) and v.get("final") == 200
                    and v.get("target") == report["site"]):
                yield "https", url, False, "Исходный HTTP-адрес постоянно перенаправляет на главную по HTTPS с кодом 200."


def _map_checks(report, root, domain):
    def local(url):
        return _valid(url) and urlsplit(url).hostname.removeprefix("www.") == domain

    maps = {m["url"]: m for m in _rows(report.get("maps")) if local(m.get("url"))}
    notes = report.get("notes")
    incomplete = not isinstance(notes, list) or any(
        not isinstance(note, str) or note.startswith(("Карта ", "Обработано до четырёх карт")) for note in notes)
    listed = report.get("listed")
    readable = type(listed) is int and listed > 0 and not incomplete
    reached = set()
    for url, m in maps.items():
        count = m.get("count")
        if type(count) is not int or count < 0 or m.get("kind") not in ("urlset", "sitemapindex"):
            continue
        if count == 0:
            yield "sitemap", url, True, "XML прочитан, но в нём не обнаружены адреса. Сверьте карту со списком публичных страниц."
            continue
        if readable:
            reached.add(url)
            yield "sitemap", url, False, "Аудит прочитал непустой XML и нашёл адреса страниц."
        if m["kind"] != "urlset" or not root.startswith("https:"):
            continue
        old = m.get("http_count")
        if type(old) is int and 0 < old <= count:
            yield "map_http", url, True, f"HTTP-адресов в XML — {old} из {count}. Сверьте их с основными HTTPS-адресами."
        elif type(old) is int and old == 0 and readable:
            yield "map_http", url, False, "В этом XML больше нет адресов страниц с http://."
        elif old is None and _legacy(report, "Исправить адреса в карте сайта", url):
            yield "map_http", url, True, "Аудит нашёл HTTP-адреса в этой карте. Сверьте их с основными HTTPS-адресами."

    robots_url = root + "robots.txt"
    robots = next((v for v in _rows(report.get("robots")) if v.get("url") == robots_url), {})
    refs = robots.get("maps")
    declared = [u for u in refs if local(u)] if isinstance(refs, list) else []
    if root.startswith("https:") and robots.get("code") == 200 and declared:
        if any(u.startswith("http:") for u in declared):
            yield "robots_map", robots_url, True, "В robots.txt есть ссылка на карту по HTTP. Сверьте путь и протокол с опубликованным файлом."
        elif len(declared) == len(refs) < 10 and set(declared) <= reached:
            yield "robots_map", robots_url, False, "В robots.txt ссылки на карты указаны по HTTPS, объявленные XML-файлы прочитаны."

    if isinstance(report.get("maps"), list) and type(listed) is int and listed == 0 and (declared or not refs):
        for url in (declared or [root + "sitemap.xml"]):
            if url not in maps or maps[url].get("count"):
                yield "sitemap", url, True, "Не получен список страниц. Проверьте доступность карты и дочерних XML-файлов."


def _observations(report, requested=None):
    if not isinstance(report, dict) or not _valid(report.get("site")):
        return
    root = urljoin(report["site"], "/")
    domain = urlsplit(root).hostname.removeprefix("www.")
    pages = {}
    for item in _rows(report.get("pages")):
        url = item.get("url")
        if _valid(url) and urlsplit(url).hostname.removeprefix("www.") == domain:
            pages[url] = item

    def observed(rule, url, present, message, other=None):
        priority, title, check = _RULES[rule]
        if rule == "canonical" and url.startswith("https:") and str(pages[url].get("canonical")).startswith("http:"):
            priority = 1
        return present, dict(key=_key(rule, url, other), title=title, detail=message[:1000],
                             check=check, priority=priority, url=url)

    titles = {}
    for url, item in sorted(pages.items()):
        for rule, present, message in _page_checks(report, url, item):
            yield observed(rule, url, present, message)
        title = item.get("title")
        if item.get("code") == 200 and not item.get("error") and isinstance(title, str) and title.strip():
            titles[url] = title.strip()

    # Only one task per extra title in a group. An earlier pair can still be
    # checked after reordering the sample or adding a third address.
    emitted = set()
    compare_titles = requested is None or requested.startswith("duplicate:")
    for a, b in combinations(titles, 2) if compare_titles else ():
        same = titles[a] == titles[b]
        if requested is None:
            if not same or b in emitted:
                continue
            emitted.add(b)
        elif _key("duplicate", a, b) != requested:
            continue
        if same:
            yield observed("duplicate", a, True, f"В отчёте Title совпадают. Второй адрес — {b[:800]}. Сверьте назначение страниц.", b)
        elif max(len(titles[a]), len(titles[b])) < 300:
            yield observed("duplicate", a, False, "На обоих исходных адресах заголовки заполнены и теперь различаются.", b)

    for checks in (_home_checks(report, root, domain, pages), _map_checks(report, root, domain)):
        for rule, url, present, message in checks:
            yield observed(rule, url, present, message)


def findings(report: dict) -> list[dict]:
    """Current technical findings, ordered by priority with stable per-rule IDs."""
    items = {task["key"]: task for present, task in _observations(report) if present}
    return sorted(items.values(), key=lambda task: task["priority"])


def _missing(key, url, report):
    rule = key.partition(":")[0]
    if rule in ("variants", "https"):
        return "Не удалось подтвердить постоянный переход на рабочую главную по HTTPS. Сверьте ответы проверенных версий главной."
    if rule in ("sitemap", "map_http", "robots_map"):
        return "Проверьте путь к карте в robots.txt, загрузку исходного XML и полноту списка адресов в новом аудите."
    if rule == "duplicate":
        return "Для сравнения нужны обе исходные страницы с заполненными Title. Проверьте охват и длину заголовков."
    if rule in _RULES:
        page = next((p for p in _rows(report.get("pages")) if p.get("url") == url), None)
        if not page:
            return "Исходный адрес не вошёл в новый отчёт. Проверьте лимит страниц и возможное перенаправление."
        if page.get("error") or page.get("code") != 200:
            return "Не удалось прочитать HTML по исходному адресу. Проверьте ответ сервера и разрешение на обход в robots.txt."
    return "Нет сопоставимых измерений по этому правилу и адресу. Проверьте полноту отчёта."


def verdict(task: dict, report: dict) -> tuple[str, str]:
    """Return a positive observation only. Missing evidence never resolves a task."""
    key, url = task.get("key"), task.get("url")
    if isinstance(report, dict) and isinstance(key, str) and _valid(url):
        for present, observation in _observations(report, key):
            if key == observation["key"] and url == observation["url"]:
                return ("present" if present else "fixed"), observation["detail"][:500]
        return "unknown", _missing(key, url, report)
    return "unknown", "Для проверки нужны полный отчёт, ключ задачи и исходный адрес."
