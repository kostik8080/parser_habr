-- Пересоздание базы по миграциям проекта parser_habr (001-007).
-- Сначала снос старых таблиц (включая экспериментальные users / user_subscriptions),
-- затем чистовая схема + наполнение. Запускать целиком, один раз.

drop table if exists events cascade;
drop table if exists summaries cascade;
drop table if exists subscriptions cascade;
drop table if exists user_subscriptions cascade;
drop table if exists users cascade;
drop table if exists sources cascade;

-- 001_init.sql — инициализация схемы БД
-- Парсер-робот публичной активности статей
-- СУБД: PostgreSQL (Supabase)

-- ============================================================
-- Таблица sources — источники
-- ============================================================
create table sources (
    id              bigint generated always as identity primary key,
    url             text not null unique,
    title           text,
    is_active       boolean not null default true,
    last_checked_at timestamptz,
    last_success_at timestamptz,
    error_streak    integer not null default 0
);

comment on table  sources               is 'Источники, за которыми следит сборщик';
comment on column sources.url           is 'Адрес источника (уникальный)';
comment on column sources.title         is 'Название источника для удобства чтения';
comment on column sources.is_active     is 'Включён ли источник';
comment on column sources.last_checked_at is 'Когда сборщик последний раз обращался к источнику';
comment on column sources.last_success_at is 'Когда источник последний раз успешно ответил';
comment on column sources.error_streak  is 'Сколько ошибок подряд (сбрасывается при успешном ответе)';

-- ============================================================
-- Таблица events — события
-- ============================================================
create table events (
    id            bigint generated always as identity primary key,
    source_id     bigint not null references sources(id),
    material_url  text not null unique,
    event_type    text not null,
    published_at  timestamptz,
    collected_at  timestamptz not null default now()
);

comment on table  events              is 'События по материалам (реакции, новые статьи, правки, подборки)';
comment on column events.source_id    is 'Ссылка на источник, от которого пришло событие';
comment on column events.material_url is 'Ссылка на материал. Уникальный ключ события — защита от дублей при повторных прогонах';
comment on column events.event_type   is 'Тип события: reaction / new_article / update / featured';
comment on column events.published_at is 'Дата публикации материала. Может быть пустой — не у всех источников есть эта дата';
comment on column events.collected_at is 'Когда сборщик увидел материал. Всегда заполняется';

-- ============================================================
-- Таблица summaries — сводки
-- ============================================================
create table summaries (
    id                    bigint generated always as identity primary key,
    created_at            timestamptz not null default now(),
    content               text not null,
    delivered_to_telegram boolean not null default false,
    delivered_to_email    boolean not null default false
);

comment on table  summaries                   is 'Готовые сводки для отправки пользователю';
comment on column summaries.created_at        is 'Когда сводка сформирована';
comment on column summaries.content           is 'Текст сводки';
comment on column summaries.delivered_to_telegram is 'Доставлена ли в Telegram';
comment on column summaries.delivered_to_email    is 'Доставлена ли на email';
-- 002_sources.sql — наполнение таблицы sources
-- Парсер-робот публичной активности статей
-- СУБД: PostgreSQL (Supabase)

-- Источник: общая лента Habr. Фильтрация по подпискам
-- (авторы, хабы, компании) выполняется на этапе формирования сводки.

insert into sources (url, title, is_active)
values (
    'https://habr.com/ru/feed/',
    'Habr / общая лента',
    true
)
on conflict (url) do nothing;

-- Поля состояния (last_checked_at, last_success_at, error_streak)
-- не заполняем — их проставляет сборщик.
-- db/003_events_columns.sql
-- Добавляет в events колонки для заголовка, описания и изображения.
-- Этих полей нет в docs/db-schema.md — они нужны, чтобы сводка была
-- читаемой без обхода исходных страниц. Запускать после 001_init.sql.

alter table events
    add column if not exists title       text,
    add column if not exists description text,
    add column if not exists image_url   text;

comment on column events.title       is 'Заголовок материала из ленты';
comment on column events.description is 'Короткое описание материала (текст без разметки)';
comment on column events.image_url   is 'Ссылка на изображение материала, если есть';
-- db/004_fix_feed_url.sql
-- Подменяет адрес источника на настоящий RSS-поток Хабра.
--
-- Было:  https://habr.com/ru/feed/  — это HTML-страница (Content-Type: text/html),
--        XML там нет, сборщик по нему не работает.
-- Стало: https://habr.com/ru/rss/articles/ — RSS 2.0 всех публикаций Хабра
--        (Content-Type: text/xml), отдаёт 40 записей за прогон.
--
-- Поле url в таблице sources объявлено unique, поэтому апдейт упадёт,
-- если такой адрес уже заведён отдельной строкой.

update sources
set url = 'https://habr.com/ru/rss/articles/'
where url = 'https://habr.com/ru/feed/';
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
-- 006_events_subscription_fields.sql
-- Добавляет в events поля для привязки статьи к подпискам:
--   author_alias — псевдоним автора из RSS (dc:creator, публичный псевдоним, не ФИО).
--   hubs         — хабы статьи из RSS-категорий, включая метку «Блог компании X».
-- Без них сводка не сможет сопоставить статью с подписками на авторов, хабы и компании.
-- Запускать после 001_init.sql.

alter table events
    add column if not exists author_alias text,
    add column if not exists hubs         text[] not null default '{}';

comment on column events.author_alias is 'Псевдоним автора из RSS (dc:creator). Может быть пустым';
comment on column events.hubs         is 'Хабы статьи из RSS-категорий (текстовые метки ленты)';
-- 007_subscriptions_seed.sql — подписки пользователя
-- Запускать после 005_subscriptions.sql.
-- Повторный запуск безопасен: on conflict (url) do nothing.
--
-- Все адреса проверены запросами к Хабру и сверены с sitemap_hubs.xml /
-- sitemap_companies.xml и заголовками страниц (15.11.2026).
-- Референс: скриншоты подписок от 15.11.2026 (4 автора, 40 хабов, 35 компаний).
-- Хаб «Высоконагруженные системы» на Хабре не найден — см. закомментированную
-- строку в разделе хабов.
--
-- Название для хаба и компании — как на Хабре: по нему (и по слагу адреса)
-- сводка сверяет хабы статьи из RSS с подпиской.

insert into subscriptions (url, title, is_active) values
    -- ============================================================
    -- АВТОРЫ (4)
    -- ============================================================
    ('https://habr.com/ru/users/freehabr/', 'freehabr', true),
    ('https://habr.com/ru/users/Ninil/', 'Ninil', true),
    ('https://habr.com/ru/users/pavelkpv/', 'pavelkpv', true),
    ('https://habr.com/ru/users/SD_new/', 'SD_new', true),
    -- ============================================================
    -- ХАБЫ (39 активных + 1 не найден)
    -- ============================================================
    ('https://habr.com/ru/hubs/angular/', 'Angular', true),
    ('https://habr.com/ru/hubs/browsers/', 'Браузеры', true),
    ('https://habr.com/ru/hubs/cakephp/', 'CakePHP', true),
    ('https://habr.com/ru/hubs/client_side_optimization/', 'Клиентская оптимизация', true),
    ('https://habr.com/ru/hubs/csharp/', 'C#', true),
    ('https://habr.com/ru/hubs/css/', 'CSS', true),
    ('https://habr.com/ru/hubs/django/', 'Django', true),
    ('https://habr.com/ru/hubs/edge/', 'Microsoft Edge', true),
    ('https://habr.com/ru/hubs/firefox/', 'Firefox', true),
    ('https://habr.com/ru/hubs/flask/', 'Flask', true),
    ('https://habr.com/ru/hubs/git/', 'Git', true),
    ('https://habr.com/ru/hubs/github/', 'GitHub', true),
    ('https://habr.com/ru/hubs/google_chrome/', 'Google Chrome', true),
    ('https://habr.com/ru/hubs/hadoop/', 'Hadoop', true),
    ('https://habr.com/ru/hubs/history/', 'История IT', true),
    ('https://habr.com/ru/hubs/html5/', 'HTML', true),
    ('https://habr.com/ru/hubs/ie/', 'Internet Explorer', true),
    ('https://habr.com/ru/hubs/instant_messaging/', 'Мессенджеры', true),
    ('https://habr.com/ru/hubs/artificial_intelligence/', 'Искусственный интеллект', true),
    ('https://habr.com/ru/hubs/it-infrastructure/', 'IT-инфраструктура', true),
    ('https://habr.com/ru/hubs/itstandarts/', 'IT-стандарты', true),
    ('https://habr.com/ru/hubs/java/', 'Java', true),
    ('https://habr.com/ru/hubs/javascript/', 'JavaScript', true),
    ('https://habr.com/ru/hubs/kohanaphp/', 'Kohana', true),
    ('https://habr.com/ru/hubs/maths/', 'Математика', true),
    ('https://habr.com/ru/hubs/meteorjs/', 'Meteor.JS', true),
    ('https://habr.com/ru/hubs/nodejs/', 'Node.JS', true),
    ('https://habr.com/ru/hubs/open_source/', 'Open source', true),
    ('https://habr.com/ru/hubs/perl/', 'Perl', true),
    ('https://habr.com/ru/hubs/php/', 'PHP', true),
    ('https://habr.com/ru/hubs/python/', 'Python', true),
    ('https://habr.com/ru/hubs/reactjs/', 'ReactJS', true),
    ('https://habr.com/ru/hubs/ror/', 'Ruby on Rails', true),
    ('https://habr.com/ru/hubs/ruby/', 'Ruby', true),
    ('https://habr.com/ru/hubs/safari/', 'Safari', true),
    ('https://habr.com/ru/hubs/sql/', 'SQL', true),
    ('https://habr.com/ru/hubs/typescript/', 'TypeScript', true),
    ('https://habr.com/ru/hubs/web_design/', 'Веб-дизайн', true),
    ('https://habr.com/ru/hubs/webdev/', 'Веб-разработка', true),
    -- Хаб «Высоконагруженные системы» на Хабре не найден: нет в sitemap_hubs.xml,
    -- адреса highload / highload_systems / servers отдают 404 или чужую страницу.
    -- Проверь подписку в профиле; если хаб появился — раскомментируй:
    -- ('https://habr.com/ru/hubs/<слаг>/', 'Высоконагруженные системы', true),
    -- ============================================================
    -- КОМПАНИИ (35)
    -- ============================================================
    ('https://habr.com/ru/companies/2gis/', '2ГИС', true),
    ('https://habr.com/ru/companies/avito/', 'AvitoTech', true),
    ('https://habr.com/ru/companies/bitrix/', 'Битрикс24', true),
    ('https://habr.com/ru/companies/dododev/', 'Dodo Engineering', true),
    ('https://habr.com/ru/companies/epam_systems/', 'EPAM', true),
    ('https://habr.com/ru/companies/habr/', 'Хабр', true),
    ('https://habr.com/ru/companies/haulmont/', 'Haulmont', true),
    ('https://habr.com/ru/companies/hexlet/', 'Хекслет', true),
    ('https://habr.com/ru/companies/hh/', 'hh.ru', true),
    ('https://habr.com/ru/companies/hsespb/', 'Питерская Вышка', true),
    ('https://habr.com/ru/companies/ivi/', 'Онлайн-кинотеатр Иви', true),
    ('https://habr.com/ru/companies/jetbrains/', 'JetBrains', true),
    ('https://habr.com/ru/companies/jugru/', 'JUG Ru Group', true),
    ('https://habr.com/ru/companies/lamoda/', 'Lamoda Tech', true),
    ('https://habr.com/ru/companies/microsoft/', 'Microsoft', true),
    ('https://habr.com/ru/companies/otus/', 'OTUS', true),
    ('https://habr.com/ru/companies/ozontech/', 'Ozon Tech', true),
    ('https://habr.com/ru/companies/piter/', 'Издательский дом «Питер»', true),
    ('https://habr.com/ru/companies/postgrespro/', 'Postgres Professional', true),
    ('https://habr.com/ru/companies/pvs-studio/', 'PVS-Studio', true),
    ('https://habr.com/ru/companies/qiwi/', 'QIWI', true),
    ('https://habr.com/ru/companies/rambler/', 'Rambler&Co', true),
    ('https://habr.com/ru/companies/recognitor/', 'Recognitor', true),
    ('https://habr.com/ru/companies/ruvds/', 'RUVDS.com', true),
    ('https://habr.com/ru/companies/sberbank/', 'Сбер', true),
    ('https://habr.com/ru/companies/sberdevices/', 'SberDevices', true),
    ('https://habr.com/ru/companies/skbkontur/', 'Контур', true),
    ('https://habr.com/ru/companies/skillfactory/', 'Skillfactory', true),
    ('https://habr.com/ru/companies/tuturu/', 'Туту', true),
    ('https://habr.com/ru/companies/vk/', 'VK', true),
    ('https://habr.com/ru/companies/voximplant/', 'Voximplant', true),
    ('https://habr.com/ru/companies/wrike/', 'Wrike', true),
    ('https://habr.com/ru/companies/yandex/', 'Яндекс', true),
    ('https://habr.com/ru/companies/yandex_praktikum/', 'Яндекс Практикум', true),
    ('https://habr.com/ru/companies/yoomoney/', 'ЮMoney', true)
on conflict (url) do nothing;
