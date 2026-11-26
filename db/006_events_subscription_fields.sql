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
