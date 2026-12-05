"""Conservative venue-scoped selection from the photo import manifest."""
import hashlib
import json
import re
import unicodedata
from pathlib import Path


# Frozen production 252fdef image membership; runtime directory order is retained.
# New archive files must never enter legacy fuzzy/pool selection.
LEGACY_IMAGE_PATHS = (
    'abrikosovaya_galeta.jpg',
    'abrikosovyi_tart.jpg',
    'argentina_s_govyadinoi.jpg',
    'bananovye_rogaliki.jpg',
    'bezglyutenovaya_galeta_s_nektarinami.jpg',
    'bulochka_fistashkovaya.jpg',
    'buterbrod_s_tuncom.jpg',
    'chainyi_nabor_monro.jpg',
    'chainyi_nabor_selin.jpg',
    'chiabatta.jpg',
    'chiabatta_s_indeikoi.jpg',
    'chizkeik.jpg',
    'chizkeik_s_yagodami.jpg',
    'finanse.jpg',
    'fistashka-malina_tart.jpg',
    'fistashkovyi_pirog_s_malinoi.jpg',
    'francuzskaya_briosh.jpg',
    'french_baguette.jpg',
    'frikase_s_kuricei_i_gribami.jpg',
    'grechnevyi_hleb.jpg',
    'grushevyi_tart.jpg',
    'karamelnyi_kruassan.jpg',
    'keks_shokoladnyi.jpg',
    'keks_tykvennyi.jpg',
    'kish_s_govyadinoi.jpg',
    'kish_s_kuricei_i_gribami.jpg',
    'kish_s_semgoi.jpg',
    'klubnichnaya_galeta.jpg',
    'klyukva_pechene.jpg',
    'kolca_tvorozhnye.jpg',
    'limonnyi_tart.jpg',
    'madlen_limon.jpg',
    'madlen_shokolad.jpg',
    'merengovyi_rulet.jpg',
    'mishlen_s_syrom.jpg',
    'muraveinik.jpg',
    'myasnoi_pirog.jpg',
    'nabor_kruassanov.jpg',
    'nabor_profitroli_s_syrkami.jpg',
    'oreshki.jpg',
    'oreshki_i_muraveinik.jpg',
    'pirozhnoe_kartoshka.jpg',
    'pirozhok_s_kapustoi.jpg',
    'pirozhok_s_kartoshkoi.jpg',
    'pirozhok_s_vishnei.jpg',
    'pirozhok_s_yablokom.jpg',
    'profitroli.jpg',
    'set_s_kruassan_sendvichami.jpg',
    'set_s_varenikami.jpg',
    'shokolad_s_fundukom.jpg',
    'shokoladnyi_tart.jpg',
    'sinnabon.jpg',
    'skandinavskii_s_lososem.jpg',
    'sladkaya_kartoshka.jpg',
    'sladkaya_kolbaska.jpg',
    'sloika_chernika.jpg',
    'sloika_cherri.jpg',
    'sloika_derevenskaya.jpg',
    'sloika_ovoschnaya.jpg',
    'sloika_s_kolbaskoi.jpg',
    'sloika_tvorozhnaya.jpg',
    'sloika_vinograd.jpg',
    'sochni_bezglyutenovye.jpg',
    'tartin.jpg',
    'tartin_s_tomlennoi_govyadinoi.jpg',
    'tvorozhnoe_pechene.jpg',
    'tvorozhnoe_pechene_i_zefir.jpg',
    'tvorozhnyi_tart.jpg',
    'tykvennoe_pechene.jpg',
    'ulitka_s_shokoladom.jpg',
    'vafli.jpg',
    'vafli_konusnye.jpg',
    'vishnevyi_tart.jpg',
    'yabloko-fistashka_tart.jpg',
    'yagodnyi_miks_tart.jpg',
    'zavitushka_s_koricei.jpg',
    'zefir_smorodinovyi.jpg',
    'afs10/Beygl.jpeg',
    'afs10/Frenchdog.jpeg',
    'afs10/Kruassan_s_semgoy.jpeg',
    'afs10/Panini_s_kurytsey.jpeg',
    'afs10/Roll_s_kurytsey.jpeg',
    'afs10/Tsezar_salat.jpeg',
    'afs10/kruassan_s_kurytsey.jpeg',
    'coffi/Бейгл.jpg',
    'coffi/Бейгл.jpg',
    'coffi/Витрина кофи.jpg',
    'coffi/Котлеты с пюре.jpg',
    'coffi/Ролл с семгой.jpg',
    'coffi/Ролл с семгой.jpg',
    'coffi/Френч дог.jpg',
    'royalty/Screenshot from 2026-04-06 18-14-19.jpg',
    'royalty/Screenshot from 2026-04-06 18-23-28.jpg',
    'royalty/Screenshot from 2026-04-06 18-26-36.jpg',
    'royalty/Айс латте (500мл.)__Айс латте.jpg',
    'royalty/Айс латте (500мл.)__Айс латте.jpg',
    'royalty/Бейгл с курицей.jpg',
    'royalty/Бейгл с семгой и профитроли.jpg',
    'royalty/Бейгл с семгой.jpg',
    'royalty/Бейгл с курицей.jpg',
    'royalty/Бейгл с семгой и профитроли.jpg',
    'royalty/Бейгл с семгой.jpg',
    'royalty/Боул с курицей и авокадо .jpg',
    'royalty/Боул с курицей и авокадо .jpg',
    'royalty/Витрина Республика.jpg',
    'royalty/Гранд панини куриный.jpg',
    'royalty/Гранд панини куриный.jpg',
    'royalty/Гранд панини.jpg',
    'royalty/Киви-мята.jpg',
    'royalty/Круассан с запеченной курицей и соусом карри.jpg',
    'royalty/Круассан с запеченной курицей и соусом карри.jpg',
    'royalty/Круассан с индейкой.jpg',
    'royalty/Круассан с индейкой.jpg',
    'royalty/Манго-клубника.jpg',
    'royalty/Манго-маракуйя.jpg',
    'royalty/Манго-маракуйя.jpg',
    'royalty/Маффин чиз.jpg',
    'royalty/Панини с говядиной (тёмный хлеб).jpg',
    'royalty/Панини с говядиной (тёмный хлеб).jpg',
    'royalty/Панини с курицей слойка.jpg',
    'royalty/Панини с курицей слойка.jpg',
    'royalty/Панини с тунцом.jpg',
    'royalty/Персик-грейпфрут.jpg',
    'royalty/Персик-грейпфрут.jpg',
    'royalty/Пирожное Картошка.jpg',
    'royalty/Профитроли.jpg',
    'royalty/Слоенный панини с курицей.jpg',
    'royalty/Слоенный панини с курицей.jpg',
    'royalty/Фото с Республики зона 2.jpg',
    'royalty/Фото с Республики зона.jpg',
    'royalty/Френч дог.jpg',
    'royalty/Френч-дог сырный.jpg',
    'royalty/Френч-дог сырный.jpg',
    'royalty/Чизкейк .jpg',
    'royalty/Чизкейк и панини.jpg',
    'royalty/Чизкейк .jpg',
    'royalty/Чизкейк и панини.jpg',
    'royalty/аружан.jpg',
    'royalty/жаннур.jpg',
    'royalty/миндальный.jpg',
    'royalty/миндальный.jpg',
    'royalty/республика.jpg',
    'royalty/сембинова.jpg',
    'royalty/цезарь.jpg',
    'royalty/шары жиенкулова.jpg',
    'tortikipirogi/2026-09-09 23.49.43.jpg',
    'tortikipirogi/2026-09-09 23.49.51.jpg',
    'tortikipirogi/2026-09-09 23.49.58.jpg',
    'royalty/новые/Бейгл с курицей и соусом песто.jpg',
    'royalty/новые/Бейгл с курицей и соусом песто.jpg',
    'royalty/новые/Боул с киноа и курицей.jpg',
    'royalty/новые/Боул с киноа и курицей.jpg',
    'royalty/новые/Гранд панини с запечёной курицей и обжаренными овощами (320г).jpg',
    'royalty/новые/Гранд панини с запечёной курицей и обжаренными овощами (320г).jpg',
    'royalty/новые/Гранд панини с полукопченной говядиной (320г).jpg',
    'royalty/новые/Гранд панини с полукопченной говядиной .jpg',
    'royalty/новые/Гранд панини с полукопченной говядиной (320г).jpg',
    'royalty/новые/Гранд панини с полукопченной говядиной .jpg',
    'royalty/новые/Круассан классический.jpg',
    'royalty/новые/Круассан классический.jpg',
    'royalty/новые/Круассан миндальный.jpg',
    'royalty/новые/Круассан миндальный.jpg',
    'royalty/новые/Круассан с запеченной курицей и соусом карри..jpg',
    'royalty/новые/Круассан с запеченной курицей и соусом карри..jpg',
    'royalty/новые/Круассан с семгой.jpg',
    'royalty/новые/Круассан с семгой.jpg',
    'royalty/новые/Маффин-чизкейк.jpg',
    'royalty/новые/Маффин-чизкейк.jpg',
    'royalty/новые/Панини с тунцом.jpg',
    'royalty/новые/Панини слойка с курицей и сырным соусом (250г).jpg',
    'royalty/новые/Панини слойка с курицей и сырным соусом.jpg',
    'royalty/новые/Панини слойка с курицей и сырным соусом (250г).jpg',
    'royalty/новые/Панини слойка с курицей и сырным соусом.jpg',
    'royalty/новые/Панини темный хлеб с полукопченой говядиной (270г).jpg',
    'royalty/новые/Панини темный хлеб с полукопченой говядиной (270г).jpg',
    'royalty/новые/Печенье Brownie с грецкими орехами.jpg',
    'royalty/новые/Профитроли.jpg',
    'royalty/новые/Ролл с курицей и сыром (260г).jpg',
    'royalty/новые/Ролл с курицей и сыром.jpg',
    'royalty/новые/Ролл с курицей и сыром (260г).jpg',
    'royalty/новые/Ролл с курицей и сыром.jpg',
    'royalty/новые/Салат _цезарь_ (280г).jpg',
    'royalty/новые/Синнабон.jpg',
    'royalty/новые/Феттучини с курицей (320г).jpg',
    'royalty/новые/Феттучини с курицей (320г).jpg',
    'royalty/новые/Феттучини с семгой (320г).jpg',
    'royalty/новые/Феттучини с семгой (320г).jpg',
    'royalty/новые/Фетучини с курицей.jpg',
    'royalty/новые/Фетучини с курицей.jpg',
    'royalty/новые/Френч-дог классический (210г).jpg',
    'royalty/новые/Френч-дог классический (210г).jpg',
)

TRANSLIT = str.maketrans(dict(zip(
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
    ("a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "j", "k", "l", "m", "n",
     "o", "p", "r", "s", "t", "u", "f", "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya")
)))


def name_key(value):
    value = unicodedata.normalize("NFC", value or "").lower().translate(TRANSLIT)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())


def read_manifest(images_dir):
    try:
        value = json.loads((images_dir.parent / "photo_catalog.json").read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def safe_image(images_dir, relative, venue=None):
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        return None
    path = images_dir / relative
    if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp", ".avif"}:
        return None
    boundary = images_dir / venue if venue else images_dir
    if not path.resolve().is_relative_to(boundary.resolve()) or not path.is_file():
        return None
    return path


def royalty_branch_key(value):
    """Unambiguous verified Royalty branch, independent of brand/address text."""
    text = name_key(value)
    text = re.sub(r"(?<=\D)(?=\d)|(?<=\d)(?=\D)", " ", text)
    families = {
        "syganak": ("Сыганак", "Syganak"),
        "respublika": ("Республика", "Республики"),
        "zhannur": ("Жаннур", "Абая"),
        "aruzhan": ("Аружан",),
        "sembinova": ("Сембинова",),
        "zhienkulova": ("Шары Жиенкулова", "Жиенкулова", "Жиенкуловой", "Шары Жиенкуловой"),
    }
    matches = {branch for branch, aliases in families.items()
               if any(re.search(r"(?:^| )" + re.escape(name_key(alias)) + r"(?: |$)", text)
                      for alias in aliases)}
    return next(iter(matches)) if len(matches) == 1 else None


def photo_venue_for_store(store, venue=None):
    """Photo-only brand spelling aliases; never change parser pricing identity."""
    if venue:
        return venue
    compact = re.sub(r"[^\w]+", "", unicodedata.normalize("NFC", store or "").lower())
    if compact.startswith(("socialhub", "соцхаб")):
        return "social_hub"
    if compact.startswith(("kulinarca", "culinarca", "кулинарка")):
        return "kulinarca"
    return None


def archive_venue(venue):
    # Parser identity/pricing remains unchanged; only the imported media key differs.
    return {"tortikipirogi": "tortiki", "afs10": "global_coffee"}.get(venue, venue)


def archive_name_key(name, venue):
    key = name_key(name)
    if venue != "tortiki":
        return key
    aliases = {name_key("Куриный пирог мини"): name_key("Пирог с курицей mini"),
               name_key("Колбаской в тесте"): name_key("Сосиски в тесте")}
    normalized = " ".join(unicodedata.normalize("NFC", name or "").lower().split())
    # Whole-cake family only. The unprefixed portion title remains distinct.
    if re.fullmatch(r"торт карамельная (?:молочная )?девочка(?: вес \d+(?:[.,]\d+)?(?:\s*[-–—]?\s*\d+(?:[.,]\d+)?)?(?:\s*кг)?)?", normalized):
        return name_key("Карамельная девочка")
    return aliases.get(key, key)


def is_legacy_general(relative):
    if relative not in LEGACY_IMAGE_PATHS:
        return False
    path = Path(relative)
    stem = name_key(path.stem)
    branches = {name_key(n) for n in ("жаннур", "республика", "аружан", "сембинова", "шары жиенкулова")}
    return ((path.parts[0] == "coffi" and stem == name_key("Витрина кофи")) or
            (path.parts[0] == "royalty" and (stem in branches or stem == name_key("Витрина Республика"))))


def select_legacy_named_image(name, venue, images_dir):
    images_dir = Path(images_dir)
    directory = images_dir / venue if venue else None
    if not directory or not directory.is_dir():
        return None
    matches = []
    for path in directory.rglob("*"):
        relative = path.relative_to(images_dir).as_posix()
        if relative not in LEGACY_IMAGE_PATHS or is_legacy_general(relative):
            continue
        if name_key(path.stem) != name_key(name) or not safe_image(images_dir, relative, venue):
            continue
        try:
            matches.append((relative, hashlib.sha256(path.read_bytes()).hexdigest()))
        except OSError:
            continue
    if matches and len({digest for _, digest in matches}) == 1:
        return matches[0][0]
    return None


def select_general_image(venue, images_dir, store=None, store_specific=None):
    images_dir = Path(images_dir)
    venue = archive_venue(venue)
    if not venue:
        return None
    manifest = read_manifest(images_dir)
    choices = []
    for record in manifest.get("generalPhotos", {}).get(venue, []):
        if not isinstance(record, dict) or record.get("approved") is not True:
            continue
        relative = record.get("path")
        same_partner_dirs = {venue}
        if venue == "tortiki":
            same_partner_dirs.add("tortikipirogi")
        if venue == "global_coffee":
            same_partner_dirs.add("afs10")
        directory = Path(relative).parts[0] if isinstance(relative, str) and relative else None
        path = safe_image(images_dir, relative, directory) if directory in same_partner_dirs else None
        if not path or not record.get("imageSha256"):
            continue
        assets = [a for a in manifest.get("assets", []) if a.get("path") == record["path"]]
        # Explicit visual approval can promote context photos, never an unknown
        # single-product image or a conflicted/review food photograph.
        if assets and any(a.get("venue") != venue or a.get("kind") not in {"context", "showcase", "general"} for a in assets):
            continue
        if not assets and record.get("kind") not in {"context", "showcase", "general"}:
            continue
        try:
            if hashlib.sha256(path.read_bytes()).hexdigest() != record["imageSha256"]:
                continue
        except OSError:
            continue
        stores = record.get("storeNames", [])
        if store_specific is True and not stores:
            continue
        if store_specific is False and stores:
            continue
        if stores:
            if venue == "royalty":
                branch = royalty_branch_key(store)
                if not branch or branch not in {royalty_branch_key(s) for s in stores}:
                    continue
            elif name_key(store) not in {name_key(s) for s in stores}:
                continue
        choices.append((0 if stores else 1, record["path"]))
    if choices:
        return min(choices, key=lambda choice: choice[0])[1]
    return None


def product_name_keys(name, venue):
    """Exact title first; only Pâté's serving-size suffix may be omitted.

    Never strip sizes from asset titles: a labelled mini/large photo must not
    become interchangeable with a different size. No ingredient/fuzzy matching.
    """
    keys = [archive_name_key(name, venue)]
    if venue == "pate":
        plain = unicodedata.normalize("NFC", name or "").lower().strip()
        plain = re.sub(
            r"\s*\(?\b(?:мини|mini|макси|большой|большая|большое|большие|"
            r"средний|средняя|среднее|порция|порции|пор|целый)\)?\s*$",
            "", plain,
        ).strip()
        # Attested plural in daily partner messages, not a fuzzy food synonym.
        if plain == "ракушки":
            plain = "ракушка"
        if plain:
            keys.append(archive_name_key(plain, venue))
    return list(dict.fromkeys(keys))


def select_product_image(name, venue, images_dir, preferred=None):
    """Explicit catalog paths win; automatic selection requires one exact product."""
    images_dir = Path(images_dir)
    if preferred in LEGACY_IMAGE_PATHS and not is_legacy_general(preferred) and safe_image(images_dir, preferred):
        return preferred
    venue = archive_venue(venue)
    manifest = read_manifest(images_dir)
    assets = manifest.get("assets", [])
    if preferred:
        registered = [a for a in assets if a.get("path") == preferred]
        allowed = not registered or all(a.get("matchable") and not a.get("review")
                                       and a.get("venue") == venue for a in registered)
        # Only legacy Pâté root images have curated mappings outside the
        # manifest. Other preferred paths require a registered product asset.
        legacy_pate = len(Path(preferred).parts) == 1 and venue == "pate"
        boundary = None if legacy_pate else venue
        if not registered and not legacy_pate:
            allowed = False
        if allowed and safe_image(images_dir, preferred, boundary):
            return preferred
    if not venue or not name_key(name):
        return None
    keys = product_name_keys(name, venue)
    matches_by_key = {key: [] for key in keys}
    for asset in assets:
        if asset.get("venue") != venue or not asset.get("matchable") or asset.get("review"):
            continue
        if asset.get("kind") != "product":
            continue
        names = [asset.get("sourceName", ""), *asset.get("aliases", [])]
        if asset.get("catalogMatch") == "exact":
            names.append(asset.get("catalogCanonical", ""))
        matching_keys = set(keys) & {name_key(value) for value in names}
        if not matching_keys:
            continue
        path = safe_image(images_dir, asset.get("path"), venue)
        if path:
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                for key in matching_keys:
                    matches_by_key[key].append((asset["path"], digest))
            except OSError:
                continue
    for key in keys:
        matches = matches_by_key[key]
        if matches:
            # An ambiguous exact title must not fall through to a generic match.
            if len({digest for _, digest in matches}) == 1:
                return sorted(path for path, _ in matches)[0]
            return None
    return None


def photo_review_fields(image):
    return {"photoNeedsReview": not bool(image),
            "photoReviewReason": "" if image else "Нет однозначного фото товара; выберите вручную"}
