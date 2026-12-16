"""Small, read-only sample of a public site. No browser or API credentials."""
from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser


AGENT = "IndexReview"
MAX_BYTES = 4_000_000
REDIRECTS = {301, 302, 303, 307, 308}


def clean_url(raw):
    raw = raw.strip()
    if not raw or len(raw) > 2048 or re.search(r"[\x00-\x20\\]", raw):
        raise ValueError("Укажите домен без пробелов.")
    p = urlsplit(raw if "://" in raw else "https://" + raw)
    host = (p.hostname or "").encode("idna").decode("ascii").lower()
    if (p.scheme not in ("https", "http") or p.username is not None
            or ":" in p.netloc or p.query or p.fragment
            or not re.fullmatch(r"(?:[a-z0-9-]{1,63}\.)+[a-z][a-z0-9-]{1,62}", host)):
        raise ValueError("Нужен публичный домен без порта, параметров и логина.")
    return urlunsplit((p.scheme, host, quote(p.path or "/", safe="/%:@-._~"), "", ""))


def public_socket(address, timeout, *args, **kwargs):
    # Pin the actual TCP connection to the checked address, retaining the TLS name.
    for family, kind, proto, _, addr in socket.getaddrinfo(*address, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(addr[0])
        if not ip.is_global or ip.is_multicast or getattr(ip, "ipv4_mapped", None):
            continue
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(timeout)
            sock.connect(addr)
            return sock
        except OSError:
            sock.close()
    raise OSError("Нет соединения с публичным адресом")


@dataclass
class Response:
    url: str
    code: int
    body: str = ""
    location: str = ""
    robots: str = ""
    content_type: str = "text/html"


def fetch(url):
    p = urlsplit(clean_url(url))
    cls = http.client.HTTPSConnection if p.scheme == "https" else http.client.HTTPConnection
    conn = cls(p.hostname, timeout=8)
    conn._create_connection = public_socket
    try:
        conn.request("GET", p.path, headers={"User-Agent": AGENT + "/1.0", "Accept-Encoding": "identity"})
        res = conn.getresponse()
        body = ""
        mime = res.headers.get_content_type()
        if res.status == 200 and (mime.startswith("text/") or "xml" in mime):
            data = res.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("Файл больше 4 МБ.")
            body = data.decode(res.headers.get_content_charset() or "utf-8-sig", "replace")
        return Response(url, res.status, body, res.getheader("Location", ""),
                        res.getheader("X-Robots-Tag", ""), mime)
    finally:
        conn.close()


class Page(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.links, self.canonical, self.h1, self.directives = [], [], [], []
        self.contact_warnings = []
        self.excerpt = ""
        self.omit = []
        self.title = self.description = self.capture = ""
        self.feed(body)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "template", "noscript", "form", "svg", "nav", "footer", "textarea"):
            self.omit.append(tag)
        a = {k: v or "" for k, v in attrs}
        href = a.get("href", "").strip()
        if tag in ("title", "h1"):
            self.capture = tag
            if tag == "h1":
                self.h1.append("")
        if tag == "a" and href and not href.startswith("#"):
            label = a.get("aria-label", "").lower()
            if re.fullmatch(r"\+?\d{10,15}", href) and any(s in label for s in ("phone", "messenger", "телефон")):
                self.contact_warnings.append(f"{label[:40]} · в ссылке только цифры")
            elif re.search(r"\shttps?://", href) and not href.startswith(("http:", "https:", "mailto:")):
                self.contact_warnings.append("Перед URL в ссылке есть текст")
            else:
                self.links.append(href)
        if tag == "link" and "canonical" in a.get("rel", "").lower().split() and href:
            self.canonical.append(href)
        if tag == "meta":
            name, content = a.get("name", "").lower(), a.get("content", "")
            if name == "description":
                self.description = content.strip()
            if name in ("robots", "googlebot", "yandex", "yandexbot"):
                self.directives.append(name + ": " + content)

    def handle_data(self, data):
        if not self.omit and self.capture != "title" and len(self.excerpt) < 1200:
            self.excerpt = (self.excerpt + " " + " ".join(data[:2400].split())).strip()[:1200]
        if self.capture == "title":
            self.title += data
        elif self.capture == "h1":
            self.h1[-1] += data + " "

    def handle_endtag(self, tag):
        if self.omit and tag == self.omit[-1]:
            self.omit.pop()
        if tag == self.capture:
            self.capture = ""

    def sample(self):
        text = re.sub(r"\S+@\S+", "[почта]", self.excerpt)
        return re.sub(r"(?:\+?\d[\s().-]*){8,}", "[номер] ", text).strip()


def parse_map(body):
    if "<!" + "doctype" in body.lower():
        raise ValueError("Карта с DTD не поддерживается.")
    tree = ET.fromstring(body)
    kind = tree.tag.split("}")[-1]
    if kind not in ("urlset", "sitemapindex"):
        raise ValueError("Вместо карты получен другой документ.")
    return kind, [(node.text or "").strip() for node in tree.findall("./*/{*}loc") if node.text]


def audit(site, region, limit=8, get=fetch, pause=0.4, *, home_only=False):
    start = clean_url(site)
    if urlsplit(start).path != "/":
        raise ValueError("Введите адрес главной страницы без пути.")
    if not region.strip() or len(region) > 120 or not 1 <= limit <= 20:
        raise ValueError("Укажите регион и лимит от 1 до 20 страниц.")
    domain = urlsplit(start).hostname.removeprefix("www.")
    hosts = (domain, "www." + domain)
    out = dict(site=start, region=region.strip(), date=datetime.now().astimezone().isoformat(timespec="microseconds"),
               variants=[], maps=[], pages=[], tasks=[], notes=[], robots=[], listed=0, limit=limit)
    cache, policies, tasks = {}, {}, {}
    end = time.monotonic() + 100

    def task(priority, title, detail, evidence):
        if title not in tasks:
            tasks[title] = dict(priority=priority, title=title, detail=detail, evidence=[])
        if evidence not in tasks[title]["evidence"]:
            tasks[title]["evidence"].append(evidence)

    def local(url):
        url = clean_url(url)
        if urlsplit(url).hostname not in hosts:
            raise ValueError("Адрес вне проверяемого домена.")
        return url

    def request(url):
        if url not in cache:
            if time.monotonic() > end or len(cache) >= 50:
                raise ValueError("Достигнут лимит времени или запросов.")
            if cache:
                time.sleep(pause)
            try:
                cache[url] = get(url)
            except (OSError, http.client.HTTPException, LookupError, ValueError) as exc:
                cache[url] = Response(url, 0, str(exc)[:160])
        r = cache[url]
        if not r.code:
            raise ValueError("Ошибка загрузки " + url + " · " + r.body)
        return r

    def follow(url, check=True):
        for _ in range(6):
            url = local(url)
            if check and not policy(url).can_fetch(AGENT, url):
                raise ValueError("Обход ограничен в robots.txt · " + url)
            r = request(url)
            if r.code not in REDIRECTS:
                return r
            url = urljoin(url, r.location)
        raise ValueError("Слишком много перенаправлений.")

    def policy(url):
        root = urljoin(url, "/robots.txt")
        if root not in policies:
            r = follow(root, False)
            rules = RobotFileParser()
            if r.code in (404, 410):
                rules.allow_all = True
            elif r.code == 200 and r.body.lstrip()[:1] != "<":
                rules.parse(r.body.splitlines())
            else:
                raise ValueError(f"Не удалось прочитать {root} · HTTP {r.code}")
            policies[root] = rules
            out["robots"].append(dict(url=root, code=r.code, maps=[v[:2048] for v in (rules.site_maps() or [])[:10]]))
        return policies[root]

    home = follow(start)
    if home.code != 200 or "html" not in home.content_type:
        raise ValueError(f"Главная не вернула HTML с кодом 200 · HTTP {home.code}")
    root = urljoin(home.url, "/")
    out["site"] = home.url
    if home_only:
        page = Page(home.body)
        summary = "\n".join(filter(None, [
            " ".join(page.title.split())[:180], page.description[:280],
            " · ".join(" ".join(h.split())[:140] for h in page.h1[:3]), page.sample()[:650]
        ]))
        if not summary:
            raise ValueError("В исходном HTML главной страницы нет текста для сравнения.")
        return dict(site=start, date=out["date"], summary=summary)
    out["tilda"] = "t-records" in home.body and "tildacdn" in home.body
    for scheme in ("https", "http"):
        for host in hosts:
            url = f"{scheme}://{host}/"
            v = dict(url=url, code=0, target="")
            try:
                res = follow(url)
                v.update(code=cache[url].code, target=res.url, final=res.code)
            except ValueError as exc:
                v["target"] = str(exc)
            out["variants"].append(v)
    direct = [v["url"] for v in out["variants"] if v["code"] == 200]
    if len(direct) > 1:
        task(1, "Выбрать основной адрес", "Сравнить содержимое версий и данные поисковиков. Для дублей настроить постоянный редирект на выбранный HTTPS-адрес с сохранением пути.", ", ".join(direct) + " → 200")
    if home.url.startswith("http:"):
        task(1, "Проверить HTTPS", "Сначала проверить сертификат и загрузку ресурсов, затем настроить переход на HTTPS.", home.url)

    declared = [u for u in policy(home.url).site_maps() or [] if len(u) <= 2048]
    maps = list(dict.fromkeys(declared or [root + "sitemap.xml"]))
    if any(u.startswith("http:") for u in declared) and root.startswith("https:"):
        task(1, "Обновить ссылку на карту в robots.txt", "После выбора HTTPS указать адрес действующей карты по HTTPS.", next(u for u in declared if u.startswith("http:")))
    listed, visited = set(), set()
    queue = [home.url]
    while maps and len(visited) < 4:
        url = maps.pop(0)
        if url in visited:
            continue
        visited.add(url)
        try:
            r = follow(url)
            if r.code != 200:
                raise ValueError(f"HTTP {r.code}")
            kind, locs = parse_map(r.body)
            out["maps"].append(dict(url=url, count=len(locs), kind=kind))
            if kind == "sitemapindex":
                maps.extend(locs)
                continue
            old = sum(u.startswith("http:") for u in locs)
            out["maps"][-1]["http_count"] = old
            if old and root.startswith("https:"):
                task(1, "Исправить адреса в карте сайта", "Включить в карту основные HTTPS-адреса с ответом 200.", f"{url} · HTTP-адресов {old} из {len(locs)}")
            for u in locs:
                listed.add(u)
                try:
                    if urlsplit(u).hostname == urlsplit(root).hostname:
                        queue.append(local(root.rstrip("/") + urlsplit(local(u)).path))
                except ValueError:
                    continue
        except (ValueError, ET.ParseError) as exc:
            out["notes"].append(f"Карта {url[:250]} · {exc}")
    if maps:
        out["notes"].append("Обработано до четырёх карт. Число URL неполное.")
    out["listed"] = len(listed)
    if not listed:
        task(2, "Проверить карту сайта", "Найти действующий XML-файл, проверить его содержимое и добавить в кабинеты поисковиков.", "Не получен список URL.")
    if listed and len(listed) <= 2:
        task(2, "Сверить карту с целями сайта", "Проверить, перечислены ли ключевые публичные страницы. Для небольшого сайта короткая карта может быть полной.", f"В прочитанных картах {len(listed)} URL.")

    seen, titles = set(), {}
    for url in queue:
        if len(out["pages"]) >= limit:
            break
        if url in seen:
            continue
        seen.add(url)
        item = dict(url=url, code=0, title="", h1=[], canonical="", directives="", description="", mapped=url in listed)
        out["pages"].append(item)
        try:
            r = follow(url)
            item.update(code=r.code, url=r.url, mapped=r.url in listed)
            seen.add(r.url)
            if r.code != 200:
                task(1, "Проверить недоступные адреса", "Исправить ссылки или восстановить нужные страницы. Сверить ответ для поискового робота.", f"{r.url} · {r.code}")
                continue
            if "html" not in r.content_type:
                item["error"] = "Не HTML"
                continue
            page = Page(r.body)
            for warning in page.contact_warnings:
                task(2, "Проверить кнопки связи", "Проверить кликом на телефоне и компьютере. Для звонка нужен адрес tel:, для мессенджера — прямая ссылка на профиль без вводного текста.", r.url + " · " + warning)
            title = " ".join(page.title.split())[:300]
            directives = " ".join([r.robots] + page.directives).strip()
            canonical = urljoin(r.url, page.canonical[0]) if page.canonical else ""
            item.update(title=title, description=page.description[:400], h1=[" ".join(h.split())[:250] for h in page.h1[:6]],
                        canonical=canonical[:500], directives=directives[:300], canonical_count=len(page.canonical),
                        noindex=bool(re.search(r"\b(noindex|none)\b", directives, re.I)),
                        contact_warnings=page.contact_warnings[:10], excerpt=page.sample())
            if item["noindex"]:
                task(1, "Проверить запрет индексации", "Уточнить, для какого робота действует запрет. Снять его только с нужных для поиска страниц.", r.url + " · " + directives[:100])
            if len(page.canonical) > 1 or (canonical and clean_compare(canonical) != r.url):
                task(1 if canonical.startswith("http:") and r.url.startswith("https:") else 2,
                     "Проверить canonical", "Сверить предпочтительный адрес с редиректами и картой. У дублей ссылка на другую страницу может быть намеренной.", r.url + " → " + canonical[:300])
            if not title or title in titles:
                task(2, "Проверить заголовки Title", "Для каждой важной страницы указать заголовок, точно описывающий её содержание.", r.url + (" · повтор " + titles[title] if title else " · пусто"))
            titles[title] = r.url
            if not any(item["h1"]):
                task(3, "Проверить видимый заголовок", "В исходном HTML не найден текст H1. Проверить страницу в браузере и уточнить тему заголовка.", r.url)
            for href in page.links:
                try:
                    target = local(urljoin(r.url, href.split("#")[0]))
                except ValueError:
                    continue
                p = urlsplit(target)
                if p.hostname == urlsplit(root).hostname and not re.search(r"\.(?:pdf|zip|png|jpe?g|gif|webp|svg|mp4)$", p.path, re.I):
                    queue.append(local(root.rstrip("/") + p.path))
        except ValueError as exc:
            item["error"] = str(exc)
            out["notes"].append(url + " · " + str(exc))
    if set(queue) - seen:
        out["notes"].append("Достигнут лимит страниц. Остались непроверенные ссылки.")
    task(2, "Проверить присутствие в поиске", "Сверить важные URL в Яндекс Вебмастере и Google Search Console. Записать выбранный роботом адрес и причины исключения.", "Статусы в поиске пока неизвестны.")
    task(3, "Сверить аудиторию сайта", "Проверить соответствие языка и содержания целевой аудитории. Для локального проекта дополнительно сверить регион и контакты.", "Целевая география · " + region.strip())
    out["tasks"] = sorted(tasks.values(), key=lambda t: t["priority"])
    return out


def clean_compare(url):
    try:
        return clean_url(url)
    except ValueError:
        return url
