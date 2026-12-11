# -*- coding: utf-8 -*-
"""
Парсер ежедневных WhatsApp-сообщений Pâté (акции дня по точкам)
-> сопоставление с мастер-каталогом (catalog.json)
-> готовые карточки для CRM (формат близкий к POST /api/products из box-endpoint.md)

ИСПОЛЬЗОВАНИЕ:
    python3 parse_daily.py raw_messages.txt catalog.json > result.json

raw_messages.txt — просто весь текст, который тебе пришёл в WhatsApp за день
(можно копипастить, как есть, со всеми точками подряд).

catalog.json — мастер-каталог (пример: catalog_paste.json), который мы один раз
строим из PDF/реального меню и потом только дополняем.
"""
import re
from pate_branches import location_words, pate_branch, photo_matches_branch
from price_safety import safe_item_parser, safe_card_parser
import json
import sys
import datetime
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

from photo_library import royalty_branch_key, photo_venue_for_store, LEGACY_IMAGE_PATHS, is_legacy_general, select_legacy_named_image, select_general_image, name_key, photo_review_fields, read_manifest, safe_image, select_product_image

CATEGORY_NAME = "Кондитерские изделия"
DEFAULT_EXPIRY_DAYS = 1   # по умолчанию +1 день, можно передать др. число в build_card
STATUS = "AVAILABLE"
DEFAULT_DISCOUNT_PCT = 40  # стандартная скидка Pâté на акционные позиции
PARTNER_DEFAULT_DISCOUNTS = {"coffi": 60, "royalty": 50, "tortikipirogi": 20}

# точка -> storeId. Заполнить, когда узнаешь точные id (ты сказал, их 5).
STORE_IDS = {
    "туран": None,
    "пате туран": None,
    "толе би": None,
    "пате толе би": None,
    "достык": None,
    "достык пате": None,
    "ишим": None,
    "пате ишим": None,
    "калдаякова": None,
    "бухар жырау": None,
    "пате бухар жырау": None,
}

# нормализация размеров — баристы пишут по-разному
SIZE_SYNONYMS = {
    "мини": "мини", "мин": "мини", "mini": "мини", "маленький": "мини", "маленькая": "мини",
    "макси": "большой", "макс": "большой", "maxi": "большой", "max": "большой",
    "большой": "большой", "большая": "большой", "болшой": "большой", "болшая": "большой",
    "больш": "большой", "большое": "большой", "бол": "большой",
    "средний": "средний", "средняя": "средний",
    "половина": "средний",
    "пол": "средний",
    "порция": "порция", "порции": "порция", "пор": "порция", "порционно": "порция",
    "порционный": "порция", "порц": "порция",
    "целый": "большой",
}

# слова, которые не должны мешать сопоставлению (порядок/наличие)
STOPWORDS = {"тарт", "пирог", "с"}

STORE_WORDS = {
    "пате", "туран", "толе", "би", "достык", "ишим", "калдаякова",
    "бухар", "жырау", "royalty", "coffee", "кофе", "оливка", "olivka",
    "республика", "жаннур", "сембинова", "аружан", "сыганак", "жиенкулова",
    "абая", "coffi", "бокейхана",
}

IMAGES_DIR = Path(__file__).resolve().parent / "images"
IGNORED_MESSAGE_LINES = {
    "добрый вечер", "доброе утро", "добрый день", "все газуем", "газуем",
    "сегодняшнее", "сегодняшние", "на сегодня",
}
PARTNER_CATEGORY = {
    "royalty": "Кофейня",
    "coffi": "Кофейня",
    "tortikipirogi": "Кондитерские изделия",
    "social_hub": "Кофейня",
    "kahve": "Кофейня",
    "summer": "Кофейня",
    "afs10": "Кофейня",
}
MANUAL_REVIEW_PARTNERS = set()
# The master catalog only describes Pâté products; fuzzy-matching other partners against it
# produced false "ambiguous match"/"not in catalog" reviews and blocked every card.
NON_CATALOG_PARTNERS = set(PARTNER_CATEGORY) - {"coffi", "royalty"}
# Partner status updates repeat already published items and must not create products again.
STATUS_MESSAGE_RE = re.compile(
    r"^\s*(?:забрал|брон|продан|продали|купил|выкупил|заберет|заберёт|раскуплен|распродал)",
    re.IGNORECASE,
)

QTY_RE = re.compile(
    r"\b(?P<qty>\d+)\s*(?P<unit>шт(?:ука|уки|ук)?|ш|пор(?:ция|ции|ций)?|уп(?:аковка|аковки|аковок)?)\b",
    re.IGNORECASE,
)
PRICE_UNIT_RE = re.compile(r"(?<=\d)\s*(?:тенге|тг|т|₸)\b", re.IGNORECASE)

NAME_REPLACEMENTS = [
    (r"\bфриске\b", "фрикасе"),
    (r"\bтво+рожн", "творожн"),
    (r"\bпирожок\s+картошка\b", "пирожок с картошкой"),
    (r"\bпирожок\s+капуста\b", "пирожок с капустой"),
    (r"\bсинабоны\b", "синнабон"),
    (r"\bсиннабоны\b", "синнабон"),
    (r"\bскандинаски\b", "скандинавский"),
    (r"\bскандинавски\b", "скандинавский"),
    (r"\bслойка\s+сосиск[аи]\b", "слойка с колбаской"),
    (r"\bсосиск[аи]\b", "колбаской"),
    (r"\bслойка\s+творог\b", "слойка творожная"),
    (r"\bшоко\b", "шоколад"),
    (r"\bфисташкам\b", "фисташка"),
    (r"\bстннабон|\bсинабон|\bсинобон|\bсинамон|\bсинабонн", "синнабон"),
    (r"\bслойка\s+с\s+черникой\b", "слойка черника"),
    (r"\bтат\b", "тарт"),
]

# Typos of "вместо" seen in partner chats; only fixed when they sit between two prices.
VMESTO_TYPOS = re.compile(
    r"(?<=\d)\s+(?:в\s?место|вмест[оа]?|ыместо|вмесьо|весто|вмесо|вмето|вмсето|вмеслто|вимсто|вмесито|вместь|вм|вм\.|в\.м\.)\s+(?=\d)",
    re.IGNORECASE,
)
# "2 880 тг" — thousands separated by a space or a no-break space.
SPACED_THOUSANDS = re.compile(r"(?<![\d.,])(\d{1,3})[ \u00a0\u202f](\d{3})(?=\s*(?:тенге|тг|т|₸|вместо|$|\s+вместо|\s*\d+\s*шт))",
                              re.IGNORECASE)
# Words that never identify a product (used by the Pâté exact matcher).
MATCH_NOISE = {"с", "и", "в", "на", "со", "шт", "пор", "уп", "тарт"}


def normalize(s: str) -> str:
    s = unicodedata.normalize("NFC", s).lower().strip()
    s = re.sub(r"ё", "е", s)
    s = re.sub(r"[^\w\s]", " ", s, flags=re.UNICODE)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def display_name(value: str) -> str:
    """Keep product names readable even when WhatsApp messages are all lowercase."""
    value = re.sub(r"\s+", " ", (value or "").strip())
    return value[:1].upper() + value[1:] if value else value


def tokenset(s: str):
    return {t for t in normalize(s).split() if t not in STOPWORDS and t not in SIZE_SYNONYMS}


def apply_name_replacements(name: str) -> str:
    for pattern, repl in NAME_REPLACEMENTS:
        name = re.sub(pattern, repl, name, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", name).strip()


def size_price_match(item, original_price=None):
    if original_price is None:
        return False
    return any(s.get("price") == original_price for s in item.get("sizes", {}).values())


def item_has_size(item, desired_size=None):
    if not desired_size:
        return False
    labels = set(item.get("sizes", {}).keys())
    candidates = {desired_size}
    if desired_size == "большой":
        candidates.update({"большая", "макси"})
    if desired_size == "средний":
        candidates.add("половина")
    return bool(labels & candidates)


def best_match(name_raw, catalog, threshold=0.62, original_price=None, desired_size=None, store=None):
    """catalog: список словарей {canonical, aliases:[...], sizes:{...}}"""
    prepared_name = apply_name_replacements(name_raw)
    raw_tokens = tokenset(prepared_name)
    best, best_score = None, 0.0
    ranked = []
    venue = partner_key(store) if store else None
    for item in catalog:
        if item.get("active", True) is False:
            continue
        item_venues = set(item.get("venues", []))
        if item_venues and venue not in item_venues:
            continue
        if venue not in {None, "pate", "royalty", "coffi"} and not item_venues:
            continue
        item_best_score = 0.0
        candidates = [item["canonical"]] + item.get("aliases", [])
        for c in candidates:
            c_tokens = tokenset(c)
            if not c_tokens or not raw_tokens:
                continue
            inter = len(raw_tokens & c_tokens)
            union = len(raw_tokens | c_tokens)
            jacc = inter / union if union else 0
            ratio = SequenceMatcher(
                None, " ".join(sorted(raw_tokens)), " ".join(sorted(c_tokens))
            ).ratio()
            score = max(jacc, ratio)
            if raw_tokens and raw_tokens <= c_tokens:
                score = max(score, 0.82)
            if size_price_match(item, original_price):
                score = min(1.0, score + 0.18)
            if desired_size:
                score = min(1.0, score + 0.12) if item_has_size(item, desired_size) else max(0.0, score - 0.25)
            if score > item_best_score:
                item_best_score = score
            if score > best_score:
                best_score, best = score, item
        if item_best_score:
            ranked.append((item_best_score, item))
    ranked = sorted(ranked, key=lambda x: x[0], reverse=True)
    if best_score >= threshold:
        return best, best_score, ranked[:5]
    return None, best_score, ranked[:5]


def preprocess_line(line: str, partner=None) -> str:
    """Нормализация строки перед парсингом:
    - убираем разделитель тысяч: 11.000 -> 11000, 12.000 -> 12000
    - убираем поясняющие скобки: (одна порция) -> ""
    - убираем "тыс" после числа
    - снимаем нумерацию: '1. Название' -> 'Название', '14. ⁠...' -> '...'
    - заменяем тире-разделитель: 'Название-1500' -> 'Название 1500'
    - убираем минус перед ценой: '-1380' -> '1380'
    """
    line = line.replace("\u2060", " ").replace("\ufeff", " ")
    line = re.sub(r"[\U00010000-\U0010ffff]", " ", line)
    line = line.lower().replace("ё", "е")
    line = strip_annotation_tail(line)
    # тысячный разделитель через точку: цифра.три_цифры -> слитно
    line = re.sub(r"(\d)\.(\d{3})\b", r"\1\2", line)
    line = SPACED_THOUSANDS.sub(r"\1\2", line)
    line = re.sub(r"(?<=\d)\s*(?:тенге|тг|т|₸)\b", " ", line, flags=re.IGNORECASE)
    line = VMESTO_TYPOS.sub(" вместо ", line)
    # убираем скобки с пояснениями: (одна порция), (порция), etc.
    line = re.sub(r"\([^)]*\)", "", line)
    # убираем "тыс" после числа (напр. "11.000 тыс")
    line = re.sub(r"\bтыс\b", "", line, flags=re.IGNORECASE)
    line = re.sub(r"\bвместе\b", "вместо", line, flags=re.IGNORECASE)
    line = re.sub(r"(?<=\d)\s*(?:тенге|тг|т|₸)(?=вместо)", " ", line, flags=re.IGNORECASE)
    line = PRICE_UNIT_RE.sub(" ", line)
    line = re.sub(r"вместо(?=\d)", "вместо ", line, flags=re.IGNORECASE)
    line = re.sub(r"(?<=\d)(?=вместо)", " ", line, flags=re.IGNORECASE)
    line = re.sub(r"\bпорци[ияй]\b|\bпорций\b", "пор", line, flags=re.IGNORECASE)
    line = re.sub(r"\bш\b", "шт", line, flags=re.IGNORECASE)
    line = re.sub(r"\bуп(?:ак(?:овк[аи])?)?\b", "уп", line, flags=re.IGNORECASE)
    line = re.sub(r"\s*/\s*", "/", line)
    # тире-разделитель в WhatsApp часто играет роль пробела.
    line = re.sub(r"[-–—]+", " ", line)
    # минус перед ценой в начале раздела цен: " -1380" -> " 1380"
    line = re.sub(r"(?<=\s)-(?=\d)", "", line)
    # убираем нумерацию в начале строки (1., 14., etc.) + возможный невидимый символ ⁠ (U+2060)
    line = re.sub(r"^\d+\.\s*", "", line.strip())
    # Replacements normalize Pâté spellings to catalog names; other partners keep their titles.
    if partner not in NON_CATALOG_PARTNERS:
        line = apply_name_replacements(line)
    line = re.sub(r"\s+", " ", line).strip()
    return line


def strip_annotation_tail(line: str) -> str:
    """Убирает пользовательские пояснения в конце строки вида:
    '... - нет "вместо", скидка посчитана по умолчанию'.

    Не трогаем реальные названия товаров с дефисом внутри, потому что там
    дефис обычно не окружён пробелами.
    """
    marker = re.search(r"\s-\s", line)
    if not marker:
        return line

    tail = line[marker.end():].strip()
    if not tail:
        return line[:marker.start()].strip()

    # "1112тг вместо 1390тг" has no word boundary after the digits, so look for any digit.
    if not re.search(r"\d", tail) and (
        "вместо" in tail or "скидк" in tail or "неоднознач" in tail or "провер" in tail or "нет" in tail
    ):
        return line[:marker.start()].strip()
    return line


def parse_store_header(line: str, allow_discount_only=True):
    """allow_discount_only=False: a line like "Заморозка скидкой 20%" is not a new store.
    Inside a store block it only names a discount group (see parse_lines)."""
    raw = line.strip()
    if not raw:
        return None
    greeting_branch = re.match(
        r"^(?:добрый вечер|доброе утро|добрый день)\s*[,!:\-]\s*(.+)$",
        raw,
        flags=re.IGNORECASE,
    )
    if greeting_branch:
        raw = greeting_branch.group(1).strip()
    elif normalize(raw) in IGNORED_MESSAGE_LINES:
        return None
    if re.search(r"\bвмест[ое]\b", raw, flags=re.IGNORECASE):
        return None
    discount_match = re.search(r"(\d{1,2})\s*%", raw)
    discount = int(discount_match.group(1)) if discount_match else None
    without_discount = re.sub(r"\d{1,2}\s*%", "", raw)
    without_discount = re.sub(r"[:()]", " ", without_discount)
    normalized = normalize(without_discount)
    tokens = set(normalized.split())
    photo_labels = {normalize(v.get("label", "")) for k, v in read_manifest(IMAGES_DIR).get("venues", {}).items() if k != "unassigned"}
    if pate_branch(without_discount):
        return location_words(without_discount), discount
    # Brand names also occur in products, e.g. "Чизкейк Пате 1шт".
    pate_header = re.fullmatch(r"пате(?: [а-яa-z]+)*(?: \d{1,3}[а-яa-z]?)?", normalized)
    if tokens & (STORE_WORDS - {"пате", "толе", "би", "туран"}) or pate_header or normalized in photo_labels or normalized == "libre":
        return normalized, discount
    if allow_discount_only and discount is not None and normalized and not re.search(r"\d", normalized):
        return normalized, discount
    return None


def discount_group_header(line: str):
    """Discount of a line like "безглютеновых полуфабрикатов скидкой 20%", else None.
    Such a line under "Пате Бухар жырау" is a group of the same store, not a store."""
    if parse_store_header(line, allow_discount_only=False):
        return None
    header = parse_store_header(line)
    return header[1] if header else None


def parse_lines(raw_text: str, default_store=None):
    """Делит текст на блоки по точкам.
    Заголовок точки = строка с названием точки, опционально с процентом скидки."""
    blocks = []
    current_store, current_discount, current_lines, current_reasons = default_store, None, [], []
    seen_store_headers = {}

    def flush():
        if current_store is not None and current_lines:
            blocks.append(
                {
                    "store": current_store,
                    "discount_pct": current_discount,
                    "lines": current_lines[:],
                    "reviewReasons": current_reasons[:],
                }
            )

    for line in raw_text.splitlines():
        line = line.strip()
        if not line:
            continue
        if normalize(line) in IGNORED_MESSAGE_LINES:
            continue
        # пропускаем сепараторные строки (----, ====, etc.)
        if re.match(r'^[-=_*]{3,}\s*$', line):
            continue

        header = parse_store_header(line, allow_discount_only=current_store is None)
        group_discount = discount_group_header(line) if current_store is not None and not header else None
        if group_discount is not None:
            # Same store, new discount group: earlier lines keep their own discount.
            flush()
            current_discount = group_discount
            current_lines = []
            continue
        if header:
            if not current_lines and header == (current_store, current_discount) and current_store in seen_store_headers:
                continue
            flush()
            current_store, current_discount = header
            current_lines = []
            current_reasons = []
            if current_store in seen_store_headers:
                current_reasons.append("повторный заголовок точки")
                if (
                    seen_store_headers[current_store] is not None
                    and current_discount is not None
                    and seen_store_headers[current_store] != current_discount
                ):
                    current_reasons.append("конфликт процента")
            seen_store_headers[current_store] = current_discount
            continue

        if current_store is not None:
            if current_lines and is_continuation(line, current_lines[-1]):
                # "Фисташка малина 1440" + new line "Вместо 2400" is one product line.
                current_lines[-1] = current_lines[-1].rstrip() + " " + line
            else:
                current_lines.append(line)
    flush()
    return blocks


CONTINUATION_START = re.compile(
    r"^(?:вместо|весто|вмесо|вмето|вмсето|вмест[оа]?)\b|^\d[\d\s.]*(?:тенге|тг|т|₸)?\s*(?:вместо|весто)\b",
    re.IGNORECASE,
)


def is_continuation(line, previous):
    """A line that only carries the price part of the previous product line."""
    text = normalize(line)
    if CONTINUATION_START.match(text):
        return not re.search(r"\bвместо\b\s*\d", normalize(previous))
    # "Творожный тарт микс" + new line "5160 вместо 8600": previous has no price at all.
    return bool(re.fullmatch(r"\d[\d\s]*(?:вместо\s*\d[\d\s]*)?(?:\d+\s*шт)?", text)) and not re.search(r"\d", previous)


def normalize_size_token(value: str):
    if not value:
        return None
    return SIZE_SYNONYMS.get(normalize(value), normalize(value))


def extract_quantity(text: str):
    qty = None
    unit = None

    def repl(match):
        nonlocal qty, unit
        qty = int(match.group("qty"))
        raw_unit = match.group("unit").lower()
        if raw_unit.startswith("пор"):
            unit = "пор"
        elif raw_unit.startswith("шт") or raw_unit == "ш":
            unit = "шт"
        elif raw_unit.startswith("уп"):
            unit = "уп"
        else:
            unit = raw_unit
        return " "

    cleaned = QTY_RE.sub(repl, text)
    return re.sub(r"\s+", " ", cleaned).strip(), qty, unit


def trailing_small_quantity(text: str):
    m = re.search(r"\b(\d{1,2})\s*$", text)
    if not m:
        return text, None
    qty = int(m.group(1))
    cleaned = text[:m.start()].strip()
    return cleaned, qty


def parse_slash_variants(raw: str):
    size_words = r"(?:мини|мин|макси|макс|большой|большая)"
    pattern = re.compile(
        rf"^(?P<name>.+?)\s+(?P<sizes>{size_words}(?:/{size_words})+)\s+"
        r"(?P<prices>\d+(?:/\d+)+)\s+вместо\s+(?P<origs>\d+(?:/\d+)+)(?P<tail>.*)$",
        re.IGNORECASE,
    )
    m = pattern.match(raw)
    if not m:
        return None
    sizes = [normalize_size_token(x) for x in m.group("sizes").split("/")]
    prices = [int(x) for x in m.group("prices").split("/")]
    origs = [int(x) for x in m.group("origs").split("/")]
    if not (len(sizes) == len(prices) == len(origs)):
        return None
    _, qty, qty_unit = extract_quantity(m.group("tail"))
    qty = qty or 1
    return [
        {
            "name": f"{m.group('name').strip()} {size}",
            "price": price,
            "originalPrice": orig,
            "qty": qty,
            "qtyUnit": qty_unit,
            "size": size,
            "assumedDiscount": False,
            "assumedFromCatalog": False,
            "reviewReasons": ["разделено на несколько карточек"],
        }
        for size, price, orig in zip(sizes, prices, origs)
    ]


@safe_item_parser
def parse_item_line(line: str, header_discount=None, default_discount=DEFAULT_DISCOUNT_PCT, partner=None, store=None):
    raw = preprocess_line(line, partner=partner).rstrip(".")
    percent_price = re.match(
        r"^(?P<name>.+?)\s+(?P<orig>\d+)\s*-?\s*(?P<pct>\d{1,2})\s*%\s*=\s*(?P<price>\d[\d\s\u00a0]*)$",
        raw or "",
    )
    if percent_price:
        digits = lambda value: int(re.sub(r"\D", "", value))
        return [{
            "name": percent_price.group("name").strip(" -—"),
            "price": digits(percent_price.group("price")),
            "originalPrice": digits(percent_price.group("orig")),
            "qty": default_quantity_for_partner(store, digits(percent_price.group("price"))),
            "qtyUnit": None,
            "size": None,
            "assumedDiscount": False,
            "assumedFromCatalog": False,
            "reviewReasons": [],
        }]
    if not raw or "%" in raw:
        return []

    # Conversational messages such as "Бокс поменялся" must not be turned into
    # a failed product or trigger an unnecessary WhatsApp reply.
    if "бокс" in normalize(raw) and not re.search(r"(?:₸|тг|тенге|вместо)", raw, re.IGNORECASE):
        return []

    quantity_price = re.match(r"^(?P<name>.+?)\s+(?P<qty>\d{1,2})/(?P<price>\d{2,})$", raw)
    if quantity_price:
        source_price = int(quantity_price.group("price"))
        is_coffi = partner == "coffi"
        price = round(source_price * (1 - default_discount / 100)) if is_coffi else source_price
        return [{
            "name": quantity_price.group("name").strip(),
            "price": price,
            "originalPrice": source_price if is_coffi else round(price / (1 - default_discount / 100)),
            "qty": int(quantity_price.group("qty")),
            "qtyUnit": "шт",
            "size": None,
            "assumedDiscount": True,
            "assumedFromCatalog": False,
            "trustedQuantityPriceFormat": True,
            "reviewReasons": [],
        }]

    slash_variants = parse_slash_variants(raw)
    if slash_variants:
        return slash_variants

    review_reasons = []
    if re.search(r"\bвместо\b\s*\d", raw):
        before, after = raw.split("вместо", 1)
        after = after.strip()
        orig_match = re.search(r"\b\d+\b", after)
        if not orig_match:
            return [{"rawLine": line, "error": "не нашли originalPrice после 'вместо'", "reviewReasons": ["не распознан формат строки"]}]
        orig = int(orig_match.group(0))
        after_tail = after[orig_match.end():]

        before, qty_before, unit_before = extract_quantity(before)
        after_tail, qty_after, unit_after = extract_quantity(after_tail)
        # Pâté also sends quantities as a trailing dash suffix:
        # "660 вместо 1100 - 7". Preprocessing removes the dash, leaving
        # a single number immediately after the original price.
        if qty_after is None:
            dash_quantity = re.fullmatch(r"\s*(\d{1,2})\s*", after_tail)
            if dash_quantity:
                qty_after = int(dash_quantity.group(1))
                after_tail = ""
        qty = qty_after or qty_before or 1
        qty_unit = unit_after or unit_before

        numbers = list(re.finditer(r"\b\d+\b", before))
        if not numbers:
            return [{"rawLine": line, "error": "не нашли price перед 'вместо'", "reviewReasons": ["не распознан формат строки"]}]
        price_match = numbers[-1]
        price = int(price_match.group(0))
        name = (before[:price_match.start()] + " " + before[price_match.end():]).strip()
        if not name:
            return [{"rawLine": line, "error": "не нашли название товара", "reviewReasons": ["не распознан формат строки"]}]
        return [{
            "name": name,
            "price": price,
            "originalPrice": orig,
            "qty": qty,
            "qtyUnit": qty_unit,
            "size": extract_size(name),
            "assumedDiscount": False,
            "assumedFromCatalog": False,
            "reviewReasons": review_reasons,
        }]

    text, qty, qty_unit = extract_quantity(raw)
    numbers = list(re.finditer(r"\b\d+\b", text))
    if numbers:
        last = numbers[-1]
        value = int(last.group(0))
        name_without_number = (text[:last.start()] + " " + text[last.end():]).strip()
        if value <= 50 and header_discount is not None:
            qty = qty or value
            return [{
                "name": name_without_number,
                "price": None,
                "originalPrice": None,
                "qty": qty or 1,
                "qtyUnit": qty_unit,
                "size": extract_size(name_without_number),
                "assumedDiscount": False,
                "assumedFromCatalog": True,
                "reviewReasons": [],
            }]
        if value < 100:
            # Chat replies like "1 человек заберет?" end with a small number, not a price.
            return []
        price = value
        orig = round(price / (1 - default_discount / 100))
        return [{
            "name": name_without_number,
            "price": price,
            "originalPrice": orig,
            "qty": qty or default_quantity_for_partner(store, price),
            "qtyUnit": qty_unit,
            "size": extract_size(name_without_number),
            "assumedDiscount": True,
            "assumedFromCatalog": False,
            "reviewReasons": [] if partner_key(store) in PARTNER_DEFAULT_DISCOUNTS else ["нет 'вместо', скидка посчитана по умолчанию"],
        }]

    if header_discount is None:
        # "Оки", "Да", "Версаль стоп", "Нет в наличии" — chat replies, not products.
        # Without any price they cannot become a card, and replying "на проверке" only adds noise.
        if not re.search(r"\d", raw):
            return []
        return [{"rawLine": line, "error": "нет цены и процента в заголовке", "reviewReasons": ["нет цены"]}]

    return [{
        "name": text,
        "price": None,
        "originalPrice": None,
        "qty": qty or 1,
        "qtyUnit": qty_unit,
        "size": extract_size(text),
        "assumedDiscount": False,
        "assumedFromCatalog": True,
        "reviewReasons": [],
    }]


def extract_size(name_raw: str):
    tokens = normalize(name_raw).split()
    for t in tokens:
        if t in SIZE_SYNONYMS:
            return SIZE_SYNONYMS[t]
    return None


def find_size_data(match, size=None, original_price=None, qty_unit=None):
    if not match:
        return None, None
    sizes = match.get("sizes", {})
    if not sizes:
        return None, None

    aliases = []
    if size:
        aliases.append(size)
        if size == "большой":
            aliases.extend(["большая", "макси"])
        if size == "средний":
            aliases.append("половина")
    if qty_unit == "пор":
        aliases.append("порция")

    for candidate in aliases:
        if candidate in sizes:
            return candidate, sizes[candidate]

    if original_price is not None:
        for label, data in sizes.items():
            if data.get("price") == original_price:
                return label, data

    if len(sizes) == 1:
        label, data = next(iter(sizes.items()))
        return label, data

    return None, None


def partner_key(store):
    value = normalize(store or "")
    if "coffi" in value or "бокейхан" in value:
        return "coffi"
    if "royalty" in value or any(
        token in value for token in (
            "республика", "жаннур", "абая", "сембинов", "аружан", "сыганак", "жиенкулов"
        )
    ):
        return "royalty"
    if "тортикипироги" in value or "tortikipirogi" in value or "тортики пироги" in value:
        return "tortikipirogi"
    if "social hub" in value or "соц хаб" in value:
        return "social_hub"
    if "kahve" in value or "кахве" in value:
        return "kahve"
    if "summer" in value or "саммер" in value:
        return "summer"
    if "afs10" in value or "афс 10" in value or "асфендияров" in value or "global coffee" in value:
        return "afs10"
    # Root catalog images belong only to positively identified Pâté stores.
    # Unknown stores also resolve to None and must never gain this exception.
    pate_branch = re.sub(r"^(?:пате|pate|pâté)\s+|\s+(?:пате|pate|pâté)$", "", value)
    if value in STORE_IDS or value in {"пате", "pate", "pâté"} or pate_branch in STORE_IDS:
        return "pate"
    if value == "libre":
        return "libre"
    for key, venue in read_manifest(IMAGES_DIR).get("venues", {}).items():
        if key != "unassigned" and value == normalize(venue.get("label", "")):
            return key

    return None


def partner_default_discount(store, raw_text=""):
    partner = partner_key(store)
    if partner == "coffi" and "сегодняшн" in normalize(raw_text):
        return 50
    return PARTNER_DEFAULT_DISCOUNTS.get(partner, DEFAULT_DISCOUNT_PCT)


def default_quantity_for_partner(store, price):
    """Quantities explicitly supplied by a partner always take precedence."""
    if partner_key(store) != "tortikipirogi":
        return 1
    if price > 5000:
        return 1
    if price >= 2000:
        return 3
    return 5


def _legacy_partner_key(store):
    value = normalize(store or "")
    if "coffi" in value or "бокейхан" in value:
        return "coffi"
    if "royalty" in value or any(
        token in value for token in (
            "республика", "жаннур", "абая", "сембинов", "аружан", "сыганак", "жиенкулов"
        )
    ):
        return "royalty"
    if "тортикипироги" in value or "tortikipirogi" in value or "тортики пироги" in value:
        return "tortikipirogi"
    if "social hub" in value or "соц хаб" in value:
        return "social_hub"
    if "kahve" in value or "кахве" in value:
        return "kahve"
    if "summer" in value or "саммер" in value:
        return "summer"
    if "afs10" in value or "афс 10" in value or "асфендияров" in value or "global coffee" in value:
        return "afs10"
    return None


def _find_legacy_partner_image(name, store, prefer_store=False):
    partner = _legacy_partner_key(store)
    image_dir = IMAGES_DIR / partner if partner else None
    if not image_dir or not image_dir.exists():
        return None

    files = [path for path in image_dir.rglob("*")
             if path.is_file() and path.relative_to(IMAGES_DIR).as_posix() in LEGACY_IMAGE_PATHS]
    if not files:
        return None

    target = store if prefer_store else name
    if prefer_store and "абая" in normalize(store or ""):
        target = "жаннур"
    target_tokens = tokenset(target or "")
    best_path, best_score = None, 0.0
    for path in files:
        stem = normalize(path.stem)
        stem_tokens = tokenset(stem)
        if not stem_tokens:
            continue
        overlap = len(target_tokens & stem_tokens) / len(target_tokens | stem_tokens) if target_tokens else 0
        ratio = SequenceMatcher(None, normalize(target or ""), stem).ratio()
        score = max(overlap, ratio)
        if score > best_score:
            best_path, best_score = path, score

    if best_path and best_score >= 0.52:
        return str(best_path.relative_to(IMAGES_DIR))

    if partner in {"tortikipirogi", "afs10"}:
        # Partner media is a small common image pool. Pick predictably by item name
        # so the same card does not change its image every time it is processed.
        return str(files[sum(map(ord, normalize(name or store or ""))) % len(files)].relative_to(IMAGES_DIR))

    fallback_words = ("витрина", "республика") if partner == "royalty" else ("витрина", "кофи")
    fallback = next(
        (path for path in files if any(word in normalize(path.stem) for word in fallback_words)),
        None,
    )
    return str(fallback.relative_to(IMAGES_DIR)) if fallback else None



def find_partner_image(name, store, prefer_store=False):
    partner = photo_venue_for_store(store, partner_key(store))
    named = select_product_image(apply_name_replacements(name), partner, IMAGES_DIR)
    if named:
        return named
    named = select_legacy_named_image(name, _legacy_partner_key(store), IMAGES_DIR)
    if named:
        return named
    # Prefer the exact branch before a venue-wide general photograph.
    approved = select_general_image(partner, IMAGES_DIR, store=store, store_specific=True)
    if approved:
        return approved
    if partner == "royalty":
        branches = {"zhannur": "жаннур", "respublika": "республика", "aruzhan": "аружан",
                    "sembinova": "сембинова", "zhienkulova": "шары жиенкулова"}
        filename = branches.get(royalty_branch_key(store))
        path = f"royalty/{filename}.jpg" if filename else None
        if path and safe_image(IMAGES_DIR, path, "royalty"):
            return path
    royalty = partner == "royalty"
    brand_only = normalize(store or "") in {"royalty", "royalty coffee", "роялти"}
    if royalty and not brand_only:
        return None
    approved = select_general_image(partner, IMAGES_DIR, store=store, store_specific=False)
    if approved:
        return approved
    if royalty:
        return None
    for branch_specific in (True, False):
        legacy = _find_legacy_partner_image(name, store, prefer_store=branch_specific)
        if legacy and is_legacy_general(legacy):
            return legacy
    return None


def build_bundle_card(store, number, title, components, total, category_name=None, expiry_days=DEFAULT_EXPIRY_DAYS, discount_pct=None):
    discount_pct = discount_pct if discount_pct is not None else partner_default_discount(store)
    original_price = round(total / (1 - discount_pct / 100))
    expiry = (datetime.date.today() + datetime.timedelta(days=expiry_days)).isoformat() + "T21:00:00"
    image = find_partner_image(title, store, prefer_store=True)
    clean_title = re.sub(r"[^\w\s&-]", "", title or "", flags=re.UNICODE).strip()
    clean_components = [re.sub(r"^[^\w]+", "", item).strip() for item in components]
    box_name = f"Бокс №{number}" + (f" — {clean_title}" if clean_title else "")
    return {
        "storeName": store,
        "storeId": STORE_IDS.get(normalize(store)),
        "rawLine_name": box_name,
        "matchedCanonical": None,
        "matchScore": 1.0,
        "sizeDetected": None,
        "name": box_name,
        "description": "Состав: " + "; ".join(clean_components),
        "price": total,
        "originalPrice": original_price,
        "discountPercentage": discount_pct,
        "assumedDiscount": True,
        "assumedFromCatalog": False,
        "stockQuantity": 1,
        "categoryName": category_name or PARTNER_CATEGORY.get(partner_key(store), CATEGORY_NAME),
        "images": [image] if image else [],
        **photo_review_fields(image),
        "expiryDate": expiry,
        "status": STATUS,
        "reviewReasons": [],
        "needsReview": False,
    }


def parse_bundle_lines(store, lines, category_name=None, expiry_days=DEFAULT_EXPIRY_DAYS, discount_pct=None):
    cards = []
    consumed = set()
    inline_price_re = re.compile(
        r"(?:бокс\s*№?\s*(?P<number>\d+)|(?P<number_first>\d+)\s*бокс)\s*[—–-]\s*(?P<price>\d[\d\s]*)\s*(?:₸|тг|т)?\s*$",
        re.IGNORECASE,
    )
    header_re = re.compile(
        r"(?:бокс\s*№?\s*(?P<number>\d+)|(?P<number_first>\d+)\s*бокс)\s*[—–-]\s*(?P<title>.+)$",
        re.IGNORECASE,
    )
    total_re = re.compile(r"итого\s*:\s*(\d+)", re.IGNORECASE)
    index = 0
    while index < len(lines):
        inline_header = inline_price_re.search(lines[index])
        header = header_re.search(lines[index])
        if not header:
            index += 1
            continue
        start = index
        number = header.group("number") or header.group("number_first")
        title = "" if inline_header else header.group("title")
        total = int(re.sub(r"\s+", "", inline_header.group("price"))) if inline_header else None
        components = []
        index += 1
        while index < len(lines):
            total_match = total_re.search(lines[index])
            if total_match:
                total = int(total_match.group(1))
                index += 1
                break
            if inline_price_re.search(lines[index]) or header_re.search(lines[index]):
                break
            components.append(lines[index])
            index += 1
        if total is not None:
            consumed.update(range(start, index))
            cards.append(build_bundle_card(
                store, number, title, components, total, category_name, expiry_days, discount_pct
            ))
    return cards, consumed


def match_words(value):
    """Words that identify a product: no sizes, units, prepositions or weights like 300гр."""
    words = normalize(apply_name_replacements(value or "")).split()
    return [distinct_root(w) for w in words
            if w not in SIZE_SYNONYMS and w not in MATCH_NOISE and not re.search(r"\d", w)]


def distinct_root(word):
    """Words that share a beginning but are different products: пирог / пирожок / пирожное."""
    if word.startswith("пирожн"):
        return "#пирожное"
    if word.startswith("пирож"):
        return "#пирожок"
    if word.startswith("пирог"):
        return "#пирог"
    return word


def word_eq(a, b):
    """Same word up to its ending or a small typo: клубника/клубничный, маком/маковый, фисташкам/фисташка."""
    if a == b:
        return True
    if a.startswith("#") or b.startswith("#"):
        return False
    prefix = 0
    for x, y in zip(a, b):
        if x != y:
            break
        prefix += 1
    if prefix >= 4 and min(len(a), len(b)) >= 4:
        return True
    return min(len(a), len(b)) >= 5 and SequenceMatcher(None, a, b).ratio() >= 0.8


def covers(words, other):
    return all(any(word_eq(w, o) for o in other) for w in words)


def is_pate_store(store):
    value = normalize(store or "")
    if partner_key(store) == "pate" or pate_branch(store or ""):
        return True
    tokens = set(value.split())
    return bool(tokens & {"пате", "pate", "ишим", "достык", "бухар", "калдаякова", "туран", "толе"}) \
        and partner_key(store) in (None, "pate")


def item_active(item):
    return item.get("active", True) is not False


def pate_exact_match(name, catalog, original_price=None, desired_size=None):
    """Deterministic Pâté matching: the same words always give the same product.

    Level 2 — the same words as a catalog name or alias (up to endings and typos);
    level 1 — all written words are in a longer catalog name ("черника" -> "Синнабон черничный").
    Several candidates are told apart by the original price; if that does not decide, None:
    the card is then published under the partner's own wording rather than guessed.
    """
    query = match_words(name)
    if not query:
        return None
    best_level, found, exact, anywhere = 0, [], {}, []
    for item in catalog:
        if not item_active(item):
            continue
        venues = set(item.get("venues", []))
        if venues and "pate" not in venues:
            continue
        level, same = 0, 0
        for label in [item["canonical"], *item.get("aliases", [])]:
            words = match_words(label)
            if not words or not covers(query, words):
                continue
            level = max(level, 2 if covers(words, query) else 1)
            same = max(same, sum(1 for w in query if w in words))
        if level > best_level:
            best_level, found = level, [item]
        elif level and level == best_level:
            found.append(item)
        if level:
            anywhere.append(item)
        exact[id(item)] = same
    # "фисташка малина порция": the closest name has no portion size, a longer one does.
    if desired_size and found and not any(item_has_size(item, desired_size) for item in found):
        sized = [item for item in anywhere if item_has_size(item, desired_size)]
        if sized:
            found = sized
    # Several candidates: the original price decides, then the written size, then exact spelling.
    for keep in (
        lambda item: original_price is not None and size_price_match(item, original_price),
        lambda item: bool(desired_size) and item_has_size(item, desired_size),
    ):
        if len(found) > 1 and any(keep(item) for item in found):
            found = [item for item in found if keep(item)]
    if len(found) > 1:
        top = max(exact[id(item)] for item in found)
        found = [item for item in found if exact[id(item)] == top]
    return found[0] if len(found) == 1 else None


def pate_product_name_matches(name, match, catalog):
    # A price/size match alone cannot distinguish two different pastries.
    def words(value):
        tokens = normalize(apply_name_replacements(value)).split()
        return {t for t in tokens if t not in SIZE_SYNONYMS and t not in {"пор", "порция", "шт", "с"}}

    query = words(name)
    if not query:
        return False
    candidates = []
    for item in catalog:
        if item.get("venues") and "pate" not in item["venues"]:
            continue
        labels = [words(label) for label in [item["canonical"], *item.get("aliases", [])]]
        if query in labels:
            candidates.append((2, item))
        elif any(query <= label for label in labels):
            candidates.append((1, item))
    best = max((score for score, _ in candidates), default=0)
    winners = [item for score, item in candidates if score == best]
    return len(winners) == 1 and winners[0] is match


def build_card(store, parsed, catalog, header_discount=None, block_reasons=None, expiry_days=DEFAULT_EXPIRY_DAYS, category_name=None, default_discount=DEFAULT_DISCOUNT_PCT):
    block_reasons = block_reasons or []
    name_raw = parsed["name"]
    qty = parsed.get("qty", 1)
    orig = parsed.get("originalPrice")
    price = parsed.get("price")
    size = parsed.get("size") or extract_size(name_raw)
    desired_size = size or ("порция" if parsed.get("qtyUnit") == "пор" else None)
    if partner_key(store) in NON_CATALOG_PARTNERS:
        catalog = []
    branch = pate_branch(store)
    pate = is_pate_store(store)
    if pate:
        # Fuzzy scores made Pâté cards random (Марсель мини published, макси "ambiguous").
        match = pate_exact_match(name_raw, catalog, orig, desired_size)
        score, ranked = (1.0 if match else 0.0), []
    else:
        match, score, ranked = best_match(name_raw, catalog, original_price=orig, desired_size=desired_size, store=store)
    uncertain_product = False
    size_label, size_data = find_size_data(match, size, orig, parsed.get("qtyUnit"))
    catalog_confirmed = bool(match and size_data and orig is not None and size_data.get("price") == orig)
    if pate and match and size_data is None and len(match.get("sizes", {})) > 1:
        # The product is known but not its size: publish the partner's wording instead of guessing.
        match, size_label = None, None

    # A weak fuzzy match must never silently replace a new partner product.
    # Keep the original title and publish it as a generic card when price data is complete.
    if match and score < 0.75 and not catalog_confirmed:
        match, size_label, size_data = None, None, None

    review_reasons = list(dict.fromkeys(block_reasons + parsed.get("reviewReasons", [])))
    if partner_key(store) in MANUAL_REVIEW_PARTNERS:
        review_reasons.append("новый источник: требуется проверка перед публикацией")
    if uncertain_product:
        review_reasons.append("проверить название и фото товара")
    if parsed.get("assumedFromCatalog"):
        if match and size_data and header_discount is not None:
            orig = size_data["price"]
            price = round(orig * (1 - header_discount / 100))
            review_reasons.append("цена взята из каталога")
        else:
            review_reasons.append("не удалось взять цену из каталога")

    discount = round((1 - price / orig) * 100) if price is not None and orig else 0
    expiry = (
        datetime.date.today() + datetime.timedelta(days=expiry_days)
    ).isoformat() + "T21:00:00"

    image = None
    description = ""
    if match:
        image = size_data.get("image") if size_data else match.get("image")
        description = match.get("description", "")
        detail = size_data.get("detail") if size_data else None
        if detail:
            description = (description + " " + detail).strip()

    explicit_price_without_catalog = (
        match is None
        and price is not None
        and orig is not None
        and (
            not parsed.get("assumedDiscount")
            or parsed.get("trustedQuantityPriceFormat")
            or partner_key(store) in PARTNER_DEFAULT_DISCOUNTS
        )
    )
    if match is None and not explicit_price_without_catalog:
        review_reasons.append("нет товара в каталоге")
    if match and match.get("sizes") and size_data is None and not catalog_confirmed:
        review_reasons.append("не выбран размер")
    if (
        match is not None
        and ranked
        and len(ranked) > 1
        and ranked[0][0] - ranked[1][0] < 0.04
        and not catalog_confirmed
        and not parsed.get("trustedQuantityPriceFormat")
    ):
        review_reasons.append("неоднозначный матч")
    if price is None or orig is None:
        review_reasons.append("нет цены")
    elif orig < price:
        review_reasons.append("исходная цена меньше цены со скидкой")
    elif (
        parsed.get("assumedDiscount")
        and not catalog_confirmed
        and not parsed.get("trustedQuantityPriceFormat")
        and partner_key(store) not in PARTNER_DEFAULT_DISCOUNTS
    ):
        review_reasons.append("нет 'вместо', скидка посчитана по умолчанию")
    elif parsed.get("assumedDiscount") and catalog_confirmed:
        review_reasons = [reason for reason in review_reasons if reason != "нет 'вместо', скидка посчитана по умолчанию"]

    review_reasons = list(dict.fromkeys(review_reasons))

    # Preserve trusted legacy catalog photo behavior, including old aliases,
    # fuzzy matches and weight sizes. Exact-name authorization applies only
    # to newly introduced archive mappings.
    photo_name = " ".join(t for t in normalize(apply_name_replacements(name_raw)).split()
                          if t not in SIZE_SYNONYMS)
    explicit_names = [match["canonical"], *match.get("aliases", [])] if match else []
    if image not in LEGACY_IMAGE_PATHS and name_key(photo_name) not in {name_key(apply_name_replacements(n)) for n in explicit_names}:
        image = None
    legacy_preferred = image if image in LEGACY_IMAGE_PATHS and safe_image(IMAGES_DIR, image) else None
    resolved_image = legacy_preferred if legacy_preferred and not is_legacy_general(legacy_preferred) else None
    photo_venue = "pate" if pate else photo_venue_for_store(store, partner_key(store))
    if not resolved_image:
        resolved_image = select_product_image(
            apply_name_replacements(name_raw), photo_venue, IMAGES_DIR,
            preferred=None if legacy_preferred else image,
        )
    if not resolved_image and match:
        # "синнабон с маком" is matched to "Синнабон маковый": its photo is registered under the catalog name.
        resolved_image = select_product_image(match["canonical"], photo_venue, IMAGES_DIR)
    if not resolved_image:
        resolved_image = select_legacy_named_image(name_raw, _legacy_partner_key(store), IMAGES_DIR)
    if not resolved_image:
        resolved_image = find_partner_image(name_raw, store)
    if branch and uncertain_product:
        resolved_image = None
    if branch and resolved_image and not photo_matches_branch(resolved_image, branch):
        resolved_image = None
        review_reasons.append("проверить фото товара для филиала")
    return {
        "storeName": store,
        "storeId": STORE_IDS.get(normalize(store)),
        "rawLine_name": name_raw,
        "matchedCanonical": match["canonical"] if match else None,
        "matchScore": round(score, 2),
        "sizeDetected": size_label or size,
        "name": display_name(
            (match["canonical"] if match else name_raw)
            + (f" ({size_label or size})" if (size_label or size) and match else "")
        ),
        "description": description,
        "price": price,
        "originalPrice": orig,
        "discountPercentage": discount,
        "assumedDiscount": parsed.get("assumedDiscount", False),
        "assumedFromCatalog": parsed.get("assumedFromCatalog", False),
        "stockQuantity": qty,
        "categoryName": category_name or PARTNER_CATEGORY.get(partner_key(store), CATEGORY_NAME),
        "images": [resolved_image] if resolved_image else [],
        **photo_review_fields(resolved_image),
        "expiryDate": expiry,
        "status": STATUS,
        "reviewReasons": review_reasons,
        "needsReview": bool(
            [r for r in review_reasons if r not in {"цена взята из каталога", "разделено на несколько карточек"}]
        ),
    }


@safe_card_parser
def process(raw_text: str, catalog: list, expiry_days=DEFAULT_EXPIRY_DAYS, default_store=None, default_category=None):
    results = []
    if STATUS_MESSAGE_RE.match(raw_text or ""):
        return results
    for block in parse_lines(raw_text, default_store=default_store):
        store = block["store"]
        header_discount = block.get("discount_pct")
        default_discount = partner_default_discount(store, raw_text)
        block_reasons = block.get("reviewReasons", [])
        bundle_cards, consumed = parse_bundle_lines(
            store,
            block["lines"],
            category_name=default_category,
            expiry_days=expiry_days,
            discount_pct=default_discount,
        )
        results.extend(bundle_cards)
        family = None
        for line_index, line in enumerate(block["lines"]):
            if line_index in consumed:
                continue
            parsed_items = parse_item_line(
                line,
                header_discount,
                default_discount=default_discount,
                partner=partner_key(store),
                store=store,
            )
            if not parsed_items:
                continue
            for parsed in parsed_items:
                if not parsed.get("error") and parsed.get("name"):
                    words = normalize(parsed["name"]).split()
                    if words and words[0] in {"с", "со"} and family:
                        # "Синнабон с маком ..." then "С орехом ..." — the product is still синнабон.
                        parsed["name"] = f"{family} {parsed['name']}"
                    elif len(words) > 2 and words[1] in {"с", "со"}:
                        family = words[0]
                    else:
                        family = None
                if parsed.get("error"):
                    results.append(
                        {
                            "storeName": store,
                            "rawLine": line,
                            "needsReview": True,
                            "reviewReasons": list(dict.fromkeys(block_reasons + parsed.get("reviewReasons", []))),
                            "error": parsed["error"],
                        }
                    )
                    continue
                results.append(
                    build_card(
                        store,
                        parsed,
                        catalog,
                        header_discount,
                        block_reasons,
                        expiry_days,
                        category_name=default_category,
                        default_discount=default_discount,
                    )
                )
    return results


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Использование: python3 parse_daily.py raw_messages.txt catalog.json", file=sys.stderr)
        sys.exit(1)

    raw_path, catalog_path = sys.argv[1], sys.argv[2]
    with open(raw_path, encoding="utf-8") as f:
        raw_text = f.read()
    with open(catalog_path, encoding="utf-8") as f:
        catalog = json.load(f)

    out = process(raw_text, catalog)
    review = [r for r in out if r.get("needsReview")]

    print(json.dumps(out, ensure_ascii=False, indent=2))
    print(f"\n--- ИТОГО: {len(out)} позиций, требуют проверки: {len(review)} ---", file=sys.stderr)
    for r in review:
        label = r.get("rawLine") or r.get("rawLine_name")
        print(f"  [{r.get('storeName')}] {label}  (score={r.get('matchScore')})", file=sys.stderr)
