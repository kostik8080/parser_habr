"""Доставка сводок в Telegram: берёт из Supabase неотправленные сводки,
отправляет их ботом и отмечает доставленные (delivered_to_telegram).

Запуск:
    python notifier.py

Ключи и адрес базы читаются из файла .env / окружения (см. .env.example):
    SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY — база (те же, что у сборщика);
    TELEGRAM_BOT_TOKEN — токен бота, зарегистрированного в @BotFather;
    TELEGRAM_CHAT_ID — чат, куда слать сводки.

Сводка уходит одним или несколькими сообщениями (жёсткий лимит Telegram —
4096 символов, для запаса режем по 4000, по границам строк). Неотправленная
сводка остаётся в базе и повторяется при следующем запуске.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

import collector

# ------------------------------------------------------------
# Telegram Bot API
# ------------------------------------------------------------

TELEGRAM_API_BASE = "https://api.telegram.org"
# Жёсткий лимит Telegram — 4096 кодовых единиц UTF-16 на сообщение.
# 4000 оставляет запас на пометку «(1/2)» и составные символы.
TELEGRAM_TEXT_LIMIT = 4000
PAUSE_BETWEEN_PARTS_SEC = 1.0


def split_text(text: str, limit: int = TELEGRAM_TEXT_LIMIT) -> list[str]:
    """Делит текст на части не длиннее limit.

    Режет по границам строк, чтобы сводка читалась построчно; строку,
    которая сама длиннее лимита (например, длинная ссылка), делит
    по символам. Пустой текст частей не порождает — отправлять нечего.
    """
    if not text:
        return []
    if len(text) <= limit:
        return [text]

    parts: list[str] = []
    chunk = ""
    for line in text.split("\n"):
        candidate = f"{chunk}\n{line}" if chunk else line
        if len(candidate) <= limit:
            chunk = candidate
            continue
        if chunk:
            parts.append(chunk)
            chunk = ""
        while len(line) > limit:  # строка без переносов длиннее лимита
            parts.append(line[:limit])
            line = line[limit:]
        chunk = line
    if chunk:
        parts.append(chunk)
    return parts


def send_message(token: str, chat_id: str, text: str) -> dict:
    """Одно сообщение через sendMessage. Возвращает ответ API (JSON)."""
    url = f"{TELEGRAM_API_BASE}/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True,  # в сводке много ссылок
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=collector.HTTP_TIMEOUT) as resp:
        body = resp.read()
    answer = json.loads(body.decode("utf-8")) if body else {}
    if not answer.get("ok", True):
        raise RuntimeError(f"Telegram отклонил сообщение: {answer.get('description', 'без описания')}")
    return answer


def deliver_summary(content: str, token: str, chat_id: str) -> int:
    """Отправляет сводку в чат — при необходимости несколькими сообщениями.

    Каждой части длинной сводки добавляется пометка «(2/3)». Возвращает
    количество отправленных сообщений.
    """
    parts = split_text(content)
    total = len(parts)
    for number, part in enumerate(parts, start=1):
        text = part if total == 1 else f"{part} ({number}/{total})"
        send_message(token, chat_id, text)
        if number < total:
            time.sleep(PAUSE_BETWEEN_PARTS_SEC)
    return total


# ------------------------------------------------------------
# Основной сценарий
# ------------------------------------------------------------

def main() -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("ОШИБКА: не заданы TELEGRAM_BOT_TOKEN и/или TELEGRAM_CHAT_ID.")
        print("Зарегистрируйте бота в @BotFather, узнайте chat_id (README, раздел «Настройка»)")
        print("и заполните .env или переменные окружения.")
        return 1

    try:
        pending = collector.supabase_get(
            "summaries",
            params="select=id,content&delivered_to_telegram=eq.false&order=id.asc",
        )
    except Exception as exc:
        print(f"ОШИБКА: не удалось прочитать сводки из Supabase: {exc}")
        return 1

    if not pending:
        print("Нет сводок, ждущих доставки в Telegram.")
        return 0

    delivered = 0
    failed = 0
    for summary in pending:
        sid = summary["id"]
        try:
            messages = deliver_summary(summary.get("content") or "", token, chat_id)
        except urllib.error.HTTPError as exc:
            try:  # Telegram кладёт описание ошибки в тело ответа
                description = json.loads(exc.read().decode("utf-8")).get("description", "")
            except Exception:
                description = ""
            hint = f" {description}" if description else ""
            print(f"сводка #{sid} | ошибка Telegram: {exc.code}{hint}")
            failed += 1
            continue
        except (urllib.error.URLError, OSError, ValueError, RuntimeError) as exc:
            print(f"сводка #{sid} | ошибка доставки: {exc}")
            failed += 1
            continue

        # Отправлено — отмечаем в базе. Если и это упадёт, сводка уйдёт
        # повторно при следующем запуске: лучше дубль, чем потеря.
        try:
            collector.supabase_patch("summaries", sid, {"delivered_to_telegram": True})
        except Exception as exc:
            print(f"сводка #{sid} | отправлена, но не отмечена в базе: {exc}")
            failed += 1
            continue

        delivered += 1
        print(f"сводка #{sid} | доставлена ({messages} сообщ.)")

    print(
        f"ИТОГО: сводок ждало {len(pending)}, доставлено {delivered}, с ошибкой {failed}"
    )
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
