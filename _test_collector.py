"""Юнит-тесты сборщика, сводки, доставки и меню бота: нормализация URL,
разбор HTML/RSS, даты, .env, деление текста на части (notifier),
кнопки и форматирование статьи (bot).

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
import bot  # noqa: E402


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


BOT_SUBS_SAMPLE = [
    {"id": 1, "url": "https://habr.com/ru/users/krox/", "title": "krox"},
    {"id": 2, "url": "https://habr.com/ru/hubs/python/", "title": "Python"},
    {"id": 3, "url": "https://habr.com/ru/companies/beget/", "title": "Блог компании Beget"},
]


class ChunkTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(bot.chunk([], 3), [])

    def test_even(self):
        self.assertEqual(bot.chunk([1, 2, 3, 4], 2), [[1, 2], [3, 4]])

    def test_tail(self):
        self.assertEqual(bot.chunk([1, 2, 3, 4, 5], 2), [[1, 2], [3, 4], [5]])


class CutTitleTests(unittest.TestCase):
    def test_short_kept(self):
        self.assertEqual(bot.cut_title("Статья"), "Статья")

    def test_long_cut_with_ellipsis(self):
        cut = bot.cut_title("а" * 40)
        self.assertEqual(len(cut), 24)
        self.assertTrue(cut.endswith("…"))

    def test_empty_and_none(self):
        self.assertEqual(bot.cut_title(""), "(без названия)")
        self.assertEqual(bot.cut_title(None), "(без названия)")


class ClampTextTests(unittest.TestCase):
    def test_short_kept(self):
        self.assertEqual(bot.clamp_text("abc", 10), "abc")

    def test_long_clamped(self):
        clamped = bot.clamp_text("а" * 100, 50)
        self.assertEqual(len(clamped), 50)
        self.assertTrue(clamped.endswith("…"))


class ParseCallbackTests(unittest.TestCase):
    def test_menu(self):
        self.assertEqual(bot.parse_callback("menu"), ("menu",))

    def test_cat(self):
        self.assertEqual(bot.parse_callback("cat:hub:2"), ("cat", "hub", 2))

    def test_sub(self):
        self.assertEqual(bot.parse_callback("sub:7:0"), ("sub", 7, 0))

    def test_art(self):
        self.assertEqual(bot.parse_callback("art:15"), ("art", 15))

    def test_garbage_returns_none(self):
        for bad in ("", None, "menu:2", "cat:wrong:0", "cat:hub:x", "sub:7", "art:", "art:x", "other:1"):
            self.assertIsNone(bot.parse_callback(bad), bad)


class MainMenuContentTests(unittest.TestCase):
    def test_counts_per_kind(self):
        text, keyboard = bot.main_menu_content(BOT_SUBS_SAMPLE)
        buttons = [b["text"] for row in keyboard["inline_keyboard"] for b in row]
        self.assertIn("Авторы (1)", buttons)
        self.assertIn("Хабы (1)", buttons)
        self.assertIn("Компании (1)", buttons)
        self.assertIn("Выберите категорию", text)


class CategoryContentTests(unittest.TestCase):
    def test_buttons_and_pagination(self):
        subs = [
            {"id": i, "url": f"https://habr.com/ru/hubs/h{i}/", "title": f"Хаб {i}"}
            for i in range(1, 11)  # 10 хабов → 2 страницы по 8
        ]
        text, keyboard = bot.category_content(subs, "hub", 0)
        flat = [b for row in keyboard["inline_keyboard"] for b in row]
        self.assertEqual(len(flat), 8 + 2)  # 8 подписок + «Вперёд ›» + «Меню»
        self.assertIn("Вперёд ›", [b["text"] for b in flat])
        self.assertIn("из 2", text)

        text2, keyboard2 = bot.category_content(subs, "hub", 1)
        flat2 = [b for row in keyboard2["inline_keyboard"] for b in row]
        self.assertEqual(len(flat2), 2 + 2)  # 2 подписки + «‹ Назад» + «Меню»
        self.assertIn("‹ Назад", [b["text"] for b in flat2])

    def test_empty_kind_shows_menu_button(self):
        # в наборе нет авторов — категория пуста, остаётся только «Меню»
        hub_only = [s for s in BOT_SUBS_SAMPLE if summarizer.kind_from_url(s["url"]) == "hub"]
        text, keyboard = bot.category_content(hub_only, "author", 0)
        flat = [b for row in keyboard["inline_keyboard"] for b in row]
        self.assertEqual([b["text"] for b in flat], ["Меню"])
        self.assertIn("подписок нет", text)

    def test_page_over_bounds_clamped(self):
        subs = [
            {"id": i, "url": f"https://habr.com/ru/hubs/h{i}/", "title": f"Хаб {i}"}
            for i in range(1, 3)
        ]
        _, keyboard = bot.category_content(subs, "hub", 99)
        flat = [b for row in keyboard["inline_keyboard"] for b in row]
        self.assertEqual(len(flat), 2 + 1)  # обе подписки + «Меню», без «Вперёд»
        self.assertNotIn("Вперёд ›", [b["text"] for b in flat])


class CategoryCountsTests(unittest.TestCase):
    """Счётчики статей на кнопках подписок внутри категории."""

    EVENTS = [
        {"id": 1, "title": "Статья 1", "hubs": ["Python"]},
        {"id": 2, "title": "Статья 2", "hubs": ["Python"]},
        {"id": 3, "title": "Статья 3", "hubs": ["CSS"]},
        {"id": 4, "title": "Статья 4", "author_alias": "krox"},
    ]

    def test_matched_count(self):
        hub = BOT_SUBS_SAMPLE[1]  # Python
        self.assertEqual(bot.matched_count(hub, self.EVENTS), 2)
        self.assertEqual(bot.matched_count(hub, []), 0)
        author = BOT_SUBS_SAMPLE[0]  # krox
        self.assertEqual(bot.matched_count(author, self.EVENTS), 1)

    def test_button_shows_count(self):
        text, keyboard = bot.category_content(BOT_SUBS_SAMPLE, "hub", 0, self.EVENTS)
        flat = [b["text"] for row in keyboard["inline_keyboard"] for b in row]
        self.assertIn("Python (2)", flat)
        self.assertIn("В скобках на кнопках", text)

    def test_zero_count_is_visible(self):
        # по хабу Python статей нет — кнопка честно показывает (0)
        events = [{"id": 9, "title": "s", "hubs": ["CSS"]}]
        text, keyboard = bot.category_content(BOT_SUBS_SAMPLE, "hub", 0, events)
        flat = [b["text"] for row in keyboard["inline_keyboard"] for b in row]
        self.assertIn("Python (0)", flat)

    def test_count_fits_button_limit(self):
        events = [{"id": i, "title": "t", "hubs": ["Python"]} for i in range(1, 123)]
        _, keyboard = bot.category_content(BOT_SUBS_SAMPLE, "hub", 0, events)
        for row in keyboard["inline_keyboard"]:
            for b in row:
                self.assertLessEqual(len(b["text"]), 64)  # лимит подписи кнопки Telegram

    def test_without_events_counts_are_hidden(self):
        # прежнее поведение (события не переданы) — кнопки без счётчиков
        text, keyboard = bot.category_content(BOT_SUBS_SAMPLE, "hub", 0)
        flat = [b["text"] for row in keyboard["inline_keyboard"] for b in row]
        self.assertIn("Python", flat)
        self.assertNotIn("Python (", " ".join(flat))
        self.assertNotIn("В скобках", text)


class ArticlesContentTests(unittest.TestCase):
    HUB_SUB = {"id": 2, "url": "https://habr.com/ru/hubs/python/", "title": "Python"}

    def test_buttons_and_pages(self):
        events = [
            {"id": i, "title": f"Статья {i}"} for i in range(1, 8)  # 7 → 2 страницы по 6
        ]
        text, keyboard = bot.articles_content(self.HUB_SUB, events, 0)
        flat = [b for row in keyboard["inline_keyboard"] for b in row]
        self.assertEqual([b["text"] for b in flat[:6]], [f"Статья {i}" for i in range(1, 7)])
        self.assertIn("›", [b["text"] for b in flat])
        self.assertIn("Статей найдено: 7", text)

        _, keyboard2 = bot.articles_content(self.HUB_SUB, events, 1)
        flat2 = [b for row in keyboard2["inline_keyboard"] for b in row]
        self.assertEqual(flat2[0]["text"], "Статья 7")

    def test_no_events(self):
        text, keyboard = bot.articles_content(self.HUB_SUB, [], 0)
        flat = [b for row in keyboard["inline_keyboard"] for b in row]
        self.assertEqual([b["text"] for b in flat], ["Категория", "Меню"])
        self.assertIn("статей в базе пока нет", text)


class ArticleMessagesTests(unittest.TestCase):
    EVENT = {
        "id": 1,
        "title": "Статья про Python",
        "material_url": "https://habr.com/ru/articles/111",
        "description": "Короткое описание",
        "image_url": "https://habr.com/pic/1.jpg",
        "author_alias": "krox",
        "hubs": ["Python"],
    }

    def test_with_photo_two_messages_in_order(self):
        parts = bot.article_messages(self.EVENT)
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[0]["photo"], "https://habr.com/pic/1.jpg")
        self.assertIn('<a href="https://habr.com/ru/articles/111">Статья про Python</a>', parts[0]["caption"])
        # после фото — описание и ссылка
        self.assertIn("Короткое описание", parts[1]["text"])
        self.assertIn("автор: @krox", parts[1]["text"])
        self.assertIn("хабы: Python", parts[1]["text"])
        self.assertIn("Читать: https://habr.com/ru/articles/111", parts[1]["text"])

    def test_without_photo_single_message(self):
        event = {k: v for k, v in self.EVENT.items() if k != "image_url"}
        parts = bot.article_messages(event)
        self.assertEqual(len(parts), 1)
        self.assertIn("Статья про Python", parts[0]["text"])
        self.assertIn("Короткое описание", parts[0]["text"])
        self.assertIn("Читать: https://habr.com/ru/articles/111", parts[0]["text"])

    def test_html_is_escaped(self):
        event = {
            **{k: v for k, v in self.EVENT.items() if k != "image_url"},
            "title": "<b>Титул & кавычки</b>",
        }
        text = bot.article_messages(event)[0]["text"]
        self.assertIn("&lt;b&gt;Титул &amp; кавычки&lt;/b&gt;", text)
        self.assertNotIn("<b>Титул", text)  # чужой HTML не исполняется

    def test_long_description_clamped(self):
        event = {
            **{k: v for k, v in self.EVENT.items() if k != "image_url"},
            "description": "а" * 1000,
        }
        text = bot.article_messages(event)[0]["text"]
        self.assertLessEqual(len(text), 1000 + 200)  # описание ужато, добаки не ломают
        self.assertIn("…", text)

    def test_empty_fields_do_not_crash(self):
        parts = bot.article_messages({"id": 9})
        self.assertEqual(len(parts), 1)
        self.assertIn("(без названия)", parts[0]["text"])


class BotCommandsTests(unittest.TestCase):
    """Команды бота: список для меню Telegram и маршрутизация сообщений."""

    def test_bot_commands_shape(self):
        # только рабочие команды, с русскими подписями
        self.assertEqual([c["command"] for c in bot.BOT_COMMANDS], ["start", "menu", "help"])
        for item in bot.BOT_COMMANDS:
            self.assertRegex(item["command"], r"^[a-z_]{1,32}$")
            self.assertTrue(item["description"].strip())

    def test_command_of_extracts_name(self):
        self.assertEqual(bot.command_of("/menu"), "/menu")
        self.assertEqual(bot.command_of("/MENU"), "/menu")
        self.assertEqual(bot.command_of("/menu@habr_digest_bot"), "/menu")
        self.assertEqual(bot.command_of("/start go"), "/start")
        self.assertEqual(bot.command_of("привет"), "")
        self.assertEqual(bot.command_of(""), "")

    def _patch_send_message(self, sent: list):
        original = bot.send_message
        bot.send_message = lambda token, chat_id, text, keyboard=None: sent.append((chat_id, text))
        return original

    def test_handle_message_routes_old_commands(self):
        # старые команды не молчат: каждая отвечает по смыслу
        sent = []
        original = self._patch_send_message(sent)
        try:
            for command in ("/help", "/digest", "/subscribe", "/unsubscribe", "/my_subs"):
                bot.handle_message("T", {"chat": {"id": 42}, "text": command})
        finally:
            bot.send_message = original
        self.assertEqual(len(sent), 5)
        self.assertTrue(all(chat_id == 42 for chat_id, _ in sent))
        self.assertIn("Что умеет", sent[0][1])  # /help
        self.assertIn("Дайджест", sent[1][1])  # /digest
        for _, text in sent[2:]:  # подписочные команды — про управление подписками
            self.assertIn("Подписками", text)

    def test_handle_message_unknown_command_hints_menu(self):
        sent = []
        original = self._patch_send_message(sent)
        try:
            bot.handle_message("T", {"chat": {"id": 42}, "text": "abc"})
        finally:
            bot.send_message = original
        self.assertEqual(sent, [(42, bot.UNKNOWN_COMMAND_TEXT)])

    def test_set_my_commands_sends_payload(self):
        calls = []
        original = bot.tg
        bot.tg = lambda token, method, payload, timeout=None: (calls.append((method, payload)), {})[1]
        try:
            bot.set_my_commands("T")
        finally:
            bot.tg = original
        # список команд уходит во все области и языки одинаковым содержимым
        self.assertEqual(len(calls), len(bot.COMMAND_SCOPES))
        for method, payload in calls:
            self.assertEqual(method, "setMyCommands")
            self.assertEqual(payload["commands"], bot.BOT_COMMANDS)
        keys = {tuple(sorted(p)) for _, p in calls}
        self.assertIn(("commands",), keys)  # область по умолчанию, без языка
        self.assertIn(("commands", "language_code"), keys)  # русский вариант
        scopes = [p["scope"]["type"] for _, p in calls if "scope" in p]
        self.assertIn("all_private_chats", scopes)
        self.assertIn("all_group_chats", scopes)

    def test_set_my_commands_partial_failure(self):
        # часть областей не записалась — остальные всё равно записываются
        calls = []
        original = bot.tg
        attempts = {"n": 0}

        def flaky(token, method, payload, timeout=None):
            attempts["n"] += 1
            if attempts["n"] % 2:  # каждый нечётный вызов падает
                raise RuntimeError("offline")
            calls.append((method, payload))
            return {}

        bot.tg = flaky
        try:
            bot.set_my_commands("T")  # не поднимает исключение
        finally:
            bot.tg = original
        self.assertEqual(len(calls), len(bot.COMMAND_SCOPES) // 2)

    def test_set_my_commands_failure_is_not_fatal(self):
        # сбой сети при обновлении списка не должен ронять бота
        original = bot.tg

        def boom(*args, **kwargs):
            raise RuntimeError("offline")

        bot.tg = boom
        try:
            bot.set_my_commands("T")  # не поднимает исключение
        finally:
            bot.tg = original


class BotParseArgsTests(unittest.TestCase):
    def test_default_is_one_shot(self):
        self.assertFalse(bot.parse_args([]).loop)

    def test_loop_flag(self):
        self.assertTrue(bot.parse_args(["--loop"]).loop)

    def test_main_fails_without_token(self):
        token_backup = os.environ.pop("TELEGRAM_BOT_TOKEN", None)
        try:
            self.assertEqual(bot.main([]), 1)
        finally:
            if token_backup is not None:
                os.environ["TELEGRAM_BOT_TOKEN"] = token_backup


if __name__ == "__main__":
    unittest.main()
