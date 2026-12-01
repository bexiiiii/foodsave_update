#!/usr/bin/env python3
"""Import a photo archive into the parser's venue-scoped image library.

The importer deliberately keeps every image, including showcases and generic
WhatsApp photos.  A generated ``photo_catalog.json`` records whether an asset
is suitable for product matching, so review material is not silently treated
as a product image.

Usage:
    python3 import_photo_archive.py "photos of boxes 3.zip"
"""

from __future__ import annotations

import hashlib
import csv
import io
import json
import os
import re
import subprocess
import tempfile
import unicodedata
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

from PIL import Image, ImageOps


ROOT = Path(__file__).resolve().parent
IMAGES_DIR = ROOT / "images"
MANIFEST_PATH = ROOT / "photo_catalog.json"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".avif"}


TRANSLIT = str.maketrans(
    {
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e",
        "ё": "yo", "ж": "zh", "з": "z", "и": "i", "й": "j", "к": "k",
        "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
        "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
        "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "",
        "э": "e", "ю": "yu", "я": "ya",
    }
)


VENUES = {
    "Pate": ("pate", "Pate"),
    "Royalty": ("royalty", "Royalty Coffee"),
    "Coffi": ("coffi", "Coffi"),
    "Tortiki": ("tortiki", "Tortiki"),
    "Тортики партнер": ("tortiki_partner", "Тортики партнер"),
    "Libre": ("libre", "Libre"),
    "libre": ("libre", "Libre"),
    "Zhulduzay": ("zhulduzay", "Zhulduzay"),
    "Клубника": ("klubnika", "Клубника"),
    "Клубника 2": ("klubnika_2", "Клубника 2"),
    "2 точки": ("two_points", "2 точки"),
    "ARQA": ("arqa", "ARQA"),
    "Busta": ("busta", "Busta"),
    "Global Coffee": ("global_coffee", "Global Coffee"),
    "Subdrink Coffee": ("subdrink_coffee", "Subdrink Coffee"),
    "altai dan": ("altai_dan", "Altai Dan"),
    "aromat": ("aromat", "Aromat"),
    "kahve": ("kahve", "Kahve"),
    "kulinarca": ("kulinarca", "Kulinarca"),
    "mary coffee": ("mary_coffee", "Mary Coffee"),
    "moon rise": ("moon_rise", "Moon Rise"),
    "onigiri": ("onigiri", "Onigiri"),
    "Куры гриль Макоси": ("kury_gril_makosi", "Куры гриль Макоси"),
    "Мамин хлеб": ("mamin_khleb", "Мамин хлеб"),
    "ОРАВА": ("orava", "ОРАВА"),
    "ПП Сан себастьян": ("pp_san_sebastyan", "ПП Сан Себастьян"),
}

GENERIC_STEMS = {
    "coding foodsave", "карта астаны", "demilune", "photo", "untitled",
}
LOCATION_WORDS = {
    "витрина", "фасад", "карта", "скриншот", "screenshot", "живые",
    "coding", "demilune", "photo", "whatsapp image", "unknown",
}


def transliterate(value: str) -> str:
    value = unicodedata.normalize("NFC", value).lower().translate(TRANSLIT)
    value = re.sub(r"[^a-z0-9]+", "_", value).strip("_")
    return value or "image"


def normalize_name(value: str) -> str:
    value = unicodedata.normalize("NFC", value).lower().replace("ё", "е")
    value = value.replace("^j", " ").replace("^m", " ")
    value = re.sub(r"[\r\n]+", " ", value)
    value = re.sub(r"[^\w\s]+", " ", value, flags=re.UNICODE)
    return re.sub(r"\s+", " ", value).strip()


def venue_for(group: str) -> tuple[str, str]:
    if group in VENUES:
        return VENUES[group]
    if group == "<root>":
        return "unassigned", "Без заведения"
    return transliterate(group), group


def classify(group: str, relative: Path, stem: str) -> tuple[str, bool, str]:
    normalized = normalize_name(stem)
    path_text = normalize_name(" ".join(relative.parts))
    if group == "Pate" and relative.parts[0:1] == ("Живые",):
        return "showcase", False, "живые фото витрины"
    if normalized in GENERIC_STEMS or not normalized:
        return "review", False, "нет названия товара в имени файла"
    if any(word in path_text for word in LOCATION_WORDS):
        return "showcase", False, "витрина, фасад, скриншот или служебное фото"
    if re.fullmatch(r"[\d\s_-]+", normalized):
        return "review", False, "только число или вес без названия товара"
    if group in {"Tortiki", "Тортики партнер", "Клубника", "Клубника 2"}:
        return "review", False, "фото заведения/товара без надежного имени в файле"
    return "product", True, "название взято из имени исходного файла"


def decode_image(data: bytes, suffix: str) -> Image.Image:
    try:
        return Image.open(io.BytesIO(data)).convert("RGBA")
    except Exception:
        with tempfile.TemporaryDirectory(prefix="foodsave-photo-") as tmp:
            source = Path(tmp) / ("source" + suffix.lower())
            output = Path(tmp) / "decoded.png"
            source.write_bytes(data)
            subprocess.run(
                ["ffmpeg", "-loglevel", "error", "-y", "-i", str(source), "-frames:v", "1", str(output)],
                check=True, capture_output=True,
            )
            return Image.open(output).convert("RGBA")


def jpeg_bytes(data: bytes, suffix: str) -> bytes:
    image = ImageOps.exif_transpose(decode_image(data, suffix))
    if image.getchannel("A").getextrema()[0] < 255:
        background = Image.new("RGBA", image.size, "white")
        background.alpha_composite(image)
        image = background
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, "JPEG", quality=92, optimize=True, progressive=True)
    return buffer.getvalue()


def save_as_jpeg(data: bytes, suffix: str, destination: Path) -> None:
    destination.write_bytes(jpeg_bytes(data, suffix))


def unique_destination(directory: Path, stem: str, source_name: str) -> Path:
    candidate = directory / f"{stem}.jpg"
    if not candidate.exists():
        return candidate
    suffix = hashlib.sha1(source_name.encode("utf-8")).hexdigest()[:8]
    return directory / f"{stem}_{suffix}.jpg"


def catalog_match(source_name: str, catalog: list[dict]) -> tuple[str | None, str, list[str]]:
    """Return exact/likely catalog matches without inventing prices."""
    source = normalize_name(source_name)
    if not source:
        return None, "none", []
    ranked = []
    for item in catalog:
        canonical = item.get("canonical", "")
        candidates = [canonical] + list(item.get("aliases", []))
        score = max(SequenceMatcher(None, source, normalize_name(candidate)).ratio() for candidate in candidates)
        ranked.append((score, canonical, candidates))
    ranked.sort(reverse=True)
    exact = [canonical for score, canonical, candidates in ranked if any(source == normalize_name(candidate) for candidate in candidates)]
    if exact:
        return exact[0], "exact", [exact[0]]
    likely = [canonical for score, canonical, _ in ranked[:3] if score >= 0.62]
    return None, "likely" if likely else "none", likely


def preserve_approved_general_kind(asset: dict, old_manifest: dict) -> dict:
    """Preserve hash-bound visual audit decisions, including review downgrades."""
    previous = next((a for a in old_manifest.get("assets", [])
                     if a.get("path") == asset["path"] and a.get("venue") == asset["venue"]), None)
    if not previous:
        return asset
    path = IMAGES_DIR / asset["path"]
    if not path.resolve().is_relative_to(IMAGES_DIR.resolve()) or not path.is_file():
        return asset
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    audited = previous.get("auditImageSha256") == digest
    records = old_manifest.get("generalPhotos", {}).get(asset["venue"], [])
    approved_general = previous.get("kind") in {"context", "showcase", "general"} and any(
        isinstance(r, dict) and r.get("approved") is True and r.get("path") == asset["path"]
        and r.get("imageSha256") == digest for r in records)
    if audited or approved_general:
        for field in ("kind", "matchable", "review", "note"):
            if field in previous:
                asset[field] = previous[field]
        asset.update({key: value for key, value in previous.items() if key.startswith("audit")})
    return asset


def import_archive(archive: Path) -> dict:
    assets = []
    counts = Counter()
    venue_sources = defaultdict(set)
    old_manifest = {}
    if MANIFEST_PATH.exists():
        try:
            old_manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            old_manifest = {}
    old_paths = {item.get("sourcePath"): item.get("path") for item in old_manifest.get("assets", [])}
    old_sources = {item.get("sourcePath"): item for item in old_manifest.get("assets", [])
                   if not item.get("sourceDocument")}
    preserved_assets = [
        item for item in old_manifest.get("assets", [])
        if item.get("sourceDocument") and item.get("sourceDocument") != archive.name
    ]
    catalog = []
    catalog_path = ROOT / "catalog_paste.json"
    if catalog_path.exists():
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    with zipfile.ZipFile(archive) as zf:
        entries = [
            info for info in zf.infolist()
            if not info.is_dir() and Path(info.filename).suffix.lower() in IMAGE_EXTENSIONS
        ]
        for info in sorted(entries, key=lambda item: item.filename):
            parts = Path(info.filename).parts
            if not parts or parts[0] != "photos of boxes":
                continue
            relative = Path(*parts[1:])
            group = relative.parts[0] if len(relative.parts) > 1 else "<root>"
            source_relative = Path(*relative.parts[1:]) if len(relative.parts) > 1 else relative
            venue_key, venue_label = venue_for(group)
            source_stem = Path(source_relative).stem
            kind, matchable, note = classify(group, source_relative, source_stem)
            destination_dir = IMAGES_DIR / venue_key / "archive"
            destination_dir.mkdir(parents=True, exist_ok=True)
            data = zf.read(info)
            source_digest = hashlib.sha256(data).hexdigest()
            previous = old_sources.get(relative.as_posix(), {})
            previous_path = old_paths.get(relative.as_posix())
            output = IMAGES_DIR / previous_path if previous_path else None
            if output and not output.resolve().is_relative_to(IMAGES_DIR.resolve()):
                raise ValueError("Existing image path escapes image library")
            encoded = None
            same_source = previous.get("sourceSha256") == source_digest
            if not same_source:
                encoded = jpeg_bytes(data, Path(info.filename).suffix)
                # Migrate hash-less old records only when their actual converted
                # bytes match; changed ZIP inputs get a separate immutable path.
                same_legacy_image = (not previous.get("sourceSha256") and output and output.is_file()
                                     and output.read_bytes() == encoded)
                if not same_legacy_image:
                    output = destination_dir / f"{transliterate(source_stem)}_{source_digest[:12]}.jpg"
            if not output.exists():
                output.write_bytes(encoded if encoded is not None else jpeg_bytes(data, Path(info.filename).suffix))
            elif encoded is not None and output.read_bytes() != encoded:
                raise ValueError("Existing derived image does not match ZIP source")
            relative_output = output.relative_to(IMAGES_DIR).as_posix()
            normalized = normalize_name(source_stem)
            matched_catalog, catalog_match_type, catalog_candidates = (
                catalog_match(source_stem, catalog) if venue_key == "pate" else (None, "not_authoritative", [])
            )
            asset = {
                "venue": venue_key,
                "venueLabel": venue_label,
                "sourceGroup": group,
                "sourcePath": relative.as_posix(),
                "sourceName": source_stem,
                "normalizedName": normalized,
                "path": relative_output,
                "kind": kind,
                "matchable": matchable,
                "review": kind != "product",
                "note": note,
                "sourceBytes": info.file_size,
                "sourceSha256": source_digest,
                "imageSha256": hashlib.sha256(output.read_bytes()).hexdigest(),
                "catalogCanonical": matched_catalog,
                "catalogMatch": catalog_match_type,
                "catalogCandidates": catalog_candidates,
            }
            if same_source:
                for field in ("aliases", "catalogCanonical", "catalogMatch", "catalogCandidates", "sourceDirectory"):
                    if field in previous:
                        asset[field] = previous[field]
            assets.append(preserve_approved_general_kind(asset, old_manifest))
            counts[venue_key] += 1
            venue_sources[venue_key].add(group)

    all_assets = preserved_assets + assets
    all_counts = Counter(item["venue"] for item in all_assets)
    all_groups = defaultdict(set)
    for item in all_assets:
        all_groups[item["venue"]].add(item.get("sourceGroup", ""))
    manifest = {
        **({"generalPhotos": old_manifest["generalPhotos"]} if "generalPhotos" in old_manifest else {}),
        "sourceArchive": archive.name,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "total": len(all_assets),
        "venues": {
            key: {
                "label": next(item["venueLabel"] for item in all_assets if item["venue"] == key),
                "sourceGroups": sorted(all_groups[key]),
                "assets": all_counts[key],
            }
            for key in sorted(all_counts)
        },
        "assets": all_assets,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def write_json_atomic(path: Path, value: dict) -> None:
    """Never expose a half-written manifest to a running local parser."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=path.name, suffix=".tmp", delete=False) as f:
        temporary = Path(f.name)
        try:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write("\n")
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def import_directory(source: Path) -> dict:
    """Merge current photos without changing originals or deleting old assets."""
    source = source.resolve(strict=True)
    if not source.is_dir():
        raise ValueError("Photo source must be a directory")
    old = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.exists() else {}
    # PDF variants intentionally share xrefs/sourcePath, so preserve those records
    # as a list rather than collapsing them into the directory's source map.
    reference_assets = [dict(a) for a in old.get("assets", []) if a.get("sourceDocument")]
    assets = {a["sourcePath"]: dict(a) for a in old.get("assets", []) if not a.get("sourceDocument")}
    annotations = {}
    for csv_path in sorted(source.glob("ДЛЯ_ПАРСЕРА_*/assets.csv")):
        partner_checks = {}
        checks_path = csv_path.with_name("partner_checks.csv")
        if checks_path.exists():
            with checks_path.open(encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    for source_id in row.get("source_ids", "").split():
                        partner_checks[source_id] = row.get("question") or "требуется сверка заведения"
        with csv_path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                if row.get("source_id") in partner_checks:
                    row.update(status="review", reason=partner_checks[row["source_id"]])
                annotations[(row["source_path"], row["source_sha256"])] = row
    files = sorted(p for p in source.rglob("*")
                   if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
                   and not any(part.startswith("ДЛЯ_ПАРСЕРА_") for part in p.relative_to(source).parts))
    errors, imported = [], []
    for path in files:
        relative = path.relative_to(source)
        key = relative.as_posix()
        try:
            if path.is_symlink():
                raise ValueError("Symbolic links are not imported")
            data = path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            group = relative.parts[0] if len(relative.parts) > 1 else "<root>"
            venue, label = venue_for(group)
            within = Path(*relative.parts[1:]) if len(relative.parts) > 1 else relative
            name = path.stem
            separated = group == "Tortiki" and within.parts[0:1] == ("separated",)
            if separated:
                name = re.sub(r"^\d+[_\s-]+", "", name).replace("_", " ")
            kind, matchable, note = classify(group, within, name)
            if separated and not re.search(r"\b(или|неизвестный)\b", normalize_name(name)):
                kind, matchable, note = "product", True, "подписанный отдельный кадр позиции"
            if group == "<root>":
                kind, matchable, note = "review", False, "не определено заведение"
            annotation = annotations.get((key, digest))
            if annotation and annotation.get("status") != "ready":
                kind = "showcase" if annotation.get("status") == "context" else "review"
                matchable, note = False, annotation.get("reason") or "требуется проверка исходного каталога"
            previous = assets.get(key, {})
            encoded = None
            # Reuse an old path only when source identity is known unchanged.
            if previous.get("sourceSha256") == digest and previous.get("path"):
                destination = IMAGES_DIR / previous["path"]
                if not destination.resolve().is_relative_to(IMAGES_DIR.resolve()):
                    raise ValueError("Existing image path escapes image library")
            else:
                destination = IMAGES_DIR / venue / "archive" / f"{transliterate(name)}_{digest[:12]}.jpg"
                # An old ZIP import has no source hash. Keep its stable path only
                # if this exact conversion produces the same bytes already stored.
                legacy = IMAGES_DIR / previous["path"] if previous.get("path") else None
                if legacy and legacy.resolve().is_relative_to(IMAGES_DIR.resolve()) and legacy.is_file():
                    encoded = jpeg_bytes(data, path.suffix)
                    if legacy.read_bytes() == encoded:
                        destination = legacy
            if not destination.resolve().is_relative_to(IMAGES_DIR.resolve()):
                raise ValueError("Image path escapes image library")
            if not destination.exists():
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(encoded if encoded is not None else jpeg_bytes(data, path.suffix))
            with Image.open(destination) as output_image:
                output_image.verify()
            asset = {
                "venue": venue, "venueLabel": label, "sourceGroup": group,
                "sourceDirectory": str(source), "sourcePath": key, "sourceName": name,
                "sourceSha256": digest, "sourceBytes": len(data),
                "imageSha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
                "normalizedName": normalize_name(name),
                "path": destination.relative_to(IMAGES_DIR).as_posix(),
                "kind": kind, "matchable": matchable, "review": not matchable, "note": note,
            }
            title = re.sub(r"^\d{4}-\d{2}-\d{2}[_ ]\d{2}[-:]\d{2}(?:[-:]\d{2})?[_ ]*", "", name)
            if title and title != name:
                asset["aliases"] = [title]
            # Explicitly curated aliases survive when the actual source is unchanged.
            if previous.get("sourceSha256") == digest:
                for field in ("aliases", "catalogCanonical", "catalogMatch", "catalogCandidates"):
                    if field in previous:
                        asset[field] = (sorted(set(asset.get(field, []) + previous[field]))
                                        if field == "aliases" else previous[field])
            assets[key] = preserve_approved_general_kind(asset, old)
            imported.append(key)
        except Exception as exc:
            errors.append({"sourcePath": key, "error": str(exc)})
            if key in assets:
                assets[key].update(matchable=False, review=True, note="ошибка обновления исходного фото")
    # Preserve files for review, but never auto-select identical bytes with conflicting labels.
    observed = {p.relative_to(source).as_posix() for p in files}
    for key, asset in assets.items():
        if asset.get("sourceDirectory") == str(source) and key not in observed:
            asset.update(matchable=False, review=True, note="исходное фото больше не найдено в папке")
    by_hash = defaultdict(list)
    for asset in assets.values():
        digest = asset.get("imageSha256") or asset.get("sourceSha256")
        if digest and asset.get("matchable"):
            by_hash[digest].append(asset)
    for duplicates in by_hash.values():
        if len({(a["venue"], normalize_name(a["sourceName"])) for a in duplicates}) > 1:
            for asset in duplicates:
                asset.update(matchable=False, review=True, kind="review",
                             note="одинаковое изображение с разными подписями или заведениями")
    all_assets = sorted([*reference_assets, *assets.values()], key=lambda a: a["sourcePath"])
    counts = Counter(a["venue"] for a in all_assets)
    manifest = {
        **old, "sourceDirectory": str(source), "generatedAt": datetime.now(timezone.utc).isoformat(),
        "total": len(all_assets), "assets": all_assets,
        "venues": {key: {
            "label": next(a.get("venueLabel", key) for a in all_assets if a["venue"] == key),
            "sourceGroups": sorted({a.get("sourceGroup", "") for a in all_assets if a["venue"] == key}),
            "assets": count,
        } for key, count in sorted(counts.items())},
        "importSummary": {"discovered": len(files), "imported": len(imported), "failed": len(errors)},
    }
    report = {"sourceDirectory": str(source), "summary": manifest["importSummary"],
              "errors": errors, "review": [a for a in all_assets if not a.get("matchable")],
              "venues": manifest["venues"]}
    write_json_atomic(MANIFEST_PATH.with_name("photo_import_report.json"), report)
    write_json_atomic(MANIFEST_PATH, manifest)
    return manifest


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    manifest = import_directory(args.archive) if args.archive.is_dir() else import_archive(args.archive)
    by_kind = Counter(asset["kind"] for asset in manifest["assets"])
    print(f"imported={manifest['total']}")
    print("venues=" + ", ".join(f"{key}:{value['assets']}" for key, value in manifest["venues"].items()))
    print("kinds=" + ", ".join(f"{key}:{value}" for key, value in sorted(by_kind.items())))
    print(f"manifest={MANIFEST_PATH}")


if __name__ == "__main__":
    main()
