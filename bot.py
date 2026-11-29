"""Интерактивное меню Telegram-бота: категории подписок, выбор статьи.

Запуск:
    python bot.py          # разовый прогон: разобрать накопленные апдейты и выйти
                          # (так бот работает в GitHub Actions — bot.yml, каждые 5 минут)
    python bot.py --loop   # непрерывный режим: бот живёт и откликается мгновенно,
                          # останавливается Ctrl+C (для локального запуска)

Опрашивает getUpdates (смещение хранится в таблице bot_state) и обрабатывает
команды /start, /menu, /help (старые команды — /categories, /digest и др. —
тоже отвечают по смыслу) и нажатия инлайн-кнопок:

    Меню → категория (авторы / хабы / компании) → подписка → статья.

Статья приходит в том виде, в каком её удобно читать в Telegram:
заголовок (ссылкой) → фотография → описание и ссылка «Читать».
Если в ленте у статьи не было картинки, она уходит одним текстовым
сообщением. Статьи берутся из последних 200 событий в таблице events
(их туда складывает часовой сборщик).

Секреты те же, что у остального проекта: SUPABASE_URL,
SUPABASE_SERVICE_ROLE_KEY, TELEGRAM_BOT_TOKEN (см. .env.example).
TELEGRAM_CHAT_ID боту не нужен — он отвечает в тот чат, откуда пришло
сообщение.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
import time
import urllib.error
import urllib.request

import collector
import summarizer

# ------------------------------------------------------------
# Telegram Bot API
# ------------------------------------------------------------

TELEGRAM_API_BASE = "https://api.telegram.org"
PAGE_SIZE = 8  # подписок на страницу меню
ARTICLES_PAGE = 6  # статей на страницу списка
BUTTON_TITLE_LIMIT = 24  # длина подписи кнопки статьи
DESCRIPTION_LIMIT = 700  # длина описания статьи в сообщении
PAUSE_SEC = 1.0  # пауза между сообщениями, чтобы не упереться в лимит

# Непрерывный режим (--loop): длинный опрос Telegram держит соединение
# LONG_POLL_SEC секунд. HTTP-таймаут должен быть длиннее — иначе urllib
# разорвёт соединение раньше, чем Telegram ответит.
LONG_POLL_SEC = 25
LONG_POLL_HTTP_TIMEOUT = LONG_POLL_SEC + 10


def tg(token: str, method: str, payload: dict, timeout: float | None = None) -> dict | list:
    """Вызов метода Bot API. Возвращает result из ответа."""
    url = f"{TELEGRAM_API_BASE}/bot{token}/{method}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout or collector.HTTP_TIMEOUT) as resp:
        body = resp.read()
    answer = json.loads(body.decode("utf-8")) if body else {}
    if not answer.get("ok", False):
        raise RuntimeError(f"Telegram {method}: {answer.get('description', 'без описания')}")
    return answer.get("result", {})


def send_message(token: str, chat_id: int, text: str, keyboard: dict | None = None) -> None:
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if keyboard:
        payload["reply_markup"] = keyboard
    tg(token, "sendMessage", payload)


def send_photo(token: str, chat_id: int, photo_url: str, caption: str) -> None:
    tg(
        token,
        "sendPhoto",
        {"chat_id": chat_id, "photo": photo_url, "caption": caption, "parse_mode": "HTML"},
    )


def edit_message(token: str, chat_id: int, message_id: int, text: str, keyboard: dict) -> None:
    """Меняет текст и кнопки сообщения меню (вместо потока новых сообщений)."""
    payload = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "reply_markup": keyboard,
    }
    try:
        tg(token, "editMessageText", payload)
    except (urllib.error.HTTPError, RuntimeError, OSError):
        # старое сообщение нельзя править (протухло) — присылаем новое
        send_message(token, chat_id, text, keyboard)


def answer_callback(token: str, callback_id: str) -> None:
    """Обязательно подтверждаем нажатие, иначе у кнопки вечно висит «часики»."""
    try:
        tg(token, "answerCallbackQuery", {"callback_query_id": callback_id})
    except (urllib.error.HTTPError, RuntimeError, OSError):
        pass


# ------------------------------------------------------------
# Кнопки и данные колбэков
# ------------------------------------------------------------

KINDS = ("author", "hub", "company")
KIND_TITLES = {"author": "Авторы", "hub": "Хабы", "company": "Компании"}

# Список команд бота — то, что видно в мобильном Telegram по кнопке «/».
# Задаётся при старте через setMyCommands и переписывает устаревший список
# (например, заданный ранее через BotFather): остаются только рабочие
# команды с русскими подписями.
BOT_COMMANDS = [
    {"command": "start", "description": "Открыть меню подписок"},
    {"command": "menu", "description": "Открыть меню подписок"},
    {"command": "help", "description": "Что умеет бот"},
]

MENU_COMMANDS = ("/start", "/menu", "/categories")  # /categories — прежняя команда, теперь просто меню

HELP_TEXT = (
    "Бот-сводка Хабра. Что умеет:\n"
    "• /menu — категории подписок: авторы, хабы, компании;\n"
    "• внутри — подписки и последние статьи: заголовок → фото → описание;\n"
    "• дайджест по подпискам приходит в чат утром автоматически."
)

DIGEST_TEXT = (
    "Дайджест по всем подпискам приходит в чат автоматически каждое утро "
    "(05:10 UTC — workflow daily-digest). Открыть меню: /menu"
)

SUBS_TEXT = (
    "Подписками пока управляют в базе Supabase (таблица subscriptions, README, "
    "раздел «Подписки»). Кнопки управления в боте — в планах. "
    "Читать статьи по текущим подпискам: /menu"
)

UNKNOWN_COMMAND_TEXT = (
    "Не знаю такой команды. Доступны: /menu — меню подписок, /help — справка."
)


# Области и языки, в которых Telegram хранит список команд бота:
# отдельно область по умолчанию, все личные чаты, все группы — и каждый
# из них ещё и с языковым вариантом (BotFather предлагает завести список
# отдельно на русском). Если перезаписать только область по умолчанию,
# старые команды могут остаться в русском варианте — и кнопка меню
# покажет именно их. Поэтому список команд прописывается везде.
COMMAND_SCOPES = (
    {},  # область по умолчанию, без языка
    {"language_code": "ru"},
    {"scope": {"type": "all_private_chats"}},
    {"scope": {"type": "all_private_chats"}, "language_code": "ru"},
    {"scope": {"type": "all_group_chats"}},
    {"scope": {"type": "all_group_chats"}, "language_code": "ru"},
)


def set_my_commands(token: str) -> None:
    """Прописывает список команд бота во всех областях и языках.

    Переписывает устаревший список — старые команды (/categories, /digest,
    /subscribe…) исчезают из меню, где бы они ни были заданы: в области
    по умолчанию, в личных чатах, в группах или в русском языковом
    варианте. Вызывается при каждом старте бота; сбой отдельной области
    не критичен — бот работает и со старым списком.
    """
    done = 0
    for extra in COMMAND_SCOPES:
        payload = {"commands": BOT_COMMANDS, **extra}
        try:
            tg(token, "setMyCommands", payload)
            done += 1
        except Exception as exc:
            where = extra or "области по умолчанию"
            print(f"ВНИМАНИЕ: список команд не обновлён в {where} ({exc})")
    if done:
        print(f"Список команд обновлён в {done} из {len(COMMAND_SCOPES)} областей.")


def btn(text: str, data: str) -> dict:
    return {"text": text, "callback_data": data}


def kb(rows: list[list[dict]]) -> dict:
    return {"inline_keyboard": rows}


def cb_cat(kind: str, page: int) -> str:
    return f"cat:{kind}:{max(page, 0)}"


def cb_sub(sub_id: int, page: int) -> str:
    return f"sub:{sub_id}:{max(page, 0)}"


def cb_art(event_id: int) -> str:
    return f"art:{event_id}"


def parse_callback(data: str | None):
    """Раскладывает данные колбэка. Форматы:

    menu | cat:<kind>:<страница> | sub:<id>:<страница> | art:<id>
    Возвращает кортеж или None, если данные не опознаны.
    """
    if not data:
        return None
    parts = data.split(":")
    if parts[0] == "menu" and len(parts) == 1:
        return ("menu",)
    if parts[0] == "cat" and len(parts) == 3 and parts[1] in KINDS:
        try:
            return ("cat", parts[1], int(parts[2]))
        except ValueError:
            return None
    if parts[0] == "sub" and len(parts) == 3:
        try:
            return ("sub", int(parts[1]), int(parts[2]))
        except ValueError:
            return None
    if parts[0] == "art" and len(parts) == 2:
        try:
            return ("art", int(parts[1]))
        except ValueError:
            return None
    return None


# ------------------------------------------------------------
# Чистые построители текста и клавиатур
# ------------------------------------------------------------

def chunk(items: list, size: int) -> list[list]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def cut_title(text: str | None, limit: int = BUTTON_TITLE_LIMIT) -> str:
    """Подпись кнопки статьи: короткая и не пустая."""
    text = (text or "").strip()
    if not text:
        return "(без названия)"
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def clamp_text(text: str, limit: int = DESCRIPTION_LIMIT) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def main_menu_content(subs: list[dict]) -> tuple[str, dict]:
    """Главное меню: три категории с количеством подписок."""
    counts = {kind: 0 for kind in KINDS}
    for sub in subs:
        kind = summarizer.kind_from_url(sub.get("url"))
        if kind in counts:
            counts[kind] += 1
    text = "Меню подписок\nВыберите категорию — внутри подписки, по каждой — последние статьи."
    rows = [[btn(f"{KIND_TITLES[kind]} ({counts[kind]})", cb_cat(kind, 0))] for kind in KINDS]
    return text, kb(rows)


def matched_count(sub: dict, events: list[dict]) -> int:
    """Сколько событий в базе соответствует подписке (для счётчика на кнопке)."""
    return sum(1 for e in events if summarizer.match_subscriptions(e, [sub]))


def sub_button_title(sub: dict, events: list[dict] | None) -> str:
    """Подпись кнопки подписки; со событиями — счётчик статей: «Python (12)».

    Счётчик влезает в кнопку: имя урезается сильнее обычного.
    """
    limit = 30 if events is None else 26
    title = cut_title(sub.get("title") or alias_fallback(sub), limit)
    if events is None:
        return title
    return f"{title} ({matched_count(sub, events)})"


def category_content(
    subs: list[dict], kind: str, page: int, events: list[dict] | None = None
) -> tuple[str, dict]:
    """Страница категории: подписки по 2 кнопки в ряд + навигация.

    Если переданы события (events), на кнопках подписок показывается
    число статей в базе — сразу видно, где уже есть что почитать,
    а где сборщик ещё ничего не принёс.
    """
    items = [s for s in subs if summarizer.kind_from_url(s.get("url")) == kind]
    pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE) if items else 0
    if not items:
        return f"В категории «{KIND_TITLES.get(kind, kind)}» подписок нет.", kb([[btn("Меню", "menu")]])
    page = min(max(page, 0), pages - 1)
    rows = []
    for pair in chunk(items[page * PAGE_SIZE : (page + 1) * PAGE_SIZE], 2):
        rows.append([btn(sub_button_title(s, events), cb_sub(s["id"], 0)) for s in pair])
    nav = [btn("Меню", "menu")]
    if page > 0:
        nav.insert(0, btn("‹ Назад", cb_cat(kind, page - 1)))
    if page < pages - 1:
        nav.append(btn("Вперёд ›", cb_cat(kind, page + 1)))
    rows.append(nav)
    text = f"{KIND_TITLES.get(kind, kind)} — подписок {len(items)}\nСтраница {page + 1} из {pages}."
    if events is not None:
        text += "\nВ скобках на кнопках — сколько статей уже в базе."
    text += "\nНажмите подписку, чтобы увидеть её статьи."
    return text, kb(rows)


def alias_fallback(sub: dict) -> str:
    return summarizer.alias_from_url(sub.get("url")) or "(без имени)"


def articles_content(sub: dict, matched: list[dict], page: int) -> tuple[str, dict]:
    """Список статей по подписке: кнопки-заголовки + навигация."""
    kind = summarizer.kind_from_url(sub.get("url"))
    title = sub.get("title") or alias_fallback(sub)
    if not matched:
        text = f"По подписке «{cut_title(title, 40)}» статей в базе пока нет.\nСборщик ходит за ними каждый час — загляните позже."
        return text, kb([[btn("Категория", cb_cat(kind, 0))], [btn("Меню", "menu")]])
    pages = (len(matched) + ARTICLES_PAGE - 1) // ARTICLES_PAGE
    page = min(max(page, 0), pages - 1)
    rows = [[btn(cut_title(e.get("title")), cb_art(e["id"]))] for e in matched[page * ARTICLES_PAGE : (page + 1) * ARTICLES_PAGE]]
    nav = []
    if page > 0:
        nav.append(btn("‹", cb_sub(sub["id"], page - 1)))
    if page < pages - 1:
        nav.append(btn("›", cb_sub(sub["id"], page + 1)))
    if nav:
        rows.append(nav)
    rows.append([btn("Категория", cb_cat(kind, 0)), btn("Меню", "menu")])
    text = (
        f"Подписка: {cut_title(title, 40)}\n"
        f"Статей найдено: {len(matched)}. Страница {page + 1} из {pages}.\n"
        "Нажмите на статью — пришлю заголовок, фотографию и описание."
    )
    return text, kb(rows)


def article_messages(event: dict) -> list[dict]:
    """Статья к прочтению: заголовок → фотография → описание.

    С фото — два сообщения (фото с заголовком-подписью, затем описание
    и ссылка). Без фото — одно текстовое. Возвращает список сообщений;
    каждое — либо {"photo": ..., "caption": ...}, либо {"text": ...}.
    """
    title = (event.get("title") or "").strip() or "(без названия)"
    url = event.get("material_url") or ""
    title_inner = html.escape(title)
    if url:
        title_html = f'<b><a href="{html.escape(url, quote=True)}">{title_inner}</a></b>'
    else:
        title_html = f"<b>{title_inner}</b>"

    meta = []
    if event.get("author_alias"):
        meta.append("автор: @" + event["author_alias"])
    if event.get("hubs"):
        meta.append("хабы: " + ", ".join(event["hubs"]))
    body_lines = []
    description = clamp_text((event.get("description") or "").strip())
    if description:
        body_lines.append(html.escape(description))
    if meta:
        body_lines.append(html.escape(" · ".join(meta)))
    if url:
        body_lines.append("Читать: " + url)
    body = "\n\n".join(body_lines) or "—"

    if event.get("image_url"):
        return [{"photo": event["image_url"], "caption": title_html}, {"text": body}]
    return [{"text": title_html + "\n\n" + body}]


# ------------------------------------------------------------
# Данные из Supabase
# ------------------------------------------------------------

def fetch_subs() -> list[dict]:
    return collector.supabase_get(
        "subscriptions", params="select=id,url,title&is_active=eq.true&order=id.asc"
    )


def fetch_events() -> list[dict]:
    """Последние события — по ним строятся списки статей по подпискам."""
    return collector.supabase_get(
        "events",
        params=(
            "select=id,material_url,title,description,image_url,published_at,author_alias,hubs"
            "&order=collected_at.desc&limit=200"
        ),
    )


def matched_events(sub: dict, events: list[dict]) -> list[dict]:
    """События, соответствующие одной подписке (та же логика, что в сводке)."""
    return [e for e in events if summarizer.match_subscriptions(e, [sub])]


def get_offset() -> int:
    rows = collector.supabase_get("bot_state", params="select=update_offset&id=eq.1")
    return int(rows[0]["update_offset"]) if rows else 0


def set_offset(value: int) -> None:
    collector.supabase_patch("bot_state", 1, {"update_offset": value})


# ------------------------------------------------------------
# Обработка апдейтов
# ------------------------------------------------------------

def command_of(text: str) -> str:
    """Имя команды из текста сообщения: «/menu@bot арг» → «/menu».

    Пустая строка — сообщение не команда (обычный текст или пустое).
    """
    if not text.startswith("/"):
        return ""
    first = text.split()[0] if text.split() else ""
    return first.split("@")[0].lower()


def handle_message(token: str, message: dict) -> None:
    chat_id = message["chat"]["id"]
    text = (message.get("text") or "").strip()
    command = command_of(text)
    if command in MENU_COMMANDS or not text:
        menu_text, keyboard = main_menu_content(fetch_subs())
        send_message(token, chat_id, menu_text, keyboard)
    elif command == "/help":
        send_message(token, chat_id, HELP_TEXT)
    elif command == "/digest":
        send_message(token, chat_id, DIGEST_TEXT)
    elif command in ("/subscribe", "/unsubscribe", "/my_subs"):
        send_message(token, chat_id, SUBS_TEXT)
    else:
        send_message(token, chat_id, UNKNOWN_COMMAND_TEXT)


def handle_callback(token: str, callback: dict) -> None:
    answer_callback(token, callback["id"])
    message = callback.get("message") or {}
    chat_id = message.get("chat", {}).get("id") or callback.get("from", {}).get("id")
    message_id = message.get("message_id")

    def show(text: str, keyboard: dict) -> None:
        if message_id:
            edit_message(token, chat_id, message_id, text, keyboard)
        else:
            send_message(token, chat_id, text, keyboard)

    parsed = parse_callback(callback.get("data"))
    if parsed is None or parsed[0] == "menu":
        menu_text, keyboard = main_menu_content(fetch_subs())
        show(menu_text, keyboard)
        return

    if parsed[0] == "cat":
        _, kind, page = parsed
        text, keyboard = category_content(fetch_subs(), kind, page, fetch_events())
        show(text, keyboard)
        return

    if parsed[0] == "sub":
        _, sub_id, page = parsed
        sub = next((s for s in fetch_subs() if s["id"] == sub_id), None)
        if sub is None:
            menu_text, keyboard = main_menu_content(fetch_subs())
            show(menu_text, keyboard)
            return
        matched = matched_events(sub, fetch_events())
        text, keyboard = articles_content(sub, matched, page)
        show(text, keyboard)
        return

    if parsed[0] == "art":
        _, event_id = parsed
        event = next((e for e in fetch_events() if e["id"] == event_id), None)
        if event is None:
            send_message(
                token,
                chat_id,
                "Статья не нашлась среди последних 200 событий. Откройте меню заново: /menu",
            )
            return
        for part in article_messages(event):
            if "photo" in part:
                try:
                    send_photo(token, chat_id, part["photo"], part["caption"])
                except (urllib.error.HTTPError, RuntimeError, OSError):
                    # фотография не отдалась (истёк URL, защита CDN) — заголовок текстом
                    send_message(token, chat_id, part["caption"])
            else:
                send_message(token, chat_id, part["text"])
            time.sleep(PAUSE_SEC)


def process_update(token: str, update: dict) -> None:
    if "message" in update:
        handle_message(token, update["message"])
    elif "callback_query" in update:
        handle_callback(token, update["callback_query"])


# ------------------------------------------------------------
# Основной сценарий
# ------------------------------------------------------------

def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Меню Telegram-бота Хабра")
    parser.add_argument(
        "--loop",
        action="store_true",
        help="непрерывный опрос: отклик мгновенный, останов Ctrl+C (для локального запуска)",
    )
    return parser.parse_args(argv)


def run_loop(token: str) -> int:
    """Непрерывный режим: длинный опрос getUpdates, пока не остановят.

    Каждое нажатие кнопки и команда обрабатываются сразу; смещение
    пишется в bot_state после каждой порции — при перезапуске ничего
    не повторится. Сетевые сбои не останавливают бота — пауза и повтор.
    """
    print("Бот работает. Пишите /menu и нажимайте кнопки — отклик мгновенный.")
    print("Останов: Ctrl+C.")
    offset = get_offset()
    try:
        while True:
            payload = {
                "timeout": LONG_POLL_SEC,
                "allowed_updates": ["message", "callback_query"],
                "offset": offset,
            }
            try:
                updates = tg(token, "getUpdates", payload, timeout=LONG_POLL_HTTP_TIMEOUT)
            except Exception as exc:
                print(f"getUpdates: {exc} — повтор через 5 с")
                time.sleep(5)
                continue
            if not isinstance(updates, list):
                updates = []
            for update in updates:
                try:
                    process_update(token, update)
                    print(f"апдейт {update.get('update_id')} | обработан")
                except Exception as exc:
                    print(f"апдейт {update.get('update_id')} | ошибка: {exc}")
            if updates:
                offset = max(u["update_id"] for u in updates) + 1
                try:
                    set_offset(offset)
                except Exception as exc:
                    print(f"смещение не записано: {exc}")
    except KeyboardInterrupt:
        print("\nОстановлен.")
        return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("ОШИБКА: не задан TELEGRAM_BOT_TOKEN.")
        print("Токен выдаёт @BotFather (README, раздел «Настройка»).")
        return 1

    # список команд в меню Telegram — русские подписи, только рабочие команды
    set_my_commands(token)

    try:
        offset = get_offset()
    except Exception as exc:
        print(f"ОШИБКА: не удалось прочитать bot_state из Supabase: {exc}")
        print("Выполните миграцию db/008_bot_state.sql (README, раздел «Настройка»).")
        return 1

    if args.loop:
        return run_loop(token)

    payload: dict = {"timeout": 0, "allowed_updates": ["message", "callback_query"]}
    if offset:
        payload["offset"] = offset
    try:
        updates = tg(token, "getUpdates", payload)
    except Exception as exc:
        print(f"ОШИБКА: getUpdates: {exc}")
        return 1
    if not isinstance(updates, list):
        updates = []

    if not updates:
        print("Апдейтов нет.")
        return 0

    processed = 0
    errors = 0
    for update in updates:
        try:
            process_update(token, update)
            processed += 1
        except Exception as exc:
            errors += 1
            print(f"апдейт {update.get('update_id')} | ошибка: {exc}")

    new_offset = max(u["update_id"] for u in updates) + 1
    try:
        set_offset(new_offset)
    except Exception as exc:
        print(f"ВНИМАНИЕ: смещение не записано ({exc}) — следующий прогон повторит апдейты.")

    print(f"ИТОГО: апдейтов {len(updates)}, обработано {processed}, с ошибкой {errors}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
