-- 005_subscriptions.sql — таблица подписок пользователя
-- Парсер-робот публичной активности статей
-- СУБД: PostgreSQL (Supabase)

-- ============================================================
-- Таблица subscriptions — подписки
-- ============================================================
create table subscriptions (
    id        bigint generated always as identity primary key,
    url       text not null unique,
    title     text,
    is_active boolean not null default true
);

comment on table  subscriptions            is 'Подписки пользователя: авторы, хабы, компании';
comment on column subscriptions.url        is 'Адрес страницы подписки на Хабре (уникальный)';
comment on column subscriptions.title      is 'Название подписки как на Хабре — по нему сверяются хабы из RSS';
comment on column subscriptions.is_active  is 'Учитывать ли подписку при формировании сводки';

-- Тип подписки (автор / хаб / компания) отдельной колонкой не хранится —
-- он однозначно определяется по адресу: /users/ -> автор, /hubs/ -> хаб,
-- /companies/ -> компания. Колонки kind и signal в схеме не заводятся.
