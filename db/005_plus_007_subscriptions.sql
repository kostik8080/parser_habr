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
