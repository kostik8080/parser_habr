"""Сводки: берёт события за период, сопоставляет их с подписками
и складывает готовый текст в таблицу summaries.

Запуск:
    python summarizer.py        # период по умолчанию 24 часа
    python summarizer.py 48     # период 48 часов

Ключи и адрес базы читаются из файла .env (см. .env.example).
Сводка пишется всегда, даже если статей по подпискам не нашлось, —
чтобы «ничего не пропущено» было гарантией, а не случайностью.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import collector

# ------------------------------------------------------------
# Подписки: тип и алиас по адресу
# ------------------------------------------------------------

def kind_from_url(url: str) -> str:
    """Тип подписки по адресу страницы: /users/ — автор, /hubs/ — хаб,
    /companies/ — компания. Отдельной колонки kind в базе нет сознательно."""
    path = urlparse(url or "").path.casefold()
    if "/users/" in path:
        return "author"
    if "/hubs/" in path:
        return "hub"
    if "/companies/" in path:
        return "company"
    return "unknown"


def alias_from_url(url: str) -> str:
    """Последний значимый сегмент адреса: алиас автора, слаг хаба или компании."""
    parts = [p for p in urlparse(url or "").path.split("/") if p]
    return parts[-1] if parts else ""


# ------------------------------------------------------------
# Сопоставление события с подписками
# ------------------------------------------------------------

BLOG_COMPANY_PREFIX = "блог компании "


def _norm(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).casefold()


def _loose(text: str) -> str:
    """Только буквы и цифры: «Node.JS» и «nodejs» дают один ключ сравнения."""
    return re.sub(r"[^0-9a-zа-яё]+", "", text.casefold())


def _keys(*texts: str | None) -> set[str]:
    """Ключи сравнения: точные (без регистра) и без пунктуации.

    Хабр в RSS-категориях пишет одно и то же по-разному: «Python» и «python»,
    «Node.JS» и «nodejs» — сравнение в двух видах ловит оба случая.
    """
    keys: set[str] = set()
    for text in texts:
        exact = _norm(text)
        if exact:
            keys.add(exact)
            loose = _loose(exact)
            if loose:
                keys.add(loose)
    return keys


def match_subscriptions(event: dict, subs: list[dict]) -> list[dict]:
    """Подписки, которым соответствует событие (список в порядке обхода subs).

    - автор: алиас из RSS (author_alias) совпадает с алиасом из адреса подписки;
    - хаб: название или слаг подписки совпадает с одним из хабов статьи
      (без учёта регистра и пунктуации);
    - компания: в RSS компания приходит без приставки (category «Beget»),
      а подписка может называться «Блог компании Beget» — сравниваются оба
      варианта и слаг из адреса.
    """
    hub_keys = _keys(*(event.get("hubs") or []))
    creator = _norm(event.get("author_alias"))
    matched: list[dict] = []
    for sub in subs:
        kind = kind_from_url(sub.get("url"))
        alias = alias_from_url(sub.get("url"))
        title = sub.get("title")
        if kind == "author":
            if creator and creator == _norm(alias):
                matched.append(sub)
        elif kind == "hub":
            if title and _keys(title, alias) & hub_keys:
                matched.append(sub)
        elif kind == "company":
            variants = [title, alias]
            exact_title = _norm(title)
            if exact_title.startswith(BLOG_COMPANY_PREFIX):
                variants.append(exact_title[len(BLOG_COMPANY_PREFIX):])
            if _keys(*variants) & hub_keys:
                matched.append(sub)
    return matched


# ------------------------------------------------------------
# Текст сводки
# ------------------------------------------------------------

_FMT = "%d.%m.%Y %H:%M UTC"


def build_summary_text(matches: list[tuple[dict, list[dict]]], since_dt: datetime, until_dt: datetime) -> str:
    """Готовит текст сводки. matches — пары (событие, список подписок)."""
    lines = [
        f"Сводка по подпискам: {since_dt.astimezone(timezone.utc).strftime(_FMT)} — "
        f"{until_dt.astimezone(timezone.utc).strftime(_FMT)}",
        f"Новых статей по подпискам: {len(matches)}",
        "",
    ]
    if not matches:
        lines.append("Новых статей по подпискам нет.")
        return "\n".join(lines)
    for event, subs in matches:
        lines.append(f"— {event.get('title') or event['material_url']}")
        lines.append(f"  {event['material_url']}")
        details = []
        if event.get("author_alias"):
            details.append("автор: @" + event["author_alias"])
        if event.get("hubs"):
            details.append("хабы: " + ", ".join(event["hubs"]))
        labels = [s.get("title") or s.get("url") or "" for s in subs]
        details.append("по подпискам: " + ", ".join(labels))
        lines.append("  " + " · ".join(details))
    return "\n".join(lines)


# ------------------------------------------------------------
# Основной сценарий
# ------------------------------------------------------------

def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Сводка по подпискам за период")
    parser.add_argument(
        "hours",
        nargs="?",
        type=float,
        default=24.0,
        help="период в часах (по умолчанию 24)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    until_dt = datetime.now(timezone.utc)
    since_dt = until_dt - timedelta(hours=args.hours)
    # формат без «+00:00» — безопасно встаёт в URL запроса к PostgREST
    since_iso = since_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        subs = collector.supabase_get("subscriptions", params="select=id,url,title&is_active=eq.true")
        events = collector.supabase_get(
            "events",
            params=(
                "select=material_url,title,published_at,author_alias,hubs"
                f"&collected_at=gte.{since_iso}&order=collected_at.asc"
            ),
        )
    except Exception as exc:
        print(f"ОШИБКА: не удалось прочитать данные из Supabase: {exc}")
        return 1

    matches = []
    for event in events:
        subs_hit = match_subscriptions(event, subs)
        if subs_hit:
            matches.append((event, subs_hit))

    text = build_summary_text(matches, since_dt, until_dt)

    try:
        collector.supabase_insert("summaries", [{"content": text}])
    except Exception as exc:
        print(f"ОШИБКА: сводка не записана в summaries: {exc}")
        return 1

    print(text)
    print()
    print(f"ИТОГО: событий за период {len(events)}, из них по подпискам {len(matches)}. Сводка записана в summaries.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
