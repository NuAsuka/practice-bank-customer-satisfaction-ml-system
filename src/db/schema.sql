
CREATE TABLE IF NOT EXISTS company (
    company_id   smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_code text     NOT NULL UNIQUE,
    company_name text     NOT NULL
);

COMMENT ON TABLE company IS 'Направление бизнеса: банк, страховая, инвестиции и другие';
COMMENT ON COLUMN company.company_code IS 'Код без учёта регистра и лишних пробелов';

CREATE TABLE IF NOT EXISTS review_source (
    source_id   smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_code text     NOT NULL UNIQUE,
    source_name text     NOT NULL
);

COMMENT ON TABLE review_source IS 'Площадка, с которой пришёл отзыв; в наборе одна площадка banki.ru';

CREATE TABLE IF NOT EXISTS review_mark (
    mark_id    smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    mark_code  text     NOT NULL UNIQUE,
    mark_name  text     NOT NULL,
    mark_value smallint CHECK (mark_value BETWEEN 1 AND 5)
);

COMMENT ON TABLE review_mark IS 'Оценка из отзыва; у значений «без оценки» числовая часть пустая';

CREATE TABLE IF NOT EXISTS client (
    client_id          bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    client_external_id varchar(32) NOT NULL UNIQUE,
    first_review_dttm  timestamptz NOT NULL
);

COMMENT ON TABLE client IS 'Клиент; дата первого отзыва заполняется по самой ранней публикации';

CREATE TABLE IF NOT EXISTS review (
    review_id   bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    client_id   bigint      NOT NULL REFERENCES client (client_id),
    review_dttm timestamptz NOT NULL,
    company_id  smallint    NOT NULL REFERENCES company (company_id),
    source_id   smallint    NOT NULL REFERENCES review_source (source_id),
    mark_id     smallint    REFERENCES review_mark (mark_id),
    review_text text,
    UNIQUE (client_id, review_dttm)
);

COMMENT ON TABLE review IS 'Отзыв клиента: одна строка на публикацию';
COMMENT ON COLUMN review.review_text IS 'Текст отзыва; у части записей пустой';

CREATE INDEX IF NOT EXISTS ix_review_review_dttm ON review (review_dttm);
CREATE INDEX IF NOT EXISTS ix_review_company_id  ON review (company_id);
CREATE INDEX IF NOT EXISTS ix_review_source_id   ON review (source_id);
CREATE INDEX IF NOT EXISTS ix_review_mark_id     ON review (mark_id);
CREATE INDEX IF NOT EXISTS ix_client_first_review_dttm ON client (first_review_dttm);
