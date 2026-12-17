from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

SCHEMA = "public"
DEFAULT_DSN = "postgresql://admin:admin@localhost:5434/practice"
TIMEZONE = "Europe/Moscow"
SCHEMA_PATH = Path(__file__).resolve().parents[2] / "db" / "schema.sql"

DEFAULT_XLSX = "data/raw/dataset-sots-seti-banki-5cols.xlsx"

# Площадка одна, поэтому код источника задаётся загрузчику, а не читается из файла
SOURCE_NAME = "banki.ru"

COLUMNS = ["review_dttm", "id_client", "company", "review_mark", "review_text"]

TABLES = ["review", "client", "company", "review_source", "review_mark"]


def is_null(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def clean_text(value) -> str | None:
    """Убирает пробелы по краям и повторные пробелы, сохраняя регистр."""
    if is_null(value):
        return None
    text = " ".join(str(value).split())
    return text or None


def norm_text(value) -> str | None:
    """Нормализованный код справочника: регистр и пробелы не различаются."""
    text = clean_text(value)
    return text.casefold() if text else None


def clean_long_text(value) -> str | None:
    """Текст отзыва: убираем только внешние пробелы, переносы строк сохраняем."""
    if is_null(value):
        return None
    text = str(value).strip()
    return text or None


def parse_mark_value(value) -> int | None:
    """Числовая часть review_mark; у значений «без оценки» её нет."""
    if is_null(value):
        return None
    try:
        number = float(str(value).replace(",", "."))
    except ValueError:
        return None
    if number.is_integer() and 1 <= number <= 5:
        return int(number)
    return None


def parse_datetime(series: pd.Series) -> pd.Series:
    """Разбирает дату и явно приводит её к часовому поясу источника."""
    parsed = pd.to_datetime(series, errors="coerce", format="mixed")
    if parsed.dt.tz is None:
        return parsed.dt.tz_localize(TIMEZONE)
    return parsed.dt.tz_convert(TIMEZONE)


# Загрузка справочников

def load_lookup(
    cur,
    table: str,
    id_col: str,
    code_col: str,
    name_col: str,
    values,
) -> dict[str, int]:
    """Заполняет плоский справочник и возвращает соответствие code -> id."""
    unique: dict[str, str] = {}
    for value in values:
        name = clean_text(value)
        code = norm_text(name)
        if code is not None:
            unique.setdefault(code, name)

    if not unique:
        return {}

    rows = sorted(unique.items())
    execute_values(
        cur,
        f"INSERT INTO {SCHEMA}.{table} ({code_col}, {name_col}) VALUES %s "
        f"ON CONFLICT ({code_col}) DO NOTHING",
        rows,
        page_size=500,
    )
    cur.execute(f"SELECT {id_col}, {code_col} FROM {SCHEMA}.{table}")
    return {code: pk for pk, code in cur.fetchall()}


def load_marks(cur, values) -> dict[str, int]:
    """Справочник оценок: код, отображаемое значение и число 1–5."""
    unique: dict[str, tuple[str, int | None]] = {}
    for value in values:
        name = clean_text(value)
        code = norm_text(name)
        if code is not None:
            unique.setdefault(code, (name, parse_mark_value(name)))

    if not unique:
        return {}

    rows = sorted(
        (code, name, mark_value)
        for code, (name, mark_value) in unique.items()
    )
    execute_values(
        cur,
        f"INSERT INTO {SCHEMA}.review_mark (mark_code, mark_name, mark_value) "
        "VALUES %s ON CONFLICT (mark_code) DO NOTHING",
        rows,
        page_size=500,
    )
    cur.execute(f"SELECT mark_id, mark_code FROM {SCHEMA}.review_mark")
    return {code: pk for pk, code in cur.fetchall()}


def load_clients(cur, frame: pd.DataFrame) -> dict[str, int]:
    """Одна строка на клиента; дата усредняется до самой ранней публикации."""
    clients = (
        frame[["id_client", "review_dttm"]]
        .sort_values(["id_client", "review_dttm"], kind="stable")
        .drop_duplicates(subset=["id_client"], keep="first")
    )

    rows = [
        (clean_text(row["id_client"]), row["review_dttm"])
        for row in clients.to_dict("records")
    ]

    execute_values(
        cur,
        f"INSERT INTO {SCHEMA}.client "
        "(client_external_id, first_review_dttm) VALUES %s "
        "ON CONFLICT (client_external_id) DO NOTHING",
        rows,
        page_size=1000,
    )
    cur.execute(
        f"SELECT client_id, client_external_id FROM {SCHEMA}.client"
    )
    return {external_id: pk for pk, external_id in cur.fetchall()}


def connect(dsn: str, attempts: int = 30):
    for attempt in range(1, attempts + 1):
        try:
            return psycopg2.connect(dsn)
        except psycopg2.OperationalError:
            if attempt == attempts:
                raise
            time.sleep(1)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Загрузка набора отзывов banki.ru в ER-модель практики"
    )
    parser.add_argument("xlsx_path", nargs="?", default=DEFAULT_XLSX)
    parser.add_argument(
        "--dsn", default=os.environ.get("DATABASE_URL", DEFAULT_DSN)
    )
    args = parser.parse_args()

    frame = pd.read_excel(
        args.xlsx_path, dtype=str, keep_default_na=False, na_values=[""]
    )
    missing = [column for column in COLUMNS if column not in frame.columns]
    if missing:
        raise SystemExit(f"В файле нет колонок: {missing}")

    frame = frame[COLUMNS].copy()
    frame["review_dttm"] = parse_datetime(frame["review_dttm"])
    frame = frame[
        frame["review_dttm"].notna()
        & frame["id_client"].notna()
        & frame["company"].notna()
    ].reset_index(drop=True)

    conn = connect(args.dsn)
    try:
        with conn.cursor() as cur:
            cur.execute("SET TIME ZONE %s", (TIMEZONE,))
            cur.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
            cur.execute(
                "TRUNCATE "
                + ", ".join(f"{SCHEMA}.{table}" for table in TABLES)
                + " RESTART IDENTITY CASCADE"
            )

            company_ids = load_lookup(
                cur, "company", "company_id", "company_code", "company_name",
                frame["company"],
            )
            source_ids = load_lookup(
                cur, "review_source", "source_id", "source_code",
                "source_name", [SOURCE_NAME],
            )
            mark_ids = load_marks(cur, frame["review_mark"])

            clients = load_clients(cur, frame)

            source_id = source_ids[norm_text(SOURCE_NAME)]

            def optional_id(mapping: dict[str, int], value) -> int | None:
                code = norm_text(value)
                return mapping.get(code) if code else None

            rows = []
            skipped = 0
            for row in frame.to_dict("records"):
                client_id = clients.get(clean_text(row["id_client"]))
                company_id = optional_id(company_ids, row["company"])

                if client_id is None or company_id is None:
                    skipped += 1
                    continue

                rows.append((
                    client_id,
                    row["review_dttm"],
                    company_id,
                    source_id,
                    optional_id(mark_ids, row["review_mark"]),
                    clean_long_text(row["review_text"]),
                ))

            execute_values(
                cur,
                f"INSERT INTO {SCHEMA}.review "
                "(client_id, review_dttm, company_id, source_id, mark_id, "
                " review_text) VALUES %s "
                "ON CONFLICT (client_id, review_dttm) DO NOTHING",
                rows,
                page_size=1000,
            )

            cur.execute(
                f"SELECT {', '.join(f'(SELECT count(*) FROM {SCHEMA}.{table})' for table in TABLES)}"
            )
            counts = cur.fetchone()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    print(f"Строк в файле          {len(frame):>7,}")
    if skipped:
        print(f"Пропущено строк        {skipped:>7,}  (не найдены обязательные справочники)")
    for table, count in zip(TABLES, counts):
        print(f"{SCHEMA + '.' + table:<22} {count:>7,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
