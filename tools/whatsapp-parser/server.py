# -*- coding: utf-8 -*-
"""Local web UI for parsing Pâté WhatsApp messages."""
import json
import mimetypes
import hashlib
import os
import re
import tempfile
import threading
from datetime import datetime
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from zoneinfo import ZoneInfo

from green_api import (
    WebhookStore,
    branch_from_sender,
    build_publication_reply,
    deduplicate_cards,
    extract_green_api_message,
    group_defaults_for_message,
    is_allowed_group_message,
    send_green_api_message,
    verify_webhook_token,
)
from parse_daily import process
from price_safety import price_error
from publication import publish_product
from pate_branches import pate_branch, photo_matches_branch
from upload_to_crm import CrmClient, resolve_store_id
from stop_handler import handle_stop, remember_sender_store, stop_names


ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
CATALOG_PATH = ROOT / "catalog_paste.json"
CONFIG_PATH = Path(os.environ.get("PARSER_CONFIG_PATH", ROOT / "config.json"))
DATA_DIR = ROOT / "data"
WEBHOOK_LOG_PATH = DATA_DIR / "green_api_events.jsonl"
REVIEW_RESOLVED_PATH = DATA_DIR / "manual_review_resolved.json"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
MAX_REQUEST_BYTES = 512 * 1024
CONFIG_LOCK = threading.Lock()


def load_catalog():
    with open(CATALOG_PATH, encoding="utf-8") as f:
        return json.load(f)


def load_config():
    if not CONFIG_PATH.exists():
        raise FileNotFoundError("config.json не найден. Скопируй config.example.json в config.json и впиши CRM-доступы.")
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def save_config(config):
    """Atomically persist parser settings without ever returning its secrets."""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with CONFIG_LOCK:
        fd, temp_name = tempfile.mkstemp(prefix="config.", suffix=".json", dir=CONFIG_PATH.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                json.dump(config, output, ensure_ascii=False, indent=2)
                output.write("\n")
            os.chmod(temp_name, 0o600)
            os.replace(temp_name, CONFIG_PATH)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)


def public_source_config(config):
    green = config.get("green_api") or {}
    defaults = green.get("group_defaults") or {}
    sources = []
    for name, settings in defaults.items():
        settings = settings or {}
        sources.append({
            "name": name,
            "chatId": settings.get("chat_id") or "",
            "aliases": settings.get("aliases") or [],
            "phoneNumbers": settings.get("phone_numbers") or [],
            "store": settings.get("store") or "",
            "storeId": settings.get("store_id"),
            "category": settings.get("category") or "",
            "defaultImages": settings.get("default_images") or [],
            "enabled": settings.get("enabled", True),
        })
    return {"sources": sources}


def clean_source(source):
    name = str(source.get("name") or "").strip()
    if not name or len(name) > 120:
        raise ValueError("source name is required and must be 120 characters or fewer")
    chat_id = str(source.get("chatId") or "").strip()
    if chat_id and not re.fullmatch(r"[0-9A-Za-z._@-]{5,160}", chat_id):
        raise ValueError(f"invalid WhatsApp chatId for {name}")
    store_id = source.get("storeId")
    if store_id not in (None, ""):
        store_id = int(store_id)
        if store_id <= 0:
            raise ValueError(f"invalid storeId for {name}")
    aliases = [str(value).strip() for value in source.get("aliases", []) if str(value).strip()]
    phones = [str(value).strip() for value in source.get("phoneNumbers", []) if str(value).strip()]
    images = [str(value).strip() for value in source.get("defaultImages", []) if str(value).strip().startswith(("https://", "http://"))]
    return {
        "name": name,
        "chat_id": chat_id,
        "aliases": aliases[:20],
        "phone_numbers": phones[:10],
        "store": str(source.get("store") or "").strip(),
        "store_id": store_id,
        "category": str(source.get("category") or "").strip(),
        "default_images": images[:8],
        "enabled": bool(source.get("enabled", True)),
    }


CATALOG = load_catalog()


class Handler(BaseHTTPRequestHandler):
    server_version = "PateParser/1.0"

    def do_HEAD(self):
        self.send_error(404)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/admin/config":
            if not self.verify_admin_access():
                return self.send_json({"error": "unauthorized"}, status=401)
            return self.send_json(public_source_config(load_config()))
        if parsed.path == "/api/admin/events":
            return self.handle_admin_events()
        if parsed.path == "/api/admin/review-queue":
            return self.handle_review_queue()
        self.send_json({"error": "not found"}, status=404)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/green-api/webhook":
            return self.handle_green_api_webhook(parsed)
        if parsed.path == "/api/admin/parse":
            if not self.verify_admin_access():
                return self.send_json({"error": "unauthorized"}, status=401)
            return self.handle_parse()
        if parsed.path == "/api/admin/publish":
            if not self.verify_admin_access():
                return self.send_json({"error": "unauthorized"}, status=401)
            return self.handle_upload()
        if parsed.path == "/api/admin/review-queue/resolve":
            if not self.verify_admin_access():
                return self.send_json({"error": "unauthorized"}, status=401)
            return self.handle_review_queue_resolve()
        self.send_json({"error": "not found"}, status=404)

    def do_PUT(self):
        if urlparse(self.path).path != "/api/admin/config":
            return self.send_json({"error": "not found"}, status=404)
        if not self.verify_admin_access():
            return self.send_json({"error": "unauthorized"}, status=401)
        try:
            payload = self.read_json()
            cleaned = [clean_source(source) for source in payload.get("sources", [])]
            if len({source["name"].casefold() for source in cleaned}) != len(cleaned):
                raise ValueError("source names must be unique")
            config = load_config()
            green = config.setdefault("green_api", {})
            defaults = {}
            allowed_names = []
            allowed_chat_ids = []
            allowed_contacts = []
            for source in cleaned:
                if not source["enabled"]:
                    continue
                name = source.pop("name")
                allowed_names.append(name)
                if source.get("chat_id", "").endswith("@g.us"):
                    allowed_chat_ids.append(source["chat_id"])
                allowed_contacts.extend(source.get("phone_numbers", []))
                defaults[name] = source
            green["group_defaults"] = defaults
            green["allowed_group_names"] = allowed_names
            green["allowed_group_chat_ids"] = sorted(set(allowed_chat_ids))
            green["allowed_contact_numbers"] = sorted(set(allowed_contacts))
            save_config(config)
            return self.send_json(public_source_config(config))
        except (TypeError, ValueError) as exc:
            return self.send_json({"error": str(exc)}, status=400)
        except Exception:
            return self.send_json({"error": "failed to save parser configuration"}, status=500)

    def handle_parse(self):
        try:
            payload = self.read_json()
            raw_text = payload.get("text", "")
            if not raw_text.strip():
                return self.send_json({"error": "empty text"}, status=400)

            items = process(
                raw_text,
                CATALOG,
                default_store=payload.get("defaultStore") or None,
                default_category=payload.get("defaultCategory") or None,
            )
            ok_count = sum(1 for item in items if not item.get("needsReview"))
            review_count = sum(1 for item in items if item.get("needsReview"))
            store_count = len({item.get("storeName") for item in items if item.get("storeName")})
            return self.send_json(
                {
                    "items": items,
                    "summary": {
                        "total": len(items),
                        "ok": ok_count,
                        "review": review_count,
                        "stores": store_count,
                    },
                }
            )
        except Exception as exc:
            return self.send_json({"error": str(exc)}, status=500)

    def handle_upload(self):
        try:
            payload = self.read_json()
            items = payload.get("items", [])
            dry_run = bool(payload.get("dryRun", False))
            force = bool(payload.get("force", False))
            if not items:
                return self.send_json({"error": "empty items"}, status=400)

            report = upload_cards(items, dry_run=dry_run, force=force)
            review_ids = payload.get("reviewIds") or []
            if review_ids and not dry_run:
                successful_names = {
                    result.get("name") for result in report.get("report", [])
                    if result.get("result") == "ok"
                }
                resolved = [review_id for review_id, item in zip(review_ids, items)
                            if (item.get("name") or item.get("rawLine")) in successful_names]
                if resolved:
                    self.mark_review_items_resolved(resolved)
            return self.send_json(report)
        except Exception as exc:
            return self.send_json({"error": str(exc)}, status=500)

    def handle_images(self):
        try:
            image_dir = ROOT / "images"
            files = []
            if image_dir.exists():
                files = sorted(
                    [entry.name for entry in image_dir.iterdir() if entry.is_file() and not entry.name.startswith(".")]
                )
            return self.send_json({"images": files})
        except Exception as exc:
            return self.send_json({"error": str(exc)}, status=500)

    def handle_admin_events(self):
        try:
            if not self.verify_admin_access():
                return self.send_json({"error": "unauthorized"}, status=401)
            limit = min(max(int(parse_qs(urlparse(self.path).query).get("limit", [50])[0]), 1), 200)
            events = []
            if WEBHOOK_LOG_PATH.exists():
                for raw in WEBHOOK_LOG_PATH.read_text(encoding="utf-8").splitlines()[-limit:]:
                    try:
                        entry = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    message = entry.get("message") or {}
                    result = entry.get("result") or {}
                    if not message:
                        continue
                    events.append({
                        "receivedAt": entry.get("receivedAt"),
                        "idMessage": message.get("idMessage"),
                        "chatName": message.get("chatName"),
                        "chatId": message.get("chatId"),
                        "typeMessage": message.get("typeMessage"),
                        "text": message.get("text"),
                        "parse": result.get("parse"),
                        "upload": (result.get("upload") or {}).get("summary"),
                        "error": result.get("error") or entry.get("error"),
                        "ignored": result.get("ignored", False),
                        "reason": result.get("reason"),
                    })
            return self.send_json({"events": list(reversed(events))})
        except Exception as exc:
            return self.send_json({"error": str(exc)}, status=500)

    def handle_review_queue(self):
        try:
            if not self.verify_admin_access():
                return self.send_json({"error": "unauthorized"}, status=401)
            resolved = self.resolved_review_ids()
            queue = []
            today = datetime.now(ZoneInfo("Asia/Almaty")).date()
            if WEBHOOK_LOG_PATH.exists():
                for raw in WEBHOOK_LOG_PATH.read_text(encoding="utf-8").splitlines()[-500:]:
                    try:
                        entry = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    result = entry.get("result") or {}
                    message = entry.get("message") or {}
                    received_at = entry.get("receivedAt")
                    if not received_at or datetime.fromtimestamp(received_at, ZoneInfo("Asia/Almaty")).date() != today:
                        continue
                    items = result.get("items") or []
                    reports = (result.get("upload") or {}).get("report") or []
                    for index, item in enumerate(items):
                        upload_result = reports[index] if index < len(reports) else {}
                        needs_review = bool(item.get("needsReview") or item.get("error"))
                        was_skipped = upload_result.get("result") in {"skipped", "failed", "error"}
                        if not needs_review and not was_skipped:
                            continue
                        review_id = self.review_item_id(message.get("idMessage"), index, item)
                        if review_id in resolved:
                            continue
                        reason = item.get("error") or ", ".join(item.get("reviewReasons") or []) or upload_result.get("reason") or "требуется ручная проверка"
                        queue.append({
                            "reviewId": review_id,
                            "receivedAt": entry.get("receivedAt"),
                            "chatName": message.get("chatName"),
                            "messageText": message.get("text"),
                            "reason": reason,
                            "canPublish": not bool(item.get("error")),
                            "item": item,
                        })
            queue.sort(key=lambda item: item.get("receivedAt") or 0, reverse=True)
            return self.send_json({"items": queue})
        except Exception as exc:
            return self.send_json({"error": str(exc)}, status=500)

    def handle_review_queue_resolve(self):
        try:
            payload = self.read_json()
            review_ids = payload.get("reviewIds") or []
            self.mark_review_items_resolved(review_ids)
            return self.send_json({"resolved": len(review_ids)})
        except Exception as exc:
            return self.send_json({"error": str(exc)}, status=500)

    @staticmethod
    def review_item_id(message_id, index, item):
        source = f"{message_id or ''}:{index}:{item.get('rawLine') or item.get('name') or ''}"
        return hashlib.sha256(source.encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def resolved_review_ids():
        if not REVIEW_RESOLVED_PATH.exists():
            return set()
        try:
            return set(json.loads(REVIEW_RESOLVED_PATH.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            return set()

    def mark_review_items_resolved(self, review_ids):
        resolved = self.resolved_review_ids()
        resolved.update(str(review_id) for review_id in review_ids if review_id)
        REVIEW_RESOLVED_PATH.parent.mkdir(parents=True, exist_ok=True)
        REVIEW_RESOLVED_PATH.write_text(json.dumps(sorted(resolved)), encoding="utf-8")

    def verify_admin_access(self):
        expected = ((load_config().get("green_api") or {}).get("admin_api_token") or "").strip()
        return bool(expected) and self.headers.get("X-Parser-Admin-Token", "") == expected

    def handle_green_api_webhook(self, parsed):
        handler_started_at = time.time()
        claimed_message_id = None
        try:
            cfg = load_config()
            if not verify_webhook_token(self.headers, parse_qs(parsed.query), cfg):
                return self.send_json({"error": "unauthorized"}, status=401)

            payload = self.read_json()
            message = extract_green_api_message(payload)
            store = WebhookStore(WEBHOOK_LOG_PATH)

            message_id = message.get("idMessage")
            if message_id and not store.claim(message_id):
                return self.send_json({"ok": True, "duplicate": True})
            claimed_message_id = message_id

            group_allowed, group_reason = is_allowed_group_message(message, cfg)
            if not group_allowed:
                result = {
                    "ok": True,
                    "ignored": True,
                    "reason": group_reason,
                    "message": {
                        "idMessage": message.get("idMessage"),
                        "chatId": message.get("chatId"),
                        "chatName": message.get("chatName"),
                        "senderName": message.get("senderName"),
                        "typeMessage": message.get("typeMessage"),
                    },
                }
                store.append({"handlerStartedAt": handler_started_at, "message": message, "result": result})
                return self.send_json(result)

            text = message.get("text")
            green_cfg = cfg.get("green_api", {})
            auto_upload = bool(green_cfg.get("auto_upload", False))
            force = bool(green_cfg.get("force_upload", False))
            dry_run = not auto_upload

            result = {
                "ok": True,
                "message": {
                    "idMessage": message.get("idMessage"),
                    "chatId": message.get("chatId"),
                    "chatName": message.get("chatName"),
                    "senderName": message.get("senderName"),
                    "typeMessage": message.get("typeMessage"),
                    "hasText": bool(text),
                    "hasMedia": bool(message.get("media")),
                },
            }

            if text:
                group_context = group_defaults_for_message(
                    cfg,
                    message.get("chatName"),
                    message.get("chatId"),
                    message.get("sender"),
                )
                items = process(
                    text,
                    CATALOG,
                    default_store=group_context.get("store"),
                    default_category=group_context.get("category"),
                )
                for item in items:
                    # A source is a fallback, not an override. For example,
                    # Royalty messages may contain "Абая 48" or "Сыганак 3".
                    # parse_lines resolves that branch, and replacing it with
                    # the source default ("royalty") sends boxes to the wrong
                    # store. Only fill an absent store or attach an explicit
                    # configured store ID when the resolved store is the same.
                    configured_store = str(group_context.get("store") or "").strip()
                    parsed_store = str(item.get("storeName") or "").strip()
                    is_source_default = (
                        not parsed_store
                        or (
                            configured_store
                            and parsed_store.casefold() == configured_store.casefold()
                        )
                    )
                    sender_branch = branch_from_sender(parsed_store, configured_store, message.get("senderName"))
                    if sender_branch:
                        item["storeName"] = sender_branch
                        is_source_default = False
                    elif configured_store and not parsed_store:
                        item["storeName"] = configured_store
                    if group_context.get("store_id") and is_source_default:
                        item["storeId"] = group_context["store_id"]
                    if group_context.get("default_images") and not item.get("images"):
                        branch = pate_branch(parsed_store)
                        if not branch:
                            item["images"] = list(group_context["default_images"])
                        elif branch == pate_branch(configured_store) and not item.get("needsReview"):
                            item["images"] = [url for url in group_context["default_images"] if photo_matches_branch(url, branch)]
                media = message.get("media") or {}
                download_url = media.get("downloadUrl")
                mime = (media.get("mimeType") or "").lower()
                is_photo = mime.startswith("image/") or (not mime and media.get("type") == "imageMessage")
                if download_url and is_photo and len(items) == 1 and not items[0].get("error"):
                    items[0]["images"] = [download_url]
                items, duplicates = deduplicate_cards(items)
                stored = next((i.get("storeName") for i in items if i.get("storeName") and not i.get("error")), None)
                if stored:
                    remember_sender_store(DATA_DIR, message.get("sender"), stored)
                result["parse"] = summarize_items(items)
                result["items"] = items
                if duplicates:
                    result["duplicateItems"] = len(duplicates)
                publishable_items = [item for item in items if not item.get("error")]
                if publishable_items:
                    upload_report = upload_cards(
                        publishable_items,
                        dry_run=dry_run,
                        force=force,
                        source_message_id=message.get("idMessage"),
                    )
                    result["upload"] = upload_report
                    result["autoUpload"] = auto_upload
                if items:
                    reply = build_publication_reply(result["parse"], result.get("upload"), auto_upload)
                    result["reply"] = send_green_api_message(cfg, message.get("chatId"), reply)
            else:
                result["parse"] = {"total": 0, "ok": 0, "review": 0, "stores": 0}
                result["note"] = "no text/caption to parse"

            stop_text = message.get("replyText") if not text else (text if not result.get("items") else None)
            if stop_text and stop_names(stop_text) is not None:
                try:
                    result["stop"] = self.handle_stop_message(cfg, message, stop_text, dry_run)
                except Exception as exc:      # a stop failure must not break list publishing
                    result["stop"] = {"error": str(exc)[:300]}

            store.append({"handlerStartedAt": handler_started_at, "message": message, "result": result})
            return self.send_json(result)
        except Exception as exc:
            try:
                WebhookStore(WEBHOOK_LOG_PATH).append({"handlerStartedAt": handler_started_at, "error": str(exc)})
            except Exception:
                pass
            return self.send_json({"ok": False, "error": str(exc)}, status=500)
        finally:
            if claimed_message_id:
                WebhookStore(WEBHOOK_LOG_PATH).release(claimed_message_id)

    def handle_stop_message(self, cfg, message, stop_text, dry_run):
        group_context = group_defaults_for_message(cfg, message.get("chatName"), message.get("chatId"), message.get("sender"))
        client = CrmClient(cfg["base_url"], cfg["email"], cfg["password"])
        client.login()
        outcome = handle_stop(
            text=stop_text, quoted_text=message.get("quotedText"), sender=message.get("sender"),
            sender_name=message.get("senderName"), configured_store=group_context.get("store"),
            client=client, stores=client.get_stores(), store_aliases=cfg.get("store_aliases", {}),
            journal=DATA_DIR / "published_cards.jsonl", data_dir=DATA_DIR, dry_run=dry_run,
        )
        if outcome and outcome.get("reply"):
            outcome["sent"] = send_green_api_message(cfg, message.get("chatId"), outcome["reply"])
        return outcome

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("invalid content length")
        if length < 0 or length > MAX_REQUEST_BYTES:
            raise ValueError("request body is too large")
        raw = self.rfile.read(length).decode("utf-8")
        return json.loads(raw or "{}")

    def serve_file(self, path, head_only=False):
        try:
            resolved = path.resolve()
            if not (str(resolved).startswith(str(WEB_DIR.resolve())) or str(resolved).startswith(str((ROOT / "images").resolve()))):
                return self.send_error(403)
            if not resolved.is_file():
                return self.send_error(404)

            content_type = mimetypes.guess_type(str(resolved))[0] or "application/octet-stream"
            data = resolved.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if not head_only:
                self.wfile.write(data)
        except OSError:
            self.send_error(404)

    def send_json(self, payload, status=200):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):
        message = fmt % args
        message = re.sub(r"([?&](?:token|webhookUrlToken)=)[^& ]+", r"\1[REDACTED]", message, flags=re.IGNORECASE)
        print("%s - %s" % (self.address_string(), message))


def summarize_items(items):
    ok_count = sum(1 for item in items if not item.get("needsReview"))
    review_count = sum(1 for item in items if item.get("needsReview"))
    store_count = len({item.get("storeName") for item in items if item.get("storeName")})
    return {
        "total": len(items),
        "ok": ok_count,
        "review": review_count,
        "stores": store_count,
    }


def main():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Web UI: http://{args.host}:{args.port}")
    print("Press Ctrl+C to stop.")
    server.serve_forever()


def upload_cards(cards, dry_run=False, force=False, source_message_id=None):
    cfg = load_config()
    images_dir = ROOT / cfg.get("images_dir", "./images")
    store_aliases = cfg.get("store_aliases", {})
    client = CrmClient(cfg["base_url"], cfg["email"], cfg["password"])

    client.login()
    categories = client.get_categories()
    stores = client.get_stores()

    cards, duplicates = deduplicate_cards(cards)
    report = []
    for card in cards:
        result = upload_one_card(
            card=card,
            client=client,
            cfg=cfg,
            categories=categories,
            stores=stores,
            store_aliases=store_aliases,
            images_dir=images_dir,
            dry_run=dry_run,
            force=force,
            source_message_id=source_message_id,
        )
        report.append(result)

    ok = sum(1 for item in report if item["result"] in {"ok", "dry-run"})
    skipped = sum(1 for item in report if item["result"] == "skipped")
    failed = sum(1 for item in report if item["result"] in {"failed", "error"})
    for card in duplicates:
        report.append({
            "result": "skipped",
            "name": card.get("name") or card.get("rawLine") or "unknown",
            "reason": "дублирующаяся карточка в одной публикации",
        })
    return {
        "summary": {
            "total": len(report),
            "ok": ok,
            "skipped": skipped,
            "failed": failed,
            "dryRun": dry_run,
        },
        "report": report,
    }


def resolve_category(cfg, categories):
    if cfg.get("category_id") is not None:
        category_id = cfg["category_id"]
        match = next((c for c in categories if c.get("id") == category_id), None)
        return category_id, {"id": category_id, "name": match.get("name") if match else None}

    category_name = cfg.get("category_name")
    if category_name and categories:
        match = [c for c in categories if c.get("name") == category_name]
        if match:
            return match[0]["id"], {"id": match[0]["id"], "name": match[0].get("name")}
    return None, None


def resolve_category_for_card(card, cfg, categories):
    card_category_id = card.get("categoryId")
    if card_category_id is not None:
        match = next((c for c in categories if c.get("id") == card_category_id), None)
        return card_category_id, {"id": card_category_id, "name": match.get("name") if match else card.get("categoryName")}

    card_category_name = (card.get("categoryName") or "").strip()
    if card_category_name and categories:
        match = next((c for c in categories if c.get("name") == card_category_name), None)
        if match:
            return match["id"], {"id": match["id"], "name": match.get("name")}

    return resolve_category(cfg, categories)


def prepare_images(card, client, images_dir, dry_run=False):
    prepared = []
    for entry in card.get("images", []) or []:
        if not entry:
            continue
        if isinstance(entry, str) and entry.startswith(("http://", "https://")):
            prepared.append(entry)
            continue

        local_path = images_dir / entry
        if dry_run:
            prepared.append(f"[DRY-RUN]{local_path}")
        elif local_path.exists():
            try:
                prepared.append(client.upload_image(str(local_path)))
            except Exception:
                continue
    return prepared


def upload_one_card(card, client, cfg, categories, stores, store_aliases, images_dir, dry_run=False, force=False, source_message_id=None):
    label = card.get("name") or card.get("rawLine_name") or card.get("rawLine") or "unknown"
    if card.get("error"):
        return {"result": "skipped", "name": label, "reason": "не распознана строка"}
    if card.get("price") is None or card.get("originalPrice") is None:
        return {"result": "skipped", "name": label, "reason": "нет цены/originalPrice"}
    if price_error(card):
        return {"result": "skipped", "name": label, "reason": price_error(card)}
    if card.get("needsReview") and not force:
        return {"result": "skipped", "name": label, "reason": "needsReview=true"}
    store_id = card.get("storeId")
    store_label = card.get("storeName", "")
    store_match = None
    if store_id is None:
        sid, sname, score = resolve_store_id(store_label, stores, store_aliases)
        if sid and score >= 0.5:
            store_id = sid
            store_match = {"id": sid, "name": sname, "score": round(score, 2)}
        else:
            return {"result": "failed", "name": label, "reason": f"не нашли storeId для точки '{store_label}'"}

    category_id, category_match = resolve_category_for_card(card, cfg, categories)
    if category_id is None:
        return {"result": "skipped", "name": label, "reason": "нет categoryId/categoryName"}

    image_urls = prepare_images(card, client, images_dir, dry_run=dry_run)

    payload = {
        "name": card["name"],
        "description": card.get("description", ""),
        "originalPrice": card["originalPrice"],
        "discountPercentage": card.get("discountPercentage", 0),
        "stockQuantity": card.get("stockQuantity", 1),
        "storeId": store_id,
        "categoryId": category_id,
        "images": image_urls,
        "expiryDate": card.get("expiryDate"),
        "expirationDate": card.get("expiryDate"),
        "status": card.get("status", "AVAILABLE"),
        "active": True,
    }

    if dry_run:
        return {
            "result": "dry-run",
            "name": label,
            "payload": payload,
            "storeMatch": store_match,
            "categoryMatch": category_match,
        }

    try:
        result = publish_product(client, card, payload, cfg.get("create_endpoint", "/products"), source_message_id)
        return {**result, "name": label, "storeMatch": store_match, "categoryMatch": category_match}
    except Exception as exc:
        return {"result": "error", "name": label, "reason": str(exc)}


if __name__ == "__main__":
    main()
