import json
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import integrations as api
import llm


SITE = "https://example.ru/"
CONFIG = {"wm_token": "fake-webmaster-token", "metrika_token": "fake-metrika-token",
          "counter_id": "123456", "key": "fake-ai-secret", "folder": "example-folder"}


def host(name="example.ru", scheme="https", verified=True):
    return {"verified": verified, "ascii_host_url": f"{scheme}://{name}/",
            "host_id": f"{scheme}:{name}:{443 if scheme == 'https' else 80}"}


def response(data, code=200):
    return Mock(status=code, read=Mock(return_value=json.dumps(data).encode()))


class IntegrationsTest(unittest.TestCase):
    def test_prompt_files(self):
        role = llm.instructions()
        for name in llm.SYSTEM_FILES:
            self.assertIn((llm.ROOT / name).read_text(encoding="utf8").strip(),role)
        self.assertNotIn(llm.brief_template(),role)
        with patch.object(llm,"SYSTEM_FILES",("missing.md",)):
            with self.assertRaisesRegex(ValueError,"missing.md"):
                api.advice({"pages":[],"tasks":[]},CONFIG)
        self.client.assert_not_called()

    def setUp(self):
        patcher = patch("integrations.http.client.HTTPSConnection")
        self.addCleanup(patcher.stop)
        self.client = patcher.start()
        self.conn = self.client.return_value

    def responses(self, *items):
        self.conn.getresponse.side_effect = [response(x) if isinstance(x, dict) else x for x in items]

    def test_sync_does_not_call_ai(self):
        self.assertEqual(api.sync(SITE, {"key": CONFIG["key"]}), {})
        self.client.assert_not_called()

    def test_verified_mirror_and_counter(self):
        preferred = host("www.example.ru", "http")
        self.responses({"user_id": 17}, {"hosts": [host("other.ru"), host(verified=False),
                        dict(host(), main_mirror=preferred), preferred]},
                       {"searchable_pages_count": 0, "excluded_pages_count": 10},
                       {"counter": {"id": 123456, "site2": {"site": "other.ru"},
                                    "mirrors2": [{"site": "example.ru"}]}},
                       {"totals": [13.0], "sampled": False})
        result = api.sync(SITE, CONFIG)
        self.assertEqual(result["webmaster"]["host"], "http://www.example.ru/")
        self.assertEqual(result["webmaster"]["searchable_pages_count"], 0)
        self.assertEqual(result["metrika"]["organic_visits"], 13)
        requests = self.conn.request.call_args_list
        self.assertEqual(requests[2].args[1], "/v4/user/17/hosts/http:www.example.ru:80/summary")
        self.assertTrue(all(req.args[0] == "GET" for req in requests))
        self.assertEqual([c.args[0] for c in self.client.call_args_list], [api.WM]*3 + [api.METRIKA]*2)
        query = parse_qs(urlsplit(requests[-1].args[1]).query)
        self.assertEqual(query["date1"], ["28daysAgo"])
        self.assertEqual(query["date2"], ["yesterday"])
        self.assertIn("TrafficSource=='organic'", query["filters"][0])
        self.assertIn("startURLDomain=.('example.ru','www.example.ru')", query["filters"][0])
        self.assertEqual(requests[-1].kwargs["headers"]["Authorization"], "OAuth " + CONFIG["metrika_token"])
        self.assertNotIn("fake-", str(result))

    def test_other_property_and_counter_rejected_before_report(self):
        self.responses({"user_id": 9}, {"hosts": [host(verified=False), host("other-example.ru"),
                        host("private.example.ru"), dict(host(), host_id="../x")]},
                       {"counter": {"id": 123456, "site": "example.ru.another.ru"}})
        data = api.sync(SITE, CONFIG)
        self.assertFalse(data["webmaster"]["ok"])
        self.assertFalse(data["metrika"]["ok"])
        self.assertEqual(self.conn.request.call_count, 3)

    def test_partial_error_does_not_reveal_response_or_block_metrika(self):
        self.responses(response({"error": CONFIG["wm_token"]}, 403),
                       {"counter": {"id": 123456, "site": "https://www.example.ru/shop"}},
                       {"totals": [6], "sampled": True})
        data = api.sync(SITE, CONFIG)
        self.assertIn("403", data["webmaster"]["summary"])
        self.assertNotIn(CONFIG["wm_token"], str(data))
        self.assertTrue(data["metrika"]["ok"])
        self.assertTrue(data["metrika"]["sampled"])

    def test_invalid_parameters_do_not_send_secrets(self):
        values = api.sync(SITE, dict(CONFIG, wm_token="secret\nheader", counter_id="../other"))
        self.assertFalse(values["webmaster"]["ok"])
        self.assertFalse(values["metrika"]["ok"])
        self.client.assert_not_called()

    def test_missing_counts_or_timeout_are_not_reported_as_zero(self):
        self.responses({"user_id": 9}, {"hosts": [host()]}, {"searchable_pages_count": None},
                       TimeoutError(CONFIG["key"]))
        data = api.sync(SITE, CONFIG)
        self.assertFalse(data["webmaster"]["ok"])
        self.assertNotIn("searchable_pages_count", data["webmaster"])
        self.assertFalse(data["metrika"]["ok"])
        self.assertNotIn(CONFIG["key"], str(data))

    def test_ai_minimal_fields(self):
        self.responses({"choices": [{"message": {"content": "Отчёт " + CONFIG["key"]}}]})
        report = {"site": SITE, "config": CONFIG, "pages": [], "tasks": [],
                  "integrations": {"webmaster": {"ok": True, "searchable_pages_count": 7,
                                                   "wm_token": CONFIG["wm_token"]}}}
        self.assertEqual(api.advice(report, CONFIG), "Отчёт [скрыто]")
        args = self.conn.request.call_args
        self.assertEqual(args.args, ("POST", "/v1/chat/completions"))
        self.assertEqual(args.kwargs["headers"]["OpenAI-Project"], CONFIG["folder"])
        self.assertEqual(args.kwargs["headers"]["Authorization"], "Api-Key " + CONFIG["key"])
        self.assertNotIn(b"fake-", args.kwargs["body"])
        data = json.loads(args.kwargs["body"])
        self.assertEqual(data["model"], f"gpt://{CONFIG['folder']}/yandexgpt-5.1")
        self.assertEqual(json.loads(data["messages"][1]["content"])["webmaster"]["searchable_pages_count"], 7)

    def test_ai_failures_are_safe(self):
        self.responses(response({"message": CONFIG["key"]}, 401), {"choices": []})
        for _ in range(2):
            with self.assertRaises(ValueError) as caught:
                api.advice({"pages": [], "tasks": []}, CONFIG)
            self.assertNotIn(CONFIG["key"], str(caught.exception))


if __name__ == "__main__":
    unittest.main()
