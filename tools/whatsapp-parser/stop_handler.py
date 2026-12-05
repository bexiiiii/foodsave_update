# -*- coding: utf-8 -*-
"""Partner "стоп" messages -> the matching box is taken off the shelf (stock 0) in CRM.

    "Версаль стоп", "Мерси папа на СТОП 🛑", "дамплинги стоп", "Слойка нету",
    "Тарт вишневый макси и тарт лимонный макси на стоп" (often a reply to the list)

Rules (deliberately strict — a wrong "stop" hides food that is still for sale):
- the store comes from a header in the message, the quoted list, the sender's last list
  today, or the Royalty sender name; never guessed;
- only boxes of that store that the parser itself published and that are still available
  are considered; products of other stores are never touched;
- a name must match exactly one such box (size words decide between мини/макси);
  otherwise nothing changes and the group is told to check by hand;
- stock is set to 0 (PATCH /api/products/{id}/stock): the box shows as sold out/reserved,
  existing bookings stay intact.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from parse_daily import covers, extract_size, match_words, normalize, parse_lines, parse_store_header
from upload_to_crm import resolve_store_id

STOP_MARKER = re.compile(
    r"(?:\bна\s+)?\b(?:стоп(?:е)?|stop|закончил(?:ись|ся|ась)?|законч(?:или|ен[оаы]?)|распродан[оаы]?|"
    r"раскупил[иа]?|нету|нет\s+в\s+наличии|нет)\b[!.🛑\s]*",
    re.IGNORECASE,
)
WEAK_MARKER = re.compile(r"\b(?:нету|нет\s+в\s+наличии|нет)\b", re.IGNORECASE)
CHATTER = {"ой", "а", "ну", "уже", "тоже", "к", "сожалению", "пока", "сегодня", "щас", "сейчас", "у", "нас",
           "больше", "вот", "это", "его", "её", "ее", "их", "тут", "там", "мы", "получается", "значит", "тогда"}
SENTENCE_WORDS = {"я", "мы", "он", "она", "они", "писал", "писала", "писали", "выше", "если", "когда", "что",
                  "можно", "можете", "будет", "было", "оплатила", "оплатил", "ожидаю"}
MAX_NAME_WORDS = 10         # longer lines are conversation ("мы фрикасе уже продали, я выше писал...")
ALL_WORDS = {"все", "всё", "всех", "остальное", "остальные", "только", "кроме", "остался", "осталось", "осталась",
             "позиции"}
STATE_FILE = "last_store_by_sender.json"
STATE_TTL_SECONDS = 18 * 3600


# ---------- text ----------
def stop_names(text: str) -> list[str] | None:
    """Product names a stop message refers to, or None when it is not a stop message.

    An empty list means "a stop message, but no name" (e.g. "Стоп" or "Все стоп")."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines or not any(STOP_MARKER.search(line) for line in lines):
        return None
    if any(re.search(r"\d{3,}", line) for line in lines):
        return None                     # prices inside: this is a list, handled by the list parser
    if any(line.endswith("?") for line in lines):
        return None                     # a question, not a stop
    names = []
    for line in lines:
        if parse_store_header(line):
            continue
        if re.search(r"\d", line) and not re.search(r"бокс\s*№?\s*\d+", line, re.IGNORECASE):
            continue                    # "Скандинавский 1 шт ость" — what is left, not what stops
        if set(normalize(line).split()) & SENTENCE_WORDS:
            return None                 # "мы фрикасе уже продали, я выше писал..." is a conversation
        cleaned = STOP_MARKER.sub(",", line)    # "тарт творожный стоп галета стоп" -> two names
        cleaned = re.sub(r"[\U00010000-\U0010ffff!?.]", " ", cleaned)
        for part in re.split(r",|;|/", cleaned):
            part = " ".join(w for w in part.split() if normalize(w) not in CHATTER)
            if not part:
                continue
            if len(part.split()) > MAX_NAME_WORDS:
                return None             # a sentence, not a stop list
            names.append(part)
    if any(set(normalize(n).split()) & ALL_WORDS for n in names):
        return []                       # "все стоп", "остальное на стопе": too broad to do automatically
    return names


def header_store(text: str | None):
    """The branch named at the top of a message or a quoted list."""
    for line in (text or "").splitlines()[:3]:
        header = parse_store_header(line.strip())
        if header:
            return header[0]
    blocks = parse_lines(text or "")
    return blocks[0]["store"] if blocks else None


# ---------- sender memory ----------
def remember_sender_store(data_dir: Path, sender: str | None, store: str | None, now=None):
    if not sender or not store:
        return
    path = Path(data_dir) / STATE_FILE
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    state[sender] = {"store": store, "at": int(now or time.time())}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def sender_store(data_dir: Path, sender: str | None, now=None):
    if not sender:
        return None
    try:
        state = json.loads((Path(data_dir) / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    entry = state.get(sender) or {}
    if int(now or time.time()) - int(entry.get("at", 0)) > STATE_TTL_SECONDS:
        return None
    return entry.get("store")


# ---------- products ----------
def published_product_ids(journal: Path) -> set[int]:
    from publication import records
    ids = set()
    try:
        with open(journal, encoding="utf-8") as f:
            for line in f:
                for record in records(line):
                    if isinstance(record.get("productId"), int):
                        ids.add(record["productId"])
    except OSError:
        pass
    return ids


def store_products(client, store_id: int) -> list[dict]:
    products, page = [], 0
    while page < 10:
        r = client._request_with_retry("GET", f"/products/store/{int(store_id)}", params={"page": page, "size": 100})
        r.raise_for_status()
        data = r.json()
        products += [p for p in data.get("content") or [] if p.get("storeId") == int(store_id)]
        if data.get("last", True):
            break
        page += 1
    return products


def available(product: dict) -> bool:
    if product.get("canReserve") is False:
        return False
    qty = product.get("availableQuantity", product.get("stockQuantity"))
    return isinstance(qty, int) and qty > 0


def pick(name: str, products: list[dict]):
    """(product, None) when exactly one box matches; (None, reason) otherwise."""
    words = match_words(name)
    if not words:
        return None, "не понял название"
    found = [p for p in products if covers(words, match_words(p.get("name") or ""))]
    box = re.search(r"бокс\s*№?\s*(\d+)", name, re.IGNORECASE)
    if box:       # Royalty boxes differ only by number: "Бокс 3" is "Бокс №3", never "Бокс №13"
        found = [p for p in found if re.search(rf"№\s*{box.group(1)}(?!\d)|бокс\s+{box.group(1)}(?!\d)",
                                               p.get("name") or "", re.IGNORECASE)]
    size = extract_size(name)
    if size and len(found) > 1:
        labels = {"большой": ("большой", "большая", "макси"), "мини": ("мини",), "порция": ("порция", "пор")}[size] \
            if size in ("большой", "мини", "порция") else (size,)
        sized = [p for p in found if any(l in normalize(p.get("name") or "") for l in labels)]
        found = sized or found
    if len(found) == 1:
        return found[0], None
    if not found:
        return None, "нет на витрине этой точки"
    return None, "подходят несколько: " + ", ".join(p.get("name") or "?" for p in found[:4])


def handle_stop(*, text, quoted_text, sender, sender_name, configured_store, client, stores, store_aliases,
                journal: Path, data_dir: Path, dry_run: bool, now=None):
    """Returns None when the message is not a stop message, otherwise a dict with the reply text
    and what was done. Never raises for a business reason: unclear cases become a manual-check reply."""
    from green_api import branch_from_sender
    names = stop_names(text)
    if names is None:
        return None
    weak = not re.search(r"стоп|stop|законч|распрод|раскуп", text or "", re.IGNORECASE)
    store_label = (header_store(text) or header_store(quoted_text) or sender_store(data_dir, sender, now)
                   or branch_from_sender("", configured_store, sender_name))
    if not names:
        if weak:
            return None
        return {"reply": "⚠️ Не понял, что именно на стоп. Снимите позиции вручную в админке.", "done": []}
    if not store_label:
        if weak:
            return None
        return {"reply": "⚠️ Не понял, для какой точки стоп: " + ", ".join(names)
                + ". Напишите точку или ответьте на список. Пока снимите вручную.", "done": []}
    store_id, store_name, score = resolve_store_id(store_label, stores, store_aliases)
    if not store_id or score < 0.5:          # the same threshold the list upload uses
        return {"reply": f"⚠️ Не нашёл точку «{store_label}». Снимите вручную: " + ", ".join(names), "done": []}
    ours = published_product_ids(journal)
    shelf = [p for p in store_products(client, store_id) if p.get("id") in ours and available(p)]
    done, manual = [], []
    queue = list(names)
    while queue:
        name = queue.pop(0)
        product, reason = pick(name, shelf)
        if product is None and re.search(r"\s+и\s+", name):
            # "Испанский чизкейк и синнабоны" — but not "Фрикасе с курицей и грибами", which matched whole.
            queue = [part.strip() for part in re.split(r"\s+и\s+", name) if part.strip()] + queue
            continue
        if product is None:
            manual.append(f"{name} — {reason}")
            continue
        if not dry_run:
            r = client._request_with_retry("PATCH", f"/products/{int(product['id'])}/stock",
                                           params={"stockQuantity": 0})
            if r.status_code not in (200, 204):
                manual.append(f"{name} — CRM ответила {r.status_code}")
                continue
        done.append(product)
        shelf = [p for p in shelf if p is not product]
    if weak and not done:
        return None          # "нет, не получится": ordinary chat, stay silent
    lines = []
    if done:
        prefix = "⛔ Снято с витрины" + (" (тестовый режим, ничего не изменено)" if dry_run else "")
        lines.append(f"{prefix}: " + ", ".join(p.get("name") or "?" for p in done) + f" ({store_name})")
    if manual:
        lines.append("⚠️ Проверьте вручную: " + "; ".join(manual))
    return {"reply": "\n".join(lines), "done": [p.get("id") for p in done], "store": store_name}
