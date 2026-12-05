# -*- coding: utf-8 -*-
"""Helpers for GREEN-API WhatsApp webhooks."""
import hmac
import fcntl
import json
import threading
import time
import unicodedata
from pathlib import Path
from urllib import error, request


TEXT_MESSAGE_TYPES = {"textMessage", "extendedTextMessage"}
MEDIA_MESSAGE_TYPES = {"imageMessage", "videoMessage", "documentMessage", "audioMessage"}
DEFAULT_ALLOWED_GROUP_NAMES = {
    "royalty foodsave",
    "foodsave pate",
    "coffi foodsave",
    "тортикипироги",
    "social hub главная",
    "kahve foodsave",
    "summer скидки",
    "foodsave afs10",
}


def extract_green_api_message(payload):
    """Return a normalized message dict from a GREEN-API webhook payload.

    The exact nested field differs by WhatsApp message type, so this function is
    deliberately tolerant. Unknown notification types return text=None.
    """
    message_data = payload.get("messageData") or {}
    sender_data = payload.get("senderData") or {}
    type_message = message_data.get("typeMessage")

    text = None
    caption = None
    media = None

    if type_message == "textMessage":
        text = (message_data.get("textMessageData") or {}).get("textMessage")
    elif type_message == "extendedTextMessage":
        extended = message_data.get("extendedTextMessageData") or {}
        text = extended.get("text") or extended.get("description")
    elif type_message in MEDIA_MESSAGE_TYPES:
        media_key = {
            "imageMessage": "imageMessageData",
            "videoMessage": "videoMessageData",
            "documentMessage": "documentMessageData",
            "audioMessage": "audioMessageData",
        }.get(type_message)
        media_data = message_data.get(media_key) or message_data.get("fileMessageData") or {}
        caption = media_data.get("caption")
        text = caption
        media = {
            "type": type_message,
            "downloadUrl": media_data.get("downloadUrl"),
            "fileName": media_data.get("fileName"),
            "mimeType": media_data.get("mimeType"),
            "caption": caption,
        }

    reply_text = quoted_text = None
    if type_message == "quotedMessage":
        # A reply to an earlier message: kept apart from "text", so replies never create products;
        # only the stop handler reads them ("Версаль стоп" as a reply to the partner's list).
        extended = message_data.get("extendedTextMessageData") or {}
        quoted = message_data.get("quotedMessage") or {}
        reply_text = (extended.get("text") or "").strip() or None
        quoted_text = (quoted.get("textMessage") or quoted.get("caption")
                       or (quoted.get("textMessageData") or {}).get("textMessage") or "").strip() or None

    return {
        "typeWebhook": payload.get("typeWebhook"),
        "replyText": reply_text,
        "quotedText": quoted_text,
        "idMessage": payload.get("idMessage"),
        "timestamp": payload.get("timestamp"),
        "chatId": sender_data.get("chatId"),
        "chatName": sender_data.get("chatName"),
        "sender": sender_data.get("sender"),
        "senderName": sender_data.get("senderName"),
        "typeMessage": type_message,
        "text": (text or "").strip() or None,
        "media": media,
        "raw": payload,
    }


def verify_webhook_token(headers, query_params, config):
    expected = ((config.get("green_api") or {}).get("webhook_token") or "").strip()
    if not expected:
        return True

    candidates = [
        headers.get("Authorization", "").replace("Bearer ", "", 1).strip(),
        headers.get("X-Green-Api-Token", "").strip(),
        query_params.get("token", [""])[0].strip(),
        query_params.get("webhookUrlToken", [""])[0].strip(),
    ]
    return any(candidate and hmac.compare_digest(expected, candidate) for candidate in candidates)


def normalize_group_name(value):
    decomposed = unicodedata.normalize("NFKD", (value or "").strip().lower())
    without_diacritics = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(without_diacritics.split())


def compact_group_name(value):
    return "".join(char for char in normalize_group_name(value) if char.isalnum())


def phone_digits(value):
    return "".join(char for char in str(value or "") if char.isdigit()).lstrip("8")


def allowed_group_names(config):
    green_cfg = config.get("green_api") or {}
    names = green_cfg.get("allowed_group_names")
    if not names:
        names = sorted(DEFAULT_ALLOWED_GROUP_NAMES)
    return {normalize_group_name(name) for name in names if normalize_group_name(name)}


def allowed_group_compact_names(config):
    """Allow harmless punctuation and whitespace changes in group titles."""
    green_cfg = config.get("green_api") or {}
    names = green_cfg.get("allowed_group_names") or sorted(DEFAULT_ALLOWED_GROUP_NAMES)
    defaults = green_cfg.get("group_defaults") or {}
    for configured_name, group_defaults in defaults.items():
        names.append(configured_name)
        names.extend((group_defaults or {}).get("aliases") or [])
    return {compact_group_name(name) for name in names if compact_group_name(name)}


def allowed_group_chat_ids(config):
    green_cfg = config.get("green_api") or {}
    return {str(chat_id).strip() for chat_id in green_cfg.get("allowed_group_chat_ids", []) if str(chat_id).strip()}


def group_defaults_for_message(config, chat_name, chat_id=None, sender=None):
    """Resolve source settings without letting a contact match override a group.

    A sender phone number is shared by many groups, so it is only a valid
    routing key for direct chats. Group chat IDs are immutable and therefore
    always take precedence over a mutable display name or a sender number.
    """
    green_cfg = config.get("green_api") or {}
    defaults = green_cfg.get("group_defaults") or {}
    normalized_chat_name = normalize_group_name(chat_name)
    compact_chat_name = compact_group_name(chat_name)

    # Prefer a configured WhatsApp group ID. This is the only unambiguous
    # routing mode for group messages.
    if chat_id:
        for group_defaults in defaults.values():
            configured_defaults = group_defaults or {}
            if str(configured_defaults.get("chat_id") or "").strip() == str(chat_id).strip():
                return configured_defaults

    # Then use the actual group title and configured aliases. This preserves
    # compatibility while a source is being migrated to a fixed chat ID.
    for configured_name, group_defaults in defaults.items():
        configured_defaults = group_defaults or {}
        configured_names = [configured_name, *(configured_defaults.get("aliases") or [])]
        if any(
            normalize_group_name(name) == normalized_chat_name
            or compact_group_name(name) == compact_chat_name
            for name in configured_names
        ):
            return configured_defaults

    # Phone mappings are for explicitly configured direct chats only. Never
    # use a group's sender phone to choose a store: one manager can post in
    # several partner groups.
    if str(chat_id or "").endswith("@g.us"):
        return {}

    message_contacts = {phone_digits(chat_id), phone_digits(sender)} - {""}
    for group_defaults in defaults.values():
        configured_defaults = group_defaults or {}
        configured_contacts = {
            phone_digits(value) for value in configured_defaults.get("phone_numbers", [])
        } - {""}
        if message_contacts & configured_contacts:
            return configured_defaults
    return {}


def is_allowed_group_message(message, config):
    if message.get("typeWebhook") != "incomingMessageReceived":
        return False, f"ignored webhook type: {message.get('typeWebhook')}"

    chat_id = message.get("chatId") or ""
    chat_name = normalize_group_name(message.get("chatName"))
    green_cfg = config.get("green_api") or {}
    allowed_contacts = {
        phone_digits(value) for value in green_cfg.get("allowed_contact_numbers", [])
    } - {""}
    message_contacts = {phone_digits(chat_id), phone_digits(message.get("sender"))} - {""}
    if not chat_id.endswith("@g.us"):
        if message_contacts & allowed_contacts:
            return True, "direct contact allowed"
        return False, "not an allowed group or direct contact"

    chat_ids = allowed_group_chat_ids(config)
    if chat_id in chat_ids:
        return True, "chatId allowed"

    # Legacy sources can be migrated one at a time. Only entries without a
    # chat_id retain the title fallback; an entry with a configured ID can
    # never be impersonated by creating a group with the same display name.
    defaults = green_cfg.get("group_defaults") or {}
    legacy_names = []
    for configured_name, values in defaults.items():
        values = values or {}
        if not values.get("chat_id"):
            legacy_names.extend([configured_name, *(values.get("aliases") or [])])
    names = {normalize_group_name(name) for name in legacy_names if normalize_group_name(name)}
    if chat_name and (chat_name in names or compact_group_name(chat_name) in allowed_group_compact_names(config)):
        matching_source = group_defaults_for_message(config, message.get("chatName"), chat_id, message.get("sender"))
        if not matching_source.get("chat_id"):
            return True, "legacy chatName allowed"

    return False, f"group chatId is not allowed: {message.get('chatName') or chat_id}"


def green_api_send_config(config):
    green_cfg = config.get("green_api") or {}
    api_url = (green_cfg.get("api_url") or "https://api.green-api.com").rstrip("/")
    id_instance = str(green_cfg.get("id_instance") or "").strip()
    api_token = str(green_cfg.get("api_token_instance") or "").strip()
    return api_url, id_instance, api_token


def can_send_green_api_message(config):
    _, id_instance, api_token = green_api_send_config(config)
    return bool(id_instance and api_token)


def send_green_api_message(config, chat_id, message):
    api_url, id_instance, api_token = green_api_send_config(config)
    if not id_instance or not api_token:
        return {"sent": False, "reason": "green_api credentials are not configured"}
    if not chat_id:
        return {"sent": False, "reason": "chatId is empty"}

    url = f"{api_url}/waInstance{id_instance}/sendMessage/{api_token}"
    body = json.dumps({"chatId": chat_id, "message": message}, ensure_ascii=False).encode("utf-8")
    req = request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with request.urlopen(req, timeout=15) as response:
            raw = response.read().decode("utf-8")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                payload = {"raw": raw}
            return {"sent": True, "status": response.status, "response": payload}
    except error.HTTPError as exc:
        return {"sent": False, "status": exc.code, "error": exc.read().decode("utf-8", errors="replace")}
    except OSError as exc:
        return {"sent": False, "error": str(exc)}


def build_publication_reply(parse_summary, upload_report, auto_upload):
    parse_summary = parse_summary or {}
    upload_summary = (upload_report or {}).get("summary") or {}
    review = parse_summary.get("review", 0)
    if not auto_upload:
        return (
            "✅ Сообщение разобрано в тестовом режиме.\n"
            f"Найдено боксов: {parse_summary.get('total', 0)}\n"
            f"Готово к публикации: {parse_summary.get('ok', 0)}\n"
            f"На проверку: {parse_summary.get('review', 0)}"
        )

    ok = upload_summary.get("ok", 0)
    failed = upload_summary.get("failed", 0)
    report = (upload_report or {}).get("report", [])
    # A list sent twice must not look like work left: those cards already exist in CRM.
    already = sum(1 for item in report if item.get("result") == "skipped" and str(item.get("reason") or "").startswith(
        ("Такая карточка уже опубликована", "Публикация уже начата", "дублирующаяся карточка")))
    skipped = upload_summary.get("skipped", 0) - already
    total = parse_summary.get("total", upload_summary.get("total", 0))
    unparsed = max(0, total - upload_summary.get("total", 0))
    lines = [
        "✅ Боксы обработаны.",
        f"Опубликовано: {ok} из {total}" if total else "Автопубликация не требуется.",
    ]
    if review:
        lines.append(f"На ручной проверке: {review}")
    if already:
        lines.append(f"Уже были опубликованы раньше: {already}")
    if skipped:
        skipped_names = [
            str(item.get("name") or "без названия")
            for item in report
            if item.get("result") == "skipped" and not str(item.get("reason") or "").startswith(
                ("Такая карточка уже опубликована", "Публикация уже начата", "дублирующаяся карточка"))
        ]
        lines.append(f"Осталось проверить: {skipped}")
        if skipped_names:
            lines.append("На проверке: " + "; ".join(skipped_names[:5]))
    if failed:
        failed_names = [
            str(item.get("name") or "без названия")
            for item in (upload_report or {}).get("report", [])
            if item.get("result") in {"failed", "error"}
        ]
        lines.append(f"Не опубликовано: {failed}")
        if failed_names:
            lines.append("Ошибка: " + "; ".join(failed_names[:5]))
    if unparsed:
        lines.append(f"Не удалось разобрать: {unparsed}")
    if total and ok + already == total and not review:
        lines.append("Все боксы опубликованы.")
    return "\n".join(lines)


class WebhookStore:
    _claims = set()
    _claims_lock = threading.Lock()

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def seen(self, id_message):
        if not id_message:
            return False
        needle = json.dumps(id_message, ensure_ascii=False)
        try:
            with self.path.open(encoding="utf-8") as f:
                fcntl.flock(f, fcntl.LOCK_SH)
                for line in f:
                    if needle not in line:
                        continue
                    event = json.loads(line)
                    result = event.get("result") or {}
                    message = event.get("message") or {}
                    if message.get("idMessage") == id_message and result.get("ok") and not result.get("ignored"):
                        return True
        except FileNotFoundError:
            return False
        return False

    def claim(self, id_message):
        """Atomically claim an incoming message for processing in this server."""
        if not id_message:
            return True
        with self._claims_lock:
            if id_message in self._claims or self.seen(id_message):
                return False
            self._claims.add(id_message)
            return True

    def release(self, id_message):
        if id_message:
            with self._claims_lock:
                self._claims.discard(id_message)

    def append(self, event):
        record = {"receivedAt": int(time.time()), **event}
        with self.path.open("a", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()


class PublicationStore:
    """Persistent idempotency store for cards published from WhatsApp.

    Green API can deliver the same publication as a new WhatsApp message ID.
    The CRM has no idempotency-key endpoint, so keep a stable card fingerprint
    after a successful create and claim it while an upload is in progress.
    """
    _claims = set()
    _claims_lock = threading.Lock()

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def seen(self, fingerprint):
        if not self.path.exists():
            return False
        try:
            with self.path.open(encoding="utf-8") as f:
                return any(json.loads(line).get("fingerprint") == fingerprint for line in f if line.strip())
        except (OSError, json.JSONDecodeError):
            return False

    def claim(self, fingerprint):
        with self._claims_lock:
            if fingerprint in self._claims or self.seen(fingerprint):
                return False
            self._claims.add(fingerprint)
            return True

    def release(self, fingerprint):
        with self._claims_lock:
            self._claims.discard(fingerprint)

    def complete(self, fingerprint, message_id=None, product_id=None):
        record = {
            "publishedAt": int(time.time()),
            "fingerprint": fingerprint,
            "messageId": message_id,
            "productId": product_id,
        }
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.release(fingerprint)


def branch_from_sender(parsed_store, configured_store, sender_name):
    """Royalty baristas often skip the branch header; their WhatsApp name says the branch
    ("Syganak 3", "Royal, Республика 45", "Жаннур. Абая 48"). Use it only when the message
    itself named no branch, and only when the name points to exactly one branch."""
    from photo_library import royalty_branch_key
    parsed = (parsed_store or "").strip().casefold()
    configured = (configured_store or "").strip().casefold()
    if configured not in {"royalty", "royalty coffee"} or parsed not in {"", configured}:
        return None
    return sender_name.strip() if royalty_branch_key(sender_name or "") else None


def card_fingerprint(card):
    """Return a stable signature for one CRM product, excluding parser-only fields."""
    fields = (
        "storeId", "storeName", "categoryId", "categoryName", "name", "description",
        "price", "originalPrice", "discountPercentage", "stockQuantity", "images",
        "expiryDate", "status",
    )
    data = {field: card.get(field) for field in fields}
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def deduplicate_cards(cards):
    """Keep the first of byte-for-byte equivalent product cards in one publication."""
    unique_cards = []
    duplicate_cards = []
    seen = set()
    for card in cards:
        if card.get("error"):
            unique_cards.append(card)
            continue
        fingerprint = card_fingerprint(card)
        if fingerprint in seen:
            duplicate_cards.append(card)
            continue
        seen.add(fingerprint)
        unique_cards.append(card)
    return unique_cards, duplicate_cards
