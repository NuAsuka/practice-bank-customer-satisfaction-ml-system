-- Запрос 1. Общая сводка: сколько записей загружено в базу
SELECT
    (SELECT count(*) FROM review)                           AS reviews,
    (SELECT count(*) FROM client)                           AS clients,
    (SELECT count(*) FROM company)                          AS companies,
    (SELECT count(*) FROM review WHERE review_text IS NULL) AS empty_texts;

-- Запрос 2. Динамика по месяцам: фильтр по периоду наблюдения и группировка
-- Месяц считается в московском времени: момент публикации хранится с часовым поясом
SELECT
    date_trunc('month', r.review_dttm AT TIME ZONE 'Europe/Moscow')::date AS month,
    count(*)                                                              AS reviews,
    count(m.mark_value)                                                   AS rated,
    round(avg(m.mark_value), 2)                                           AS avg_mark,
    round(
        100.0 * count(*) FILTER (WHERE m.mark_value <= 3)
        / nullif(count(m.mark_value), 0),
        2
    )                                                                     AS negative_percent
FROM review r
LEFT JOIN review_mark m USING (mark_id)
WHERE r.review_dttm >= DATE '2026-01-01'
  AND r.review_dttm <  DATE '2026-12-01'
GROUP BY 1
ORDER BY 1;
