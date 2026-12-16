import unittest
from copy import deepcopy
from urllib.parse import urlsplit

from audit import Response, audit
from verification import findings, verdict


ROOT = "https://example.org/"
ITEM = ROOT + "product"
MAP = ROOT + "sitemap.xml"


def sample(fixed=False):
    """Two snapshots through the production parser, with no network calls."""
    def get(url):
        path = urlsplit(url).path
        if path == "/robots.txt":
            return Response(url, 200, "User-agent: *\nDisallow: /private\nSitemap: " + MAP)
        if url.startswith(("http:", "https://www.")):
            return Response(url, 301, location=ROOT)
        if url == MAP:
            entry = ITEM if fixed else ITEM.replace("https:", "http:")
            return Response(url, 200, f"<urlset><url><loc>{entry}</loc></url></urlset>")
        if url == ROOT:
            return Response(url, 200, '<title>Магазин</title><h1>Магазин</h1>'
                            '<a href="/private">Закрыто</a><a href="/other">Ещё</a>')
        if url == ITEM and not fixed:
            return Response(url, 200, '<title>Магазин</title><link rel="canonical" href="/product">'
                            '<link rel="canonical" href="/"><a href="12345678901" aria-label="phone"></a>',
                            robots="follow, " * 50 + "NOINDEX")
        if url == ITEM or (url == ROOT + "other" and fixed):
            return Response(url, 200, f'<title>{path}</title><h1>Тема</h1><link rel="canonical" href="{path}">')
        if url == ROOT + "other":
            return Response(url, 404)
        raise AssertionError(url)

    return audit(ROOT, "Тест", pause=0, get=get)


def legacy(report):
    report = deepcopy(report)
    for page in report["pages"]:
        for field in ("noindex", "canonical_count", "contact_warnings"):
            page.pop(field, None)
    for entry in report["maps"]:
        entry.pop("http_count", None)
    return report


def by_rule(report):
    return {item["key"].split(":")[0]: item for item in findings(report)}


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.before = sample()
        self.after = sample(fixed=True)
        self.tasks = by_rule(self.before)
        self.product = self.after["pages"][1]
        self.assertEqual(self.product["url"], ITEM)

    def check_status(self, task, report, status):
        actual, evidence = verdict(task, report)
        self.assertEqual(actual, status, (task, evidence))
        self.assertTrue(0 < len(evidence) <= 500)

    def test_full_cycle_and_regression(self):
        tasks = findings(self.before)
        self.assertEqual(set(self.tasks), {"http", "h1", "noindex", "canonical", "contact", "duplicate", "map_http"})
        self.assertEqual(len(tasks), len(self.tasks))
        self.assertEqual(findings(self.after), [])
        self.assertEqual([t["priority"] for t in tasks], sorted(t["priority"] for t in tasks))
        for task in tasks:
            self.assertIn(task["priority"], (1, 2, 3))
            for field, bound in dict(key=160, title=160, detail=1000, check=500, url=2048).items():
                self.assertTrue(0 < len(task[field]) <= bound)
            self.check_status(task, self.before, "present")
            self.check_status(task, self.after, "fixed")
            edited = dict(task, title="Изменено", check="", detail="Исправлено")
            self.check_status(edited, self.before, "present")
            self.check_status(dict(task, url=ROOT + "changed"), self.after, "unknown")

    def test_legacy_reports(self):
        old = legacy(self.before)
        self.assertEqual(set(by_rule(old)), set(self.tasks))
        older_clean = legacy(self.after)
        for rule in ("contact", "canonical", "map_http"):
            self.check_status(self.tasks[rule], old, "present")
            self.check_status(self.tasks[rule], older_clean, "unknown")
        self.check_status(self.tasks["noindex"], old, "present")
        self.check_status(self.tasks["noindex"], dict(old, tasks=[]), "unknown")
        self.check_status(self.tasks["noindex"], older_clean, "fixed")

    def test_missing_or_failed_page(self):
        for changes in ({"code": 0}, {"code": 503}, {"error": "Не HTML"},
                        {"url": ITEM + "/"}, {"url": ITEM.replace("https:", "http:")}):
            followup = deepcopy(self.after)
            followup["pages"][1].update(changes)
            for rule in ("canonical", "contact", "noindex", "h1", "duplicate"):
                self.check_status(self.tasks[rule], followup, "unknown")
        self.after["pages"] = self.after["pages"][:1]
        for rule in ("http", "canonical", "contact", "noindex", "h1", "duplicate"):
            self.check_status(self.tasks[rule], self.after, "unknown")

    def test_status_requires_a_usable_response(self):
        task = self.tasks["http"]
        page = next(p for p in self.after["pages"] if p["url"] == task["url"])
        page.update(code=503)
        self.check_status(task, self.after, "present")
        page.update(code=200, error="Не HTML")
        self.check_status(task, self.after, "unknown")
        page.update(code=0, error="Закрыто в robots.txt")
        self.check_status(task, self.after, "unknown")
        self.assertNotIn("http", by_rule(self.after))

    def test_unknown_explains_which_measurement_is_missing(self):
        task = self.tasks["noindex"]
        self.product.update(code=0, error="Нет ответа")
        self.assertIn("HTML", verdict(task, self.after)[1])
        self.assertIn("лимит", verdict(task, dict(self.after, pages=[]))[1])
        self.assertIn("XML", verdict(self.tasks["map_http"], dict(self.after, maps=[]))[1])

    def test_missing_fields_and_empty_title(self):
        self.product["title"] = ""
        title = by_rule(self.after)["title"]
        self.check_status(self.tasks["duplicate"], self.after, "unknown")
        self.product.pop("title")
        self.product.pop("h1")
        self.product.pop("noindex")
        self.product.pop("directives")
        self.product.update(canonical="", canonical_count=0)
        for task in [title, self.tasks["noindex"], self.tasks["h1"], self.tasks["canonical"]]:
            self.check_status(task, self.after, "unknown")
        self.product.update(title="Тема", canonical=ROOT, canonical_count=1)
        self.check_status(title, self.after, "fixed")
        self.check_status(self.tasks["canonical"], self.after, "present")

    def test_duplicate_identity_includes_both_addresses(self):
        task = self.tasks["duplicate"]
        self.before["pages"].reverse()
        self.assertEqual(by_rule(self.before)["duplicate"]["key"], task["key"])
        self.before["pages"].append(dict(self.before["pages"][-1], url=ROOT + "another"))
        self.check_status(task, self.before, "present")
        self.before["pages"] = [p for p in self.before["pages"] if p["url"] != ITEM]
        self.check_status(task, self.before, "unknown")
        self.assertNotEqual(task["key"], by_rule(self.before)["duplicate"]["key"])

    def test_home_variants_and_http(self):
        multiple = deepcopy(self.before)
        multiple["variants"][1].update(code=200)
        task = by_rule(multiple)["variants"]
        self.check_status(task, self.after, "fixed")
        old_root = ROOT.replace("https:", "http:")
        old_home = by_rule(dict(multiple, site=old_root))
        self.check_status(old_home["variants"], self.after, "fixed")
        http = old_home["https"]
        self.check_status(http, self.after, "fixed")
        self.check_status(task, dict(self.after, pages=[]), "unknown")
        self.after["variants"][2].update(code=302)
        self.check_status(http, self.after, "unknown")
        self.check_status(task, self.after, "unknown")
        self.after["variants"].pop()
        self.check_status(task, self.after, "unknown")

    def test_map_must_be_read_again_at_same_address(self):
        missing = dict(self.before, maps=[], notes=["Карта " + MAP + " · HTTP 503"], listed=0)
        task = by_rule(missing)["sitemap"]
        self.check_status(task, self.after, "fixed")
        for changed in (dict(self.after, notes=["Карта index.xml · HTTP 503"]),
                        dict(self.after, notes=["Обработано до четырёх карт. Число URL неполное."]),
                        dict(self.after, maps=[dict(self.after["maps"][0], url=ROOT + "new.xml")])):
            self.check_status(task, changed, "unknown")
            self.check_status(self.tasks["map_http"], changed, "unknown")
        self.check_status(self.tasks["map_http"], missing, "unknown")

    def test_robots_sitemap(self):
        self.before["robots"][0]["maps"] = [MAP.replace("https:", "http:")]
        task = by_rule(self.before)["robots_map"]
        self.check_status(task, self.after, "fixed")
        self.check_status(task, dict(self.after, maps=[]), "unknown")
        self.after["robots"][0]["maps"] = []
        self.check_status(task, self.after, "unknown")

    def test_incomplete_and_invalid_inputs(self):
        for report in ({}, {"site": "bad"}, {"site": ROOT, "pages": [None], "maps": False},
                       {"site": ROOT, "pages": [{"url": "https://outside.example/", "code": 404}]}):
            self.assertEqual(findings(report), [])
            self.check_status(self.tasks["canonical"], report, "unknown")
        self.check_status({"key": "custom", "url": ROOT}, self.after, "unknown")


if __name__ == "__main__":
    unittest.main()
