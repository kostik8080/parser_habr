"""Юнит-тесты сборщика и доставки: нормализация URL, разбор HTML/RSS, даты,
.env, деление текста сводки на части (notifier).

Запуск:
    python _test_collector.py
или
    python -m unittest _test_collector -v

Только стандартная библиотека. Сеть не трогают — тестируется чистая логика.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

# collector.py на импорте требует ключи окружения: подставляем заглушки,
# чтобы тесты шли без настроенного .env и без доступа к Supabase
os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "test-key")

import collector  # noqa: E402
import summarizer  # noqa: E402
import notifier  # noqa: E402


class NormalizeUrlTests(unittest.TestCase):
    def test_removes_utm_and_tracking(self):
        self.assertEqual(
            collector.normalize_url(
                "https://habr.com/ru/articles/1/?utm_source=rss&utm_medium=feed&ref=feed&fbclid=abc&gclid=x&yclid=y"
            ),
            "https://habr.com/ru/articles/1",
        )

    def test_keeps_meaningful_params(self):
        self.assertEqual(
            collector.normalize_url("https://habr.com/ru/articles/1/?page=2&sort=new"),
            "https://habr.com/ru/articles/1?page=2&sort=new",
        )

    def test_strips_trailing_slash(self):
        self.assertEqual(
            collector.normalize_url("https://habr.com/ru/articles/1/"),
            "https://habr.com/ru/articles/1",
        )

    def test_case_insensitive_param_names(self):
        self.assertEqual(
            collector.normalize_url("https://habr.com/ru/articles/1/?UTM_SOURCE=rss"),
            "https://habr.com/ru/articles/1",
        )

    def test_empty(self):
        self.assertEqual(collector.normalize_url(""), "")
        self.assertEqual(collector.normalize_url("   "), "")


class StripHtmlTests(unittest.TestCase):
    def test_removes_tags_and_unescapes(self):
        self.assertEqual(collector.strip_html("<p>Привет &amp; пока</p>"), "Привет & пока")

    def test_collapses_whitespace(self):
        self.assertEqual(collector.strip_html("<b>a</b>  <i>b</i>"), "a b")

    def test_empty(self):
        self.assertEqual(collector.strip_html(""), "")
        self.assertEqual(collector.strip_html(None), "")


class ExtractImageTests(unittest.TestCase):
    def test_finds_img_src(self):
        self.assertEqual(
            collector.extract_image('текст <img alt="x" src="https://habr.com/pic/1.jpg"> конец'),
            "https://habr.com/pic/1.jpg",
        )

    def test_no_image(self):
        self.assertIsNone(collector.extract_image("<p>текст без картинки</p>"))
        self.assertIsNone(collector.extract_image(""))
        self.assertIsNone(collector.extract_image(None))


class PubDateTests(unittest.TestCase):
    def test_offset_converted_to_utc(self):
        self.assertEqual(
            collector.parse_pubdate("Fri, 14 Nov 2026 10:00:00 +0300"),
            "2026-11-14T07:00:00+00:00",
        )

    def test_gmt_kept_as_utc(self):
        self.assertEqual(
            collector.parse_pubdate("Fri, 14 Nov 2026 10:00:00 GMT"),
            "2026-11-14T10:00:00+00:00",
        )

    def test_garbage_returns_none(self):
        self.assertIsNone(collector.parse_pubdate("не дата"))
        self.assertIsNone(collector.parse_pubdate(None))
        self.assertIsNone(collector.parse_pubdate(""))


class HelperTests(unittest.TestCase):
    def test_local_strips_namespace(self):
        self.assertEqual(
            collector.local("{http://purl.org/dc/elements/1.1/}creator"),
            "creator",
        )

    def test_child_text_reads_direct_children_only(self):
        xml = ET.fromstring("<item><title>t</title><sub><title>x</title></sub></item>")
        self.assertEqual(collector.child_text(xml, "title"), "t")

    def test_child_text_missing(self):
        xml = ET.fromstring("<item></item>")
        self.assertIsNone(collector.child_text(xml, "title"))

    def test_child_texts_reads_all_and_skips_empty(self):
        xml = ET.fromstring("<item><category>a</category><category></category><category>b</category></item>")
        self.assertEqual(collector.child_texts(xml, "category"), ["a", "b"])
        self.assertEqual(collector.child_texts(xml, "title"), [])


RSS_SAMPLE = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<rss version="2.0"><channel><title>Habr</title>\n'
    "<item>\n"
    "    <title>Статья про Python</title>\n"
    "    <link>https://habr.com/ru/articles/111/?utm_source=rss</link>\n"
    "    <description>Текст &lt;b&gt;с разметкой&lt;/b&gt; "
    '&lt;img src="https://habr.com/pic/1.jpg"&gt;</description>\n'
    "    <pubDate>Fri, 14 Nov 2026 10:00:00 +0000</pubDate>\n"
    '    <dc:creator xmlns:dc="http://purl.org/dc/elements/1.1/">krox</dc:creator>\n'
    "    <category>Python</category>\n"
    "    <category>Машинное обучение</category>\n"
    "</item>\n"
    "<item>\n"
    "    <title>Без ссылки и даты</title>\n"
    "    <description>просто текст</description>\n"
    "</item>\n"
    "</channel></rss>"
)


class ParseFeedTests(unittest.TestCase):
    def test_parses_fields_of_first_item(self):
        entries = collector.parse_feed(RSS_SAMPLE.encode("utf-8"))
        self.assertEqual(len(entries), 2)
        first = entries[0]
        self.assertEqual(first["title"], "Статья про Python")
        self.assertEqual(first["material_url"], "https://habr.com/ru/articles/111")
        self.assertEqual(first["image_url"], "https://habr.com/pic/1.jpg")
        self.assertEqual(first["published_at"], "2026-11-14T10:00:00+00:00")
        self.assertEqual(first["description"], "Текст с разметкой")
        self.assertEqual(first["author_alias"], "krox")
        self.assertEqual(first["hubs"], ["Python", "Машинное обучение"])

    def test_missing_fields_become_empty_or_none(self):
        entries = collector.parse_feed(RSS_SAMPLE.encode("utf-8"))
        second = entries[1]
        self.assertEqual(second["material_url"], "")
        self.assertIsNone(second["published_at"])
        self.assertIsNone(second["image_url"])
        self.assertIsNone(second["author_alias"])
        self.assertEqual(second["hubs"], [])


class LoadEnvTests(unittest.TestCase):
    def test_reads_values_and_keeps_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                "TEST_COLLECTOR_A=1\n"
                "# комментарий\n"
                "строка без знака равенства\n"
                'TEST_COLLECTOR_B="в кавычках"\n',
                encoding="utf-8",
            )
            os.environ["TEST_COLLECTOR_A"] = "existing"
            try:
                collector.load_env(path)
                self.assertEqual(os.environ["TEST_COLLECTOR_A"], "existing")
                self.assertEqual(os.environ["TEST_COLLECTOR_B"], "в кавычках")
            finally:
                os.environ.pop("TEST_COLLECTOR_A", None)
                os.environ.pop("TEST_COLLECTOR_B", None)


class KindFromUrlTests(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(summarizer.kind_from_url("https://habr.com/ru/users/krox/"), "author")
        self.assertEqual(summarizer.kind_from_url("https://habr.com/ru/hubs/rust/"), "hub")
        self.assertEqual(summarizer.kind_from_url("https://habr.com/ru/companies/beget/"), "company")
        self.assertEqual(summarizer.kind_from_url("https://habr.com/ru/articles/1"), "unknown")
        self.assertEqual(summarizer.kind_from_url(""), "unknown")

    def test_alias_from_url(self):
        self.assertEqual(summarizer.alias_from_url("https://habr.com/ru/users/krox/"), "krox")
        self.assertEqual(summarizer.alias_from_url("https://habr.com/ru/companies/beget/"), "beget")
        self.assertEqual(summarizer.alias_from_url("https://habr.com/ru/hubs/rust/"), "rust")
        self.assertEqual(summarizer.alias_from_url(""), "")


SUBS_SAMPLE = [
    {"id": 1, "url": "https://habr.com/ru/users/krox/", "title": "krox"},
    {"id": 2, "url": "https://habr.com/ru/hubs/python/", "title": "Python"},
    {"id": 3, "url": "https://habr.com/ru/companies/beget/", "title": "Блог компании Beget"},
]


class MatchSubscriptionsTests(unittest.TestCase):
    def test_author_matches_by_alias(self):
        event = {"hubs": ["Rust"], "author_alias": "krox"}
        self.assertEqual(
            [s["id"] for s in summarizer.match_subscriptions(event, SUBS_SAMPLE)],
            [1],
        )

    def test_hub_matches_by_title_case_insensitive(self):
        event = {"hubs": ["python"], "author_alias": "someone-else"}
        self.assertEqual(
            [s["id"] for s in summarizer.match_subscriptions(event, SUBS_SAMPLE)],
            [2],
        )

    def test_company_matches_category_without_prefix(self):
        event = {"hubs": ["Beget"], "author_alias": "denis-19"}
        self.assertEqual(
            [s["id"] for s in summarizer.match_subscriptions(event, SUBS_SAMPLE)],
            [3],
        )

    def test_company_matches_title_with_prefix(self):
        event = {"hubs": ["Блог компании Beget"], "author_alias": "x"}
        self.assertEqual(
            [s["id"] for s in summarizer.match_subscriptions(event, SUBS_SAMPLE)],
            [3],
        )

    def test_article_can_match_several_subscriptions(self):
        event = {"hubs": ["Python"], "author_alias": "krox"}
        self.assertEqual(
            [s["id"] for s in summarizer.match_subscriptions(event, SUBS_SAMPLE)],
            [1, 2],
        )

    def test_hub_matches_ignoring_punctuation(self):
        subs = [{"id": 9, "url": "https://habr.com/ru/hubs/nodejs/", "title": "Node.JS"}]
        event = {"hubs": ["nodejs"], "author_alias": "x"}
        self.assertEqual([s["id"] for s in summarizer.match_subscriptions(event, subs)], [9])

    def test_hub_matches_by_slug_when_title_differs(self):
        subs = [{"id": 11, "url": "https://habr.com/ru/hubs/html5/", "title": "HTML"}]
        event = {"hubs": ["html5"], "author_alias": "x"}
        self.assertEqual([s["id"] for s in summarizer.match_subscriptions(event, subs)], [11])

    def test_company_matches_by_slug_against_category(self):
        subs = [{"id": 10, "url": "https://habr.com/ru/companies/ruvds/", "title": "RUVDS.com"}]
        event = {"hubs": ["RUVDS"], "author_alias": "x"}
        self.assertEqual([s["id"] for s in summarizer.match_subscriptions(event, subs)], [10])

    def test_no_match(self):
        event = {"hubs": ["Дизайн"], "author_alias": "other"}
        self.assertEqual(summarizer.match_subscriptions(event, SUBS_SAMPLE), [])

    def test_missing_event_fields(self):
        self.assertEqual(summarizer.match_subscriptions({}, SUBS_SAMPLE), [])


class BuildSummaryTextTests(unittest.TestCase):
    SINCE = datetime(2026, 11, 14, 17, 0, tzinfo=timezone.utc)
    UNTIL = datetime(2026, 11, 15, 17, 0, tzinfo=timezone.utc)

    def test_empty_period(self):
        text = summarizer.build_summary_text([], self.SINCE, self.UNTIL)
        self.assertIn("Новых статей по подпискам: 0", text)
        self.assertIn("Новых статей по подпискам нет.", text)
        self.assertIn("14.11.2026 17:00 UTC", text)

    def test_contains_title_url_author_and_labels(self):
        event = {
            "title": "Статья про Python",
            "material_url": "https://habr.com/ru/articles/111",
            "author_alias": "krox",
            "hubs": ["Python", "Машинное обучение"],
        }
        subs = [SUBS_SAMPLE[0], SUBS_SAMPLE[1]]
        text = summarizer.build_summary_text([(event, subs)], self.SINCE, self.UNTIL)
        self.assertIn("Новых статей по подпискам: 1", text)
        self.assertIn("Статья про Python", text)
        self.assertIn("https://habr.com/ru/articles/111", text)
        self.assertIn("автор: @krox", text)
        self.assertIn("хабы: Python, Машинное обучение", text)
        self.assertIn("по подпискам: krox, Python", text)

    def test_title_falls_back_to_url(self):
        event = {"title": "", "material_url": "https://habr.com/ru/articles/222", "author_alias": None, "hubs": []}
        text = summarizer.build_summary_text([(event, [SUBS_SAMPLE[2]])], self.SINCE, self.UNTIL)
        self.assertIn("https://habr.com/ru/articles/222", text)
        self.assertIn("по подпискам: Блог компании Beget", text)


class SplitTextTests(unittest.TestCase):
    def test_short_text_single_part(self):
        self.assertEqual(notifier.split_text("короткий текст"), ["короткий текст"])

    def test_empty_returns_no_parts(self):
        self.assertEqual(notifier.split_text(""), [])

    def test_packs_lines_under_limit(self):
        lines = ["a" * 5, "b" * 5, "c" * 5]
        parts = notifier.split_text("\n".join(lines), limit=12)
        self.assertTrue(all(len(p) <= 12 for p in parts))
        # без сверхдлинных строк текст собирается обратно без потерь
        self.assertEqual("\n".join(parts), "\n".join(lines))

    def test_hard_splits_oversized_line(self):
        parts = notifier.split_text("x" * 25, limit=10)
        self.assertEqual(parts, ["x" * 10, "x" * 10, "x" * 5])

    def test_exact_limit_not_split(self):
        self.assertEqual(notifier.split_text("a" * 10, limit=10), ["a" * 10])


class NotifierEnvTests(unittest.TestCase):
    def test_main_fails_without_telegram_env(self):
        # без TELEGRAM_* доставка отказывается сразу, до любых обращений к сети
        token_backup = os.environ.pop("TELEGRAM_BOT_TOKEN", None)
        chat_backup = os.environ.pop("TELEGRAM_CHAT_ID", None)
        try:
            self.assertEqual(notifier.main(), 1)
        finally:
            if token_backup is not None:
                os.environ["TELEGRAM_BOT_TOKEN"] = token_backup
            if chat_backup is not None:
                os.environ["TELEGRAM_CHAT_ID"] = chat_backup


if __name__ == "__main__":
    unittest.main()
