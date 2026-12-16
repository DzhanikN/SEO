import unittest
from unittest.mock import patch
from urllib.parse import urlsplit


from audit import Page, Response, audit, clean_url, parse_map, public_socket


def site(url):
    path = urlsplit(url).path
    if path == "/robots.txt":
        return Response(url, 200, "User-agent: *\nDisallow: /private\nSitemap: https://shop.ru/index.xml")
    if url.startswith(("http:", "https://www.")):
        return Response(url, 301, location="https://shop.ru/")
    if path == "/index.xml":
        return Response(url, 200, "<sitemapindex><sitemap><loc>https://shop.ru/map.xml</loc></sitemap></sitemapindex>")
    if path == "/map.xml":
        return Response(url, 200, '<urlset xmlns="urn:example"><url><loc>http://shop.ru/</loc></url>'
                        '<url><loc>http://shop.ru/product</loc></url></urlset>')
    if path == "/":
        return Response(url, 200, '<title>Магазин</title><h1>Мой <b>магазин</b></h1>'
                        '<link rel="canonical" href="http://shop.ru"><a href="/private">a</a>'
                        '<a href="https://outside.ru/">b</a><a href="/broken">c</a>')
    if path == "/product":
        return Response(url, 200, '<title>Магазин</title><meta name="robots" content="noindex,follow">')
    if path == "/broken":
        return Response(url, 404)
    raise AssertionError(url)


class Checks(unittest.TestCase):
    def test_contact_links(self):
        page = Page('<a href="12345678901" aria-label="maxmessenger"></a>'
                    '<a href="Текст https://max.ru/test"></a><a href="12345678901">Артикул</a>')
        self.assertEqual(len(page.contact_warnings), 2)
        self.assertEqual(page.links, ["12345678901"])

    def test_sample(self):
        result = audit("shop.ru", "Москва", get=site, pause=0)
        self.assertEqual(result["listed"], 2)
        self.assertEqual(result["pages"][0]["h1"], ["Мой магазин"])
        self.assertFalse(result["pages"][0]["mapped"])
        self.assertEqual(result["variants"][1]["code"], 301)
        self.assertIn("robots.txt", result["pages"][2]["error"])
        self.assertEqual(result["pages"][3]["code"], 404)
        names = [t["title"] for t in result["tasks"]]
        self.assertNotIn("Выбрать основной адрес", names)
        for name in ("Проверить canonical", "Проверить запрет индексации", "Проверить заголовки Title",
                     "Проверить недоступные адреса", "Исправить адреса в карте сайта"):
            self.assertIn(name, names)

    def test_unavailable_map(self):
        def missing(url):
            if url.endswith(".xml"):
                return Response(url, 503)
            return site(url)
        result = audit("shop.ru", "Москва", 1, missing, 0)
        self.assertIn("503", result["notes"][0])
        self.assertEqual(len(result["pages"]), 1)
        self.assertIn("Проверить карту сайта", [t["title"] for t in result["tasks"]])

    def test_restricted_urls(self):
        for name in ("file:///secret", "localhost", "127.0.0.1", "example.org:8000", "https://test@example.org", "site.ru/?q=1"):
            with self.assertRaises(ValueError):
                clean_url(name)
        with patch("audit.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("192.168.1.1", 80))]):
            with self.assertRaises(OSError):
                public_socket(("site.ru", 80), 1)
        with self.assertRaises(ValueError):
            parse_map("<!DOCTYPE html><html/>")
