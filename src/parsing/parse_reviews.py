import argparse
import hashlib
import logging
import re
import time
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from openpyxl import Workbook

# Площадка и адрес страницы со списком отзывов
SOURCES = {
    "banki.ru": "https://www.banki.ru/services/responses/list/?is_countable=on&bank=tcs",
}

# Селекторы карточки отзыва
CARD = "article, div.review, div[itemprop='review']"
DATE = "time, span[itemprop='datePublished'], span.date"
MARK = "span[itemprop='ratingValue'], span.rating, .review-rating"
TEXT = "div[itemprop='reviewBody'], div.review-text, .review-body"
COMPANY = "[data-field='company'], .company"
AUTHOR = "a[href*='/services/responses/user/'], [data-field='client_id']"
EMOTION = "[data-field='emotion'], .review-emotion"

# Состав выходного файла: пять полей карточки отзыва
COLUMNS = ["review_dttm", "id_client", "company", "review_mark", "review_text"]

# Отзывам без звёзд площадка ставит словесную пометку вместо числа
NO_MARK = {
    "негативный": "без оценки (негативный)",
    "нейтральный": "без оценки (нейтральный)",
    "позитивный": "без оценки (позитивный)",
}

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)",
                        "Accept-Language": "ru-RU,ru;q=0.9"})

# перед обходом проверяется соединение
REQUEST_TIMEOUT = 30


# Проверка доступа: без ответа площадки обход не начинается
def check_access():
    for url in SOURCES.values():
        try:
            response = SESSION.get(url, timeout=REQUEST_TIMEOUT)
        except requests.Timeout as error:
            raise SystemExit(
                f"нет соединения с {url}: превышен таймаут {REQUEST_TIMEOUT} с"
            ) from error
        except requests.RequestException as error:
            raise SystemExit(f"нет соединения с {url}: {error}") from error
        if response.status_code != 200:
            raise SystemExit(
                f"нет соединения с {url}: код ответа {response.status_code}"
            )


# Значение поля карточки или пустая строка
def pick(card, selector):
    node = card.select_one(selector)
    return node.get_text(" ", strip=True) if node else ""


# Идентификатор клиента: 32 шестнадцатеричных символа из ссылки на профиль
def client_id(card):
    node = card.select_one(AUTHOR)
    if node is None:
        return ""
    source = node.get("href") or node.get_text("", strip=True)
    if not source:
        return ""
    return hashlib.md5(source.encode("utf-8")).hexdigest()


# Дата публикации из текста карточки
def parse_date(text):
    match = re.search(r"\d{2}\.\d{2}\.\d{4}", text or "")
    if match is None:
        return ""
    return datetime.strptime(match.group(0), "%d.%m.%Y").isoformat(sep=" ")


# Оценка: число от 1 до 5 или словесная пометка для отзывов без звёзд
def parse_mark(card):
    mark_match = re.search(r"[1-5]", pick(card, MARK).replace(",", "."))
    if mark_match:
        return int(mark_match.group(0))
    emotion = pick(card, EMOTION).strip().lower()
    return NO_MARK.get(emotion, "")


# Разбор страницы: карточки отзывов, дата и оценка из текста
def parse_page(html):
    rows = []
    for card in BeautifulSoup(html, "html.parser").select(CARD):
        review_dttm = parse_date(pick(card, DATE))
        text = pick(card, TEXT)
        if not review_dttm or not text:
            continue
        rows.append({
            "review_dttm": review_dttm,
            "id_client": client_id(card),
            "company": pick(card, COMPANY),
            "review_mark": parse_mark(card),
            "review_text": text,
        })
    return rows


# Обход страниц площадки с повторами запросов и отбрасыванием дублей
def collect(name, url, pages=5):
    seen, rows = set(), []
    for page in range(1, pages + 1):
        html = None
        for attempt in range(1, 4):
            try:
                separator = "&" if "?" in url else "?"
                response = SESSION.get(f"{url}{separator}page={page}", timeout=20)
                if response.status_code == 200:
                    html = response.text
                    break
            except requests.RequestException as error:
                logging.warning("ошибка запроса %s: %s", url, error)
            time.sleep(1.5 * attempt)
        if html is None:
            break
        for row in parse_page(html):
            key = (row["review_dttm"], row["review_text"])
            if key not in seen:
                seen.add(key)
                rows.append(row)
        time.sleep(1.5)
    logging.info("площадка %s: собрано строк %s", name, len(rows))
    return rows


def main():
    parser = argparse.ArgumentParser(description="Сбор отзывов с banki.ru")
    parser.add_argument("--output", default="data/incoming/reviews.xlsx")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    check_access()
    rows = []
    for name, url in SOURCES.items():
        rows.extend(collect(name, url))
    book = Workbook()
    sheet = book.active
    sheet.append(COLUMNS)
    for row in rows:
        sheet.append([row.get(column) for column in COLUMNS])
    book.save(args.output)
    logging.info("записано строк %s в %s", len(rows), args.output)


if __name__ == "__main__":
    raise SystemExit(main())
