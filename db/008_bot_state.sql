-- 008_bot_state.sql — состояние Telegram-бота с меню.
-- Запускать после 001_init.sql.

-- Меню бота (bot.py) опрашивает getUpdates каждые 5 минут из GitHub Actions.
-- Смещение хранится в базе, чтобы каждый запуск подхватывал только новые
-- события бота, а не повторял обработанные на прошлом запуске.

create table if not exists bot_state (
    id            integer primary key default 1 check (id = 1),
    update_offset bigint not null default 0
);

insert into bot_state (id, update_offset) values (1, 0)
on conflict (id) do nothing;

comment on table  bot_state            is 'Состояние меню бота: ровно одна строка (id = 1)';
comment on column bot_state.update_offset is 'Смещение getUpdates: id последнего обработанного апдейта + 1';
