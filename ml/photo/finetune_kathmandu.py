"""Fine-tune the RDD detector on Kathmandu photos (two labels: pothole, crack).

    python ml/photo/finetune_kathmandu.py strip     phone originals (JPG, PNG, HEIC) -> 1024 px copies without GPS + manifest
    python ml/photo/finetune_kathmandu.py prepare --name ft1 --mapillary-export M.json --phone-export P.json
    python ml/photo/finetune_kathmandu.py audit    --export E.json     agreement on the audit photos -> RDD_BASELINE.md
    python ml/photo/finetune_kathmandu.py train    --name ft1 --stage 1   head only, backbone frozen (only after you say go)
    python ml/photo/finetune_kathmandu.py train    --name ft1 --stage 2   unfreeze the last backbone stages, lower lr, from stage 1
    python ml/photo/finetune_kathmandu.py evaluate --name ft1

Roles of the data (decided with the project owner):
  train  = reviewed Mapillary TRAIN-area photos (damage + hard negatives: paving, shutters, brick,
           shadows) + phone photos from TRAIN blocks. Hard negatives are repeated --hardneg-repeat times.
  val    = phone photos from VAL blocks. Used only to pick the confidence cut-off and the checkpoint.
           While there are none, --mly-val-share F moves a seeded share F of whole Mapillary TRAIN areas
           (blocks joined by shared sequences) to val instead. Those labels are AI-made: a weaker val.
  test   = phone photos from TEST blocks. The MAIN accuracy test: scored once, never used to choose anything.
  fa     = the Mapillary validation photos (held-out areas). A FALSE-ALARM test: false boxes per 100 photos.
Everything is split by AREA (blocks of 2 x 2 cells, as in mapillary_sample.py), never by photo.
No image, label or weight is ever committed: data lives under CIVIX_PHOTO_DATA.
"""

import argparse
import csv
import hashlib
import json
import math
import random
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from common import DATA
from labelstudio_autosubmit import _boxes as canonical_boxes

CLASSES = ["pothole", "crack"]
LONG_EDGE = 1024
IOU_MATCH = 0.5
PHONE_SEED, TEST_SHARE, VAL_SHARE = "civix-phone-1", 0.30, 0.15
MLY_VAL_SEED = "civix-mly-val-1"
MIN_TEST_BLOCKS, MIN_TEST_BOXES = 3, 30
RDD_MAP = {0: "crack", 1: "crack", 2: "crack", 3: "pothole"}  # D00, D10, D20 -> crack, D40 -> pothole
WORK = DATA / "finetune"
MLY, PHONE = DATA / "mapillary", DATA / "phone"


# ---------------------------------------------------------------- safety
def require_data_drive(path):
    if not str(Path(path).resolve()).upper().startswith(str(DATA.resolve())[:2].upper()):
        raise SystemExit(f"Refusing to write outside the data drive: {path}")


# ---------------------------------------------------------------- Label Studio export
def image_stem(url):
    """'/data/local-files/?d=images/123.jpg' -> '123'; a plain file name works too."""
    query = parse_qs(urlparse(url).query)
    name = query["d"][0] if "d" in query else url
    return Path(unquote(name)).stem


def percent_to_yolo(x, y, w, h):
    """Label Studio percent box (top-left + size) -> normalised YOLO centre box, clipped to the image."""
    x1, y1 = max(0.0, x) / 100, max(0.0, y) / 100
    x2, y2 = min(100.0, x + w) / 100, min(100.0, y + h) / 100
    return ((x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1)


def load_auto_log(path):
    """The log written by labelstudio_autosubmit.py: {annotation id (str): {original_boxes, cancelled, ...}}."""
    if not path or not Path(path).exists():
        return {}
    return json.loads(Path(path).read_text(encoding="utf-8")).get("annotations", {})


def _utc(text):
    from datetime import datetime

    return datetime.fromisoformat(str(text).replace("Z", "+00:00"))


def touched_after_creation(annotation, seconds=2.0):
    """A person opened it and pressed Update/Submit: Label Studio moved updated_at past created_at."""
    try:
        return (_utc(annotation["updated_at"]) - _utc(annotation["created_at"])).total_seconds() > seconds
    except (KeyError, ValueError, TypeError):
        return False


def percent_boxes(result):
    """[(label, x, y, w, h)] in percent, rounded: what 'the same box' means when comparing two versions."""
    return [tuple(b) for b in canonical_boxes(result)]


def boxes_from_result(stem, result):
    boxes = []
    for item in result or []:
        if item.get("type") != "rectanglelabels":
            continue
        value = item["value"]
        label = value["rectanglelabels"][0]
        if label not in CLASSES:
            raise ValueError(f"{stem}: unknown label {label!r} (allowed: {CLASSES})")
        cx, cy, w, h = percent_to_yolo(value["x"], value["y"], value["width"], value["height"])
        if w >= 0.002 and h >= 0.002:
            boxes.append((CLASSES.index(label), cx, cy, w, h))
    return boxes


_YOLO = {}


def yolo_counts(tasks_file=None):
    """{image stem: number of YOLO boxes} from tasks_claude.json (what was imported into Label Studio)."""
    if not _YOLO:
        f = Path(tasks_file) if tasks_file else DATA / "mapillary" / "labelstudio" / "tasks_claude.json"
        for t in json.loads(f.read_text(encoding="utf-8")):
            n = sum(len(p.get("result", [])) for p in t.get("predictions", [])
                    if str(p.get("model_version", "")).startswith("yolo"))
            _YOLO[image_stem(t["data"]["image"])] = n
    return _YOLO


def parse_ls_export(path, auto_log=None):
    """Reviewed Label Studio JSON export -> {stem: item}.

    status 'ok'         a submitted annotation (an empty one means: no damage here)
           'skipped'    skipped/cancelled (unusable photo): never used
           'unreviewed' no annotation yet: never used
    Predictions (YOLO, claude-pass-1) are never labels. Annotations that labelstudio_autosubmit.py created
    from claude-pass-1 are found through its log (auto_log) and get a provenance:
      'human'              not in the log: a person made it. A person's annotation ALWAYS wins over an AI one.
      'human_edited_ai'    an AI annotation whose boxes a person changed: the person's version is used
      'ai_confirmed'       an AI annotation, boxes unchanged, but a person opened it and pressed Update
      'ai_unreviewed'      an AI annotation nobody has touched since it was created
    Without a log every annotation counts as human (the old behaviour)."""
    auto = auto_log if isinstance(auto_log, dict) else load_auto_log(auto_log)
    items = {}
    for task in json.loads(Path(path).read_text(encoding="utf-8")):
        data = task.get("data", {})
        stem = image_stem(data.get("image", ""))
        annos = task.get("annotations", [])
        ai = [a for a in annos if str(a.get("id")) in auto]
        human = [a for a in annos if str(a.get("id")) not in auto]
        human_done = [a for a in human if not a.get("was_cancelled")]
        ai_done = [a for a in ai if not a.get("was_cancelled")]
        chosen, provenance, reviewed = None, "human", True
        if human_done:
            status, chosen = "ok", human_done[-1]
        elif human:  # a person skipped it: that beats any AI annotation
            status = "skipped"
        elif ai:
            ref = (ai_done or ai)[-1]
            status, chosen = ("ok", ai_done[-1]) if ai_done else ("skipped", None)
            original = [tuple(b) for b in auto[str(ref["id"])].get("original_boxes", [])]
            changed = status == "ok" and percent_boxes(ref.get("result")) != original
            reviewed = touched_after_creation(ref)
            provenance = "human_edited_ai" if changed else ("ai_confirmed" if reviewed else "ai_unreviewed")
            reviewed = reviewed or changed
        else:
            status = "unreviewed"
        boxes = boxes_from_result(stem, chosen["result"]) if chosen else []
        preds = task.get("predictions", [])
        if preds and all(isinstance(p, dict) for p in preds):
            yolo_n = sum(len(p.get("result", [])) for p in preds
                         if str(p.get("model_version", "")).startswith("yolo"))
        else:  # the real JSON export lists only prediction ids: take the YOLO box count from the imported tasks
            yolo_n = yolo_counts().get(stem, 0)
        first_ai = auto.get(str(ai[0]["id"])) if ai else None
        items[stem] = {"stem": stem, "status": status, "boxes": boxes, "yolo_n": yolo_n,
                       "claude_skip": data.get("claude_tag") == "skip", "data": data, "provenance": provenance,
                       "reviewed": reviewed if annos else False, "audit": data.get("audit_set") == "audit",
                       "ai": ({"boxes": [tuple(b) for b in first_ai["original_boxes"]], "cancelled": first_ai["cancelled"]}
                              if first_ai else None),
                       "final_boxes": percent_boxes(chosen["result"]) if chosen else []}
    return items


def usable(item):
    """Reviewed, and not a photo Claude tagged 'skip' that the reviewer left empty
    (sky, magenta, blurred: a useless 'no damage' example that would flatter the false-alarm test)."""
    return item["status"] == "ok" and not (item["claude_skip"] and not item["boxes"])


def is_hard_negative(item):
    """The old YOLO fired here but a person says there is no damage: exactly what fine-tuning must unlearn."""
    return usable(item) and not item["boxes"] and item["yolo_n"] > 0


# ---------------------------------------------------------------- areas
def block_name(lat, lon):
    from mapillary_sample import block_of, cell_of

    return "{}_{}".format(*block_of(cell_of({"lat": float(lat), "lon": float(lon)})))


def load_mapillary_meta(sample_csv):
    with Path(sample_csv).open(newline="", encoding="utf-8") as f:
        return {r["id"]: {"split": r["split"], "block": r["block"], "sequence": r["sequence_id"]}
                for r in csv.DictReader(f)}


def phone_split(block, mly_train_blocks, mly_val_blocks, seed=PHONE_SEED):
    """Area rule for phone photos. A block where Mapillary photos already train the model can only be
    train (otherwise the 'unseen area' test would not be unseen). A Mapillary-validation block is
    already held out, so it is test. New blocks are assigned by a seeded hash of the block name, so
    adding more photos later never moves an existing block."""
    if block in mly_train_blocks:
        return "train"
    if block in mly_val_blocks:
        return "test"
    h = int(hashlib.sha1(f"{seed}:{block}".encode()).hexdigest(), 16) % 1000 / 1000
    return "test" if h < TEST_SHARE else "val" if h < TEST_SHARE + VAL_SHARE else "train"


# ---------------------------------------------------------------- phone photos
def exif_gps_and_date(img):
    """(lat, lon) or None, and 'YYYY-MM-DD' or ''. Reads the original's EXIF once."""
    exif = img.getexif()
    gps = exif.get_ifd(0x8825)

    def deg(value, ref):
        d, m, s = (float(v) for v in value)
        out = d + m / 60 + s / 3600
        return -out if str(ref).upper() in ("S", "W") else out

    where = None
    if gps and 2 in gps and 4 in gps:
        where = (deg(gps[2], gps.get(1, "N")), deg(gps[4], gps.get(3, "E")))
    raw = exif.get_ifd(0x8769).get(0x9003) or exif.get(306) or ""
    return where, (raw[:10].replace(":", "-") if raw else "")


PHOTO_SUFFIXES = (".jpg", ".jpeg", ".png", ".heic", ".heif")


def register_heif():
    """Let Pillow open iPhone/Android HEIC files. False if pillow-heif is not installed."""
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
        return True
    except ImportError:
        return False


def strip_copy(src, dst):
    """Upright, at most 1024 px on the long side, no EXIF (so no GPS) at all."""
    from PIL import Image, ImageOps

    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((LONG_EDGE, LONG_EDGE))
        im.save(dst, "JPEG", quality=92)  # no exif= argument: nothing is carried over


def cmd_strip(args):
    require_data_drive(args.originals)
    require_data_drive(args.out)
    from PIL import Image

    meta = load_mapillary_meta(MLY / "sample.csv")
    train_b = {m["block"] for m in meta.values() if m["split"] == "train"}
    val_b = {m["block"] for m in meta.values() if m["split"] == "val"}
    manual = {}
    notes = Path(args.originals) / "manual_blocks.csv"  # optional: file,block for photos without GPS
    if notes.exists():
        with notes.open(newline="", encoding="utf-8") as f:
            manual = {r["file"]: r["block"] for r in csv.DictReader(f)}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in Path(args.originals).iterdir() if p.suffix.lower() in PHOTO_SUFFIXES)
    if any(p.suffix.lower() in (".heic", ".heif") for p in files) and not register_heif():
        raise SystemExit("HEIC files found but pillow-heif is not installed in this environment.")
    rows, skipped, taken = [], [], set()
    for src in files:
        with Image.open(src) as im:
            where, date = exif_gps_and_date(im)
        block = block_name(*where) if where else manual.get(src.name, "")
        if not block:
            skipped.append(src.name)
            continue
        name = f"{src.stem}.jpg" if f"{src.stem}.jpg" not in taken else f"{src.stem}_{src.suffix[1:].lower()}.jpg"
        taken.add(name)  # IMG_1.heic and IMG_1.jpg must not overwrite each other
        dst = out / name
        strip_copy(src, dst)
        rows.append({"file": dst.name, "original": src.name, "lat": where[0] if where else "", "lon": where[1] if where else "",
                     "block": block, "date": date, "split": phone_split(block, train_b, val_b)})
    manifest = Path(args.manifest)
    with manifest.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["file", "original", "lat", "lon", "block", "date", "split"])
        w.writeheader()
        w.writerows(rows)
    print(json.dumps({"photos": len(rows), "blocks": len({r["block"] for r in rows}),
                      "per_split": dict(Counter(r["split"] for r in rows)),
                      "no_gps_no_manual_block_skipped": skipped}, indent=2))


# ---------------------------------------------------------------- audit of the AI labels
AUDIT_START, AUDIT_END = "<!-- audit:start -->", "<!-- audit:end -->"
AUTO_LOG = DATA / "mapillary" / "labelstudio" / "autosubmit_log.json"


def audit_status(items):
    """How far the person has got through the audit sample (the tasks tagged audit_set=audit)."""
    rows = [i for i in items.values() if i["audit"]]
    return {"audit_tasks": len(rows), "reviewed": sum(1 for i in rows if i["reviewed"]),
            "corrected_by_person": sum(1 for i in rows if i["provenance"] == "human_edited_ai" or
                                       (i["provenance"] == "human" and i["ai"] is not None)),
            "not_yet_reviewed": sum(1 for i in rows if not i["reviewed"])}


def wilson(k, n, z=1.96):
    """95% interval for a share k/n (honest about small samples)."""
    if n == 0:
        return None
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)]


def _xyxy(b):
    label, x, y, w, h = b
    return (label, x / 100, y / 100, (x + w) / 100, (y + h) / 100)


def _category(skipped, boxes):
    return "skip" if skipped else ("damage" if boxes else "no_damage")


def audit_agreement(items):
    """Compare Claude's original label with the person's final label on the REVIEWED audit photos.
    Photos nobody has opened and updated are excluded (an untouched copy would look like perfect agreement).
    Photo level: same category (damage / no damage / skip). Box level: only photos neither side skipped; a box
    is kept if the person's version has a box of the same class with IoU >= 0.5."""
    rows = [i for i in items.values() if i["audit"] and i["ai"] is not None]
    reviewed = [i for i in rows if i["reviewed"]]
    pairs, totals, by_split = [], {c: [0, 0, 0] for c in CLASSES}, defaultdict(lambda: [0, 0])
    for i in reviewed:
        ai_cat = _category(i["ai"]["cancelled"], i["ai"]["boxes"])
        final_cat = _category(i["status"] == "skipped", i["final_boxes"])
        pairs.append((ai_cat, final_cat))
        split = i["data"].get("split", "?")
        by_split[split][0] += ai_cat == final_cat
        by_split[split][1] += 1
        if ai_cat != "skip" and final_cat != "skip":
            got = match_photo([_xyxy(b) for b in i["final_boxes"]], [(*_xyxy(b)[:1], 1.0, *_xyxy(b)[1:]) for b in i["ai"]["boxes"]], 0.0)
            for c in CLASSES:
                totals[c] = [a + b for a, b in zip(totals[c], got[c])]
    agree = sum(a == b for a, b in pairs)
    both = [(a, b) for a, b in pairs if a != "skip" and b != "skip"]
    overall = prf(*(sum(totals[c][k] for c in CLASSES) for k in range(3)))
    return {"audit_tasks": len(rows), "reviewed": len(reviewed), "not_reviewed_excluded": len(rows) - len(reviewed),
            "corrected_by_person": sum(1 for i in reviewed if i["provenance"] in ("human_edited_ai", "human")),
            "photo_level": {"n": len(pairs), "same_category": agree,
                            "agreement": (agree / len(pairs)) if pairs else None, "agreement_95ci": wilson(agree, len(pairs)),
                            "damage_vs_no_damage_agreement": (sum(a == b for a, b in both) / len(both)) if both else None,
                            "pairs": dict(Counter(f"{a} -> {b}" for a, b in pairs)),
                            "by_split": {k: {"same": v[0], "n": v[1]} for k, v in by_split.items()}},
            "box_level": {"photos": len(both), "claude_boxes": overall["tp"] + overall["fp"], "person_boxes": overall["tp"] + overall["fn"],
                          "kept": overall["tp"], "removed_by_person": overall["fp"], "added_by_person": overall["fn"],
                          "share_of_claude_boxes_kept": overall["precision"], "share_of_person_boxes_found_by_claude": overall["recall"],
                          "f1": overall["f1"], "per_class": {c: prf(*totals[c]) for c in CLASSES}}}


def _pct(x):
    return "n/a" if x is None else f"{100 * x:.0f}%"


def audit_markdown(result, when):
    p, b = result["photo_level"], result["box_level"]
    lines = [AUDIT_START, "## Audit of Claude's labels (first-pass, claude-pass-1)", "",
             f"Checked on {when} by a person, on a seeded random sample of the AI-labelled photos. Claude's labels were "
             "submitted unchanged as annotations marked AI-generated; the person then opened each audit photo and corrected "
             "or confirmed it. Only photos the person actually opened and pressed Update on count.", "",
             f"- Audit photos: {result['audit_tasks']}; reviewed: {result['reviewed']}; "
             f"not reviewed (excluded): {result['not_reviewed_excluded']}; changed by the person: {result['corrected_by_person']}.",
             f"- **Photo level** (same call: damage / no damage / skip): {p['same_category']} of {p['n']} = {_pct(p['agreement'])}"
             f" (95% interval {p['agreement_95ci']}). Damage vs no damage only: {_pct(p['damage_vs_no_damage_agreement'])}.",
             f"- **Box level** ({b['photos']} photos where neither side skipped; a box matches at IoU >= 0.5 with the same class): "
             f"Claude drew {b['claude_boxes']} boxes, the person's final version has {b['person_boxes']}; "
             f"{b['kept']} agree, {b['removed_by_person']} removed by the person, {b['added_by_person']} added. "
             f"Share of Claude's boxes kept: {_pct(b['share_of_claude_boxes_kept'])}; share of the person's boxes Claude found: "
             f"{_pct(b['share_of_person_boxes_found_by_claude'])}; box F1: {_pct(b['f1'])}.",
             f"- Photo-level pairs (Claude -> person): {p['pairs']}.", "",
             "Limits: the sample is small, photos with boxes were deliberately over-sampled, and the 'no damage' and "
             "'skip' labels were audited only on the part that fell in the sample. The rest of the AI labels are unaudited.",
             AUDIT_END]
    return "\n".join(lines) + "\n"


def update_markdown_section(path, text):
    """Replace the audit section in a markdown file (or append it); nothing else in the file changes."""
    path = Path(path)
    body = path.read_text(encoding="utf-8") if path.exists() else ""
    if AUDIT_START in body and AUDIT_END in body:
        head, rest = body.split(AUDIT_START, 1)
        tail = rest.split(AUDIT_END, 1)[1].lstrip("\n")
        body = head + text + ("\n" + tail if tail else "")
    else:
        body = body.rstrip("\n") + "\n\n" + text
    path.write_text(body, encoding="utf-8")


def cmd_audit(args):
    from datetime import date

    items = parse_ls_export(args.export, args.auto_log)
    status = audit_status(items)
    print(json.dumps(status, indent=2))
    if status["audit_tasks"] == 0:
        raise SystemExit("No task is tagged audit_set=audit in this export: nothing to report.")
    result = audit_agreement(items)
    print(json.dumps(result, indent=2))
    if result["reviewed"] == 0:
        raise SystemExit("No audit photo has been opened and updated yet. Not writing a report.")
    if args.dry:
        return
    out = Path(args.results) / "audit_agreement.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    update_markdown_section(args.report, audit_markdown(result, date.today().isoformat()))
    print(f"wrote {out} and the audit section of {args.report}")


# ---------------------------------------------------------------- prepare
def load_extra_normals(path):
    """Extra Mapillary photos picked as 'normal road, no damage' (AI-picked, unchecked).
    CSV columns: file, mapillary_image_id, lat, lon, sequence_id. They can only ever be train (or held-out val
    with their whole area); a photo in a false-alarm block or sequence is refused as a LEAK."""
    with Path(path).open(newline="", encoding="utf-8") as f:
        return [{"file": r["file"], "id": r["mapillary_image_id"], "block": block_name(r["lat"], r["lon"]),
                 "sequence": r["sequence_id"]} for r in csv.DictReader(f)]


def mly_val_holdout(entries, share, seed=MLY_VAL_SEED):
    """Move whole Mapillary TRAIN blocks to val when no phone validation photos exist.

    Blocks are chosen by a seeded hash of the block name (a fixed rule, never a hand-picked photo); a block
    that holds phone photos stays train (a phone block has one role). A Mapillary sequence that would then
    sit in both val and train is cut on the train side: those train photos are DROPPED (not moved), so no
    block or sequence feeds two roles. Changes `entries` in place; returns (val blocks, dropped names)."""
    if share <= 0:
        return set(), []
    mly = [e for e in entries if e["name"].startswith(("m_", "x_")) and e["split"] == "train"]
    phone_blocks = {e["block"] for e in entries if e["name"].startswith("p_")}
    held = set()
    for blk in {e["group"] for e in mly} - phone_blocks:
        if int(hashlib.sha1(f"{seed}:{blk}".encode()).hexdigest(), 16) % 1000 / 1000 < share:
            held.add(blk)
    for e in mly:
        if e["group"] in held:
            e["split"] = "val"
    val_seq = {e["sequence"] for e in mly if e["split"] == "val" and e["sequence"]}
    dropped = [e["name"] for e in mly if e["split"] == "train" and e["sequence"] in val_seq]
    gone = set(dropped)
    entries[:] = [e for e in entries if e["name"] not in gone]
    return held, dropped


def plan(mly_items, mly_meta, phone_items, phone_rows, hardneg_repeat=3, extra_normals=(), mly_val_share=0.0):
    """Decide where every usable photo goes. Pure function: no files are touched.

    Returns a list of entries {src, name, split, group, boxes, hard}. Raises SystemExit on any leak."""
    entries = []
    for stem, item in mly_items.items():
        if not usable(item):
            continue
        meta = mly_meta.get(stem)
        if meta is None:
            continue
        entries.append({"src": MLY / "images" / f"{stem}.jpg", "name": f"m_{stem}", "split": "train" if meta["split"] == "train" else "fa",
                        "group": meta["block"], "sequence": meta["sequence"], "boxes": item["boxes"], "hard": is_hard_negative(item),
                        "provenance": item["provenance"]})
    by_file = {r["file"]: r for r in phone_rows}
    for stem, item in phone_items.items():
        row = by_file.get(f"{stem}.jpg")
        if row is None or not usable(item):
            continue
        entries.append({"src": PHONE / "images_nogps" / row["file"], "name": f"p_{stem}", "split": row["split"],
                        "group": f"{row['block']}|{row['date']}", "block": row["block"], "sequence": "",
                        "boxes": item["boxes"], "hard": False, "provenance": item["provenance"]})
    known = {e["name"] for e in entries}
    for x in extra_normals:
        if f"m_{x['id']}" in known or x["id"] in mly_meta:
            continue  # already in the reviewed sample: the reviewed label wins
        entries.append({"src": MLY / "extra_areas" / "normal_upload" / x["file"], "name": f"x_{x['id']}", "split": "train",
                        "group": x["block"], "sequence": x["sequence"], "boxes": [], "hard": False,
                        "provenance": "ai_unreviewed"})
    _, dropped = mly_val_holdout(entries, mly_val_share)
    if dropped:
        print(f"--mly-val-share: {len(dropped)} train photos dropped because their Mapillary sequence also runs through a val block")
    check_no_leak(entries, mly_meta)
    for e in entries:
        e["repeat"] = hardneg_repeat if (e["hard"] and e["split"] == "train") else 1
    return entries


def check_no_leak(entries, mly_meta):
    """Fail loudly if an area (block) or a Mapillary sequence feeds two different roles."""
    names = [e["name"] for e in entries]
    if len(names) != len(set(names)):
        raise SystemExit("LEAK: the same photo appears twice.")
    mly = [e for e in entries if e["name"].startswith(("m_", "x_"))]
    train_seq = {e["sequence"] for e in mly if e["split"] == "train"}
    train_blk = {e["group"] for e in mly if e["split"] == "train"}
    for e in mly:
        if e["split"] in ("fa", "val") and (e["sequence"] in train_seq or e["group"] in train_blk):
            raise SystemExit(f"LEAK: Mapillary {e['split']} photo {e['name']} shares a block or sequence with training photos.")
    val_seq = {e["sequence"] for e in mly if e["split"] == "val"}
    val_blk = {e["group"] for e in mly if e["split"] == "val"}
    for e in mly:
        if e["split"] == "fa" and (e["sequence"] in val_seq or e["group"] in val_blk):
            raise SystemExit(f"LEAK: Mapillary false-alarm photo {e['name']} shares a block or sequence with val photos.")
    phone = [e for e in entries if e["name"].startswith("p_")]
    roles = defaultdict(set)
    for e in phone:
        roles[e["block"]].add(e["split"])
    bad = {b: r for b, r in roles.items() if len(r) > 1}
    if bad:
        raise SystemExit(f"LEAK: phone blocks used for more than one role: {bad}")
    mly_train_blocks = {m["block"] for m in mly_meta.values() if m["split"] == "train"}
    held = {b for b, r in roles.items() if r & {"val", "test"}}
    if held & mly_train_blocks:
        raise SystemExit(f"LEAK: phone val/test blocks also hold Mapillary training photos: {sorted(held & mly_train_blocks)}")


def summarise(entries):
    out = {}
    for split in ("train", "val", "test", "fa"):
        es = [e for e in entries if e["split"] == split]
        boxes = Counter(CLASSES[b[0]] for e in es for b in e["boxes"])
        out[split] = {"photos": len(es), "photos_with_damage": sum(1 for e in es if e["boxes"]), "boxes": dict(boxes),
                      "negatives": sum(1 for e in es if not e["boxes"]), "hard_negatives": sum(1 for e in es if e["hard"]),
                      "groups": len({e["group"] for e in es}), "blocks": len({e.get("block", e["group"]) for e in es}),
                      "label_provenance": dict(Counter(e.get("provenance", "human") for e in es))}
    return out


def warnings_for(summary):
    notes = []
    if summary["val"]["photos"] == 0:
        notes.append("no phone VAL photos: nothing to choose the confidence cut-off or checkpoint with")
    else:
        vprov = summary["val"].get("label_provenance", {})
        vai = vprov.get("ai_unreviewed", 0) + vprov.get("ai_confirmed", 0)
        if vai:
            notes.append(f"{vai} of {summary['val']['photos']} val labels are AI-generated: the checkpoint and cut-off are "
                         f"chosen against AI labels ({summary['val']['photos_with_damage']} val photos with damage)")
    test = summary["test"]
    if test["blocks"] < MIN_TEST_BLOCKS or sum(test["boxes"].values()) < MIN_TEST_BOXES:
        notes.append(f"phone TEST is small ({test['blocks']} blocks, {sum(test['boxes'].values())} boxes; want >= "
                     f"{MIN_TEST_BLOCKS} blocks and >= {MIN_TEST_BOXES} boxes): scores will be very noisy")
    if summary["fa"]["photos"] == 0:
        notes.append("no reviewed Mapillary validation photos: no false-alarm test")
    for split, what in (("test", "the phone test"), ("fa", "the false-alarm test"), ("train", "training")):
        prov = summary[split].get("label_provenance", {})
        ai = prov.get("ai_unreviewed", 0) + prov.get("ai_confirmed", 0)
        if ai:
            notes.append(f"{ai} of {summary[split]['photos']} {what} labels are AI-generated (claude-pass-1); "
                         f"only {prov.get('ai_confirmed', 0)} were opened and confirmed by a person, "
                         f"{prov.get('human_edited_ai', 0)} were corrected by a person")
    return notes


def write_label(path, boxes):
    path.write_text("".join(f"{c} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}\n" for c, cx, cy, w, h in boxes), encoding="utf-8")


def materialise(entries, out):
    """Copy images and write labels + train.txt + data.yaml + manifest.json under <out>."""
    out = Path(out)
    for e in entries:
        folder_i, folder_l = out / "images" / e["split"], out / "labels" / e["split"]
        folder_i.mkdir(parents=True, exist_ok=True)
        folder_l.mkdir(parents=True, exist_ok=True)
        shutil.copy2(e["src"], folder_i / f"{e['name']}.jpg")
        write_label(folder_l / f"{e['name']}.txt", e["boxes"])
    lines = []
    for e in entries:
        if e["split"] == "train":
            lines += [str((out / "images" / "train" / f"{e['name']}.jpg").as_posix())] * e["repeat"]
    (out / "train.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "data.yaml").write_text(
        f"path: {out.as_posix()}\ntrain: train.txt\nval: images/val\nnames:\n" + "".join(f"  {i}: {n}\n" for i, n in enumerate(CLASSES)),
        encoding="utf-8")
    summary = summarise(entries)
    (out / "manifest.json").write_text(json.dumps(
        {"summary": summary, "warnings": warnings_for(summary),
         "entries": [{"name": e["name"], "split": e["split"], "group": e["group"], "hard": e["hard"]} for e in entries]},
        indent=2), encoding="utf-8")
    return summary


def cmd_prepare(args):
    out = WORK / args.name
    require_data_drive(out)
    mly_items = parse_ls_export(args.mapillary_export, args.auto_log)
    mly_meta = load_mapillary_meta(MLY / "sample.csv")
    phone_items, phone_rows = {}, []
    if args.phone_export:
        phone_items = parse_ls_export(args.phone_export, args.phone_auto_log)
        with Path(args.phone_manifest).open(newline="", encoding="utf-8") as f:
            phone_rows = list(csv.DictReader(f))
    extras = load_extra_normals(args.extra_normals) if args.extra_normals else []
    entries = plan(mly_items, mly_meta, phone_items, phone_rows, args.hardneg_repeat, extras, args.mly_val_share)
    summary = summarise(entries)
    audit = audit_status(mly_items)
    print(json.dumps({"summary": summary, "warnings": warnings_for(summary), "audit_of_ai_labels": audit,
                      "reviewed_mapillary": Counter(i["status"] for i in mly_items.values())}, indent=2))
    if audit["audit_tasks"] and audit["not_yet_reviewed"]:
        msg = f"{audit['not_yet_reviewed']} of {audit['audit_tasks']} audit photos have not been opened and updated yet"
        if args.require_audit:
            raise SystemExit(f"Not preparing: {msg}. (--require-audit)")
        print(f"WARNING: {msg}. Where you changed an AI label, your version is used; the rest is still the AI label.")
    if summary["val"]["photos"] == 0:
        raise SystemExit("Not preparing: no phone VAL photos yet. Waiting for the phone photos "
                         "(or use --mly-val-share to hold out whole Mapillary areas as val).")
    if args.dry:
        return
    if out.exists():
        raise SystemExit(f"{out} already exists; choose a new --name (nothing is overwritten).")
    materialise(entries, out)
    print(f"dataset written to {out}")


# ---------------------------------------------------------------- train
def stage_settings(stage, name, args):
    """Run settings for the two stages (kept as plain data so it can be tested).

    YOLO11n layers 0-10 are the backbone, 11+ the neck and head. freeze=N freezes layers 0..N-1.
      stage 1: freeze=10 -> only the last backbone layer, the neck and the new 2-class head learn.
      stage 2: freeze=5  -> the last two backbone stages (layers 5-10) also learn, at a lower learning rate,
               starting from the stage-1 result."""
    base = DATA / "runs" / "yolo"
    if stage == 1:
        return {"weights": args.weights, "run": f"ft_{name}_s1", "freeze": args.s1_freeze, "lr0": args.s1_lr0,
                "epochs": args.s1_epochs}
    return {"weights": str(base / f"ft_{name}_s1" / "weights" / "best.pt"), "run": f"ft_{name}_s2",
            "freeze": args.s2_freeze, "lr0": args.s2_lr0, "epochs": args.s2_epochs}


def cmd_train(args):
    from train_rdd import MIN_FREE_GB, RUNS, add_ram_guard, configure, free_gb, keep_awake

    data = WORK / args.name / "data.yaml"
    if not data.exists():
        raise SystemExit(f"{data} not found: run 'prepare' first.")
    cfg = stage_settings(args.stage, args.name, args)
    if not Path(cfg["weights"]).exists():
        raise SystemExit(f"{cfg['weights']} not found" + (": run --stage 1 first." if args.stage == 2 else "."))
    configure()
    keep_awake()
    if free_gb() < MIN_FREE_GB:
        raise SystemExit(f"Only {free_gb():.2f} GB RAM free (need {MIN_FREE_GB}).")
    from ultralytics import YOLO

    model = YOLO(cfg["weights"])  # stage 1: 4-class RDD weights, head rebuilt for 2 classes; stage 2: the stage-1 model
    add_ram_guard(model)
    device = 0 if args.device == "0" else args.device
    model.train(data=str(data), imgsz=640, epochs=cfg["epochs"], batch=args.batch, workers=args.workers,
                amp=device != "cpu", device=device,
                project=str(RUNS), name=cfg["run"], exist_ok=False, save_period=1, lr0=cfg["lr0"], freeze=cfg["freeze"],
                seed=42, deterministic=False, patience=args.patience, plots=True, cache=False)


# ---------------------------------------------------------------- scoring (pure functions)
def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def match_photo(gt, preds, conf):
    """gt [(cls,x1,y1,x2,y2)], preds [(cls,score,x1,y1,x2,y2)] -> {cls: [tp, fp, fn]} at this cut-off.
    Greedy by score; a prediction is right only if it overlaps a still-unmatched box of the same class by IoU >= 0.5."""
    out = {c: [0, 0, 0] for c in CLASSES}
    for cls in CLASSES:
        truth = [g[1:] for g in gt if g[0] == cls]
        used = [False] * len(truth)
        for p in sorted((p for p in preds if p[0] == cls and p[1] >= conf), key=lambda p: -p[1]):
            best, best_i = IOU_MATCH, -1
            for i, g in enumerate(truth):
                if not used[i] and iou(p[2:], g) >= best:
                    best, best_i = iou(p[2:], g), i
            if best_i >= 0:
                used[best_i] = True
                out[cls][0] += 1
            else:
                out[cls][1] += 1
        out[cls][2] += used.count(False)
    return out


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else (0.0 if tp + fp + fn else None)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": p, "recall": r, "f1": f}


def score(photos, conf):
    """photos {name: {'gt', 'preds'}} -> per-class and overall precision/recall/F1 (None when undefined)."""
    total = {c: [0, 0, 0] for c in CLASSES}
    for ph in photos.values():
        for c, v in match_photo(ph["gt"], ph["preds"], conf).items():
            total[c] = [a + b for a, b in zip(total[c], v)]
    out = {c: prf(*total[c]) for c in CLASSES}
    out["overall"] = prf(*(sum(total[c][i] for c in CLASSES) for i in range(3)))
    return out


def choose_conf(photos, grid=None):
    """Cut-off with the best overall F1 on the VAL photos (ties go to the higher cut-off). None if val has no damage."""
    grid = grid or [round(0.05 * k, 2) for k in range(1, 19)]
    if not any(ph["gt"] for ph in photos.values()):
        return None
    best = max(grid, key=lambda c: ((score(photos, c)["overall"]["f1"] or 0.0), c))
    return best


def pick_by_val(val_f1):
    """Name of the model with the best phone-VAL F1 (None counts as 0). Ties go to the earlier (simpler) model.
    Only val is allowed to choose: the test numbers are reported afterwards and decide nothing."""
    best = None
    for name, f1 in val_f1.items():
        if best is None or (f1 or 0.0) > (val_f1[best] or 0.0):
            best = name
    return best


def false_alarms(photos, conf):
    """False boxes per 100 photos (a box is false if it matches no reviewed box of its class)."""
    fp = sum(sum(v[1] for v in match_photo(ph["gt"], ph["preds"], conf).values()) for ph in photos.values())
    n = len(photos)
    return {"photos": n, "false_boxes": fp, "per_100_photos": (100 * fp / n) if n else None}


def bootstrap_f1(photos, groups, conf, n=1000, seed=7):
    """95% interval for overall F1, resampling whole groups (block+date), because photos in a group are not independent."""
    per = defaultdict(lambda: [0, 0, 0])
    for name, ph in photos.items():
        for v in match_photo(ph["gt"], ph["preds"], conf).values():
            per[groups[name]] = [a + b for a, b in zip(per[groups[name]], v)]
    keys, rng, f1s = sorted(per), random.Random(seed), []
    if not keys:
        return None
    for _ in range(n):
        tp = fp = fn = 0
        for k in (rng.choice(keys) for _ in keys):
            tp, fp, fn = tp + per[k][0], fp + per[k][1], fn + per[k][2]
        f1s.append(prf(tp, fp, fn)["f1"] or 0.0)
    f1s.sort()
    return {"low": f1s[int(0.025 * n)], "high": f1s[min(n - 1, int(0.975 * n))], "groups": len(keys)}


# ---------------------------------------------------------------- evaluate
def read_truth(label_file):
    out = []
    if label_file.exists():
        for line in label_file.read_text().splitlines():
            c, cx, cy, w, h = line.split()
            out.append((CLASSES[int(c)], float(cx) - float(w) / 2, float(cy) - float(h) / 2, float(cx) + float(w) / 2, float(cy) + float(h) / 2))
    return out


def predict_photos(model, folder, names, agnostic=True, device=0):
    """Run a model on every photo in a folder at a very low cut-off; keep all boxes for later filtering."""
    files = sorted(folder.glob("*.jpg"))
    out = {}
    for start in range(0, len(files), 16):
        batch = files[start:start + 16]
        for f, res in zip(batch, model.predict([str(p) for p in batch], imgsz=640, conf=0.05, agnostic_nms=agnostic,
                                               device=device, verbose=False)):
            preds = []
            for box, c, s in zip(res.boxes.xyxyn.tolist(), res.boxes.cls.tolist(), res.boxes.conf.tolist()):
                name = names.get(int(c))
                if name:
                    preds.append((name, float(s), *box))
            out[f.stem] = preds
    return out


def cmd_evaluate(args):
    from train_rdd import RUNS, configure

    configure()
    from ultralytics import YOLO

    ds = WORK / args.name
    manifest = json.loads((ds / "manifest.json").read_text(encoding="utf-8"))
    groups = {e["name"]: e["group"] for e in manifest["entries"]}
    weights = {"rdd_base (cracks merged)": (RUNS / "rdd_base" / "weights" / "best.pt", RDD_MAP),
               f"ft_{args.name}_s1 (head only)": (RUNS / f"ft_{args.name}_s1" / "weights" / "best.pt", None),
               f"ft_{args.name}_s2 (last stages unfrozen)": (RUNS / f"ft_{args.name}_s2" / "weights" / "best.pt", None)}
    report = {"dataset": args.name, "warnings": manifest["warnings"], "summary": manifest["summary"], "models": {},
              "val_source": ("Mapillary held-out areas (AI labels)" if any(e["split"] == "val" and e["name"][:2] in ("m_", "x_")
                             for e in manifest["entries"]) else "phone")}
    cache = {}
    for label, (path, names) in weights.items():
        if not path.exists():
            report["models"][label] = {"missing": str(path)}
            continue
        model = YOLO(str(path))
        names = names or {int(k): v for k, v in model.names.items()}
        sets = {}
        for split in ("val", "test", "fa"):
            folder = ds / "images" / split
            preds = predict_photos(model, folder, names, device=0 if args.device == "0" else args.device) if folder.exists() else {}
            sets[split] = {s: {"gt": read_truth(ds / "labels" / split / f"{s}.txt"), "preds": p} for s, p in preds.items()}
        conf = choose_conf(sets["val"])
        cache[label] = (sets, conf)
        val = score(sets["val"], conf or 0.25)["overall"]
        report["models"][label] = {"conf_chosen_on_phone_val": conf, "phone_val_overall": val}
    trained = [l for l in cache if l.startswith("ft_")]
    chosen = pick_by_val({l: report["models"][l]["phone_val_overall"]["f1"] for l in trained}) if trained else None
    report["fine_tuned_model_chosen_on_phone_val"] = chosen
    # Test and false-alarm numbers only for the baseline and the val-chosen model, so the test cannot steer the choice.
    for label in [l for l in cache if l.startswith("rdd_base")] + ([chosen] if chosen else []):
        sets, conf = cache[label]
        for c in ([conf] if conf else []) + [0.25]:
            report["models"][label][f"at_conf_{c}"] = {
                "phone_test": score(sets["test"], c), "phone_test_f1_95ci": bootstrap_f1(sets["test"], groups, c),
                "mapillary_false_alarms": false_alarms(sets["fa"], c)}
    out = Path(__file__).parent / "results" / f"finetune_{args.name}_metrics.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("strip")
    s.add_argument("--originals", default=str(PHONE / "originals"))
    s.add_argument("--out", default=str(PHONE / "images_nogps"))
    s.add_argument("--manifest", default=str(PHONE / "phone_manifest.csv"))
    p = sub.add_parser("prepare")
    p.add_argument("--name", required=True)
    p.add_argument("--mapillary-export", required=True)
    p.add_argument("--phone-export")
    p.add_argument("--phone-auto-log", help="AI log of the phone export (phone_ai_log.json). Without it every phone annotation counts as human-made")
    p.add_argument("--phone-manifest", default=str(PHONE / "phone_manifest.csv"))
    p.add_argument("--hardneg-repeat", type=int, default=3)
    p.add_argument("--dry", action="store_true", help="print the counts and checks, write nothing")
    p.add_argument("--auto-log", default=str(AUTO_LOG), help="log written by labelstudio_autosubmit.py (finds the AI annotations)")
    p.add_argument("--require-audit", action="store_true", help="refuse to prepare until every audit photo has been reviewed")
    p.add_argument("--extra-normals", help="CSV of extra AI-picked normal Mapillary photos (file, mapillary_image_id, lat, lon, "
                   "sequence_id); images in mapillary/extra_areas/normal_upload")
    p.add_argument("--mly-val-share", type=float, default=0.0,
                   help="hold out this share of whole Mapillary train areas as val (only while there are no phone val photos)")
    a = sub.add_parser("audit")
    a.add_argument("--export", required=True, help="Label Studio JSON export of the review project (after you did the audit)")
    a.add_argument("--auto-log", default=str(AUTO_LOG))
    a.add_argument("--report", default=str(Path(__file__).parent / "RDD_BASELINE.md"))
    a.add_argument("--results", default=str(Path(__file__).parent / "results"))
    a.add_argument("--dry", action="store_true", help="print the agreement, do not write the report")
    t = sub.add_parser("train")
    t.add_argument("--name", required=True)
    t.add_argument("--stage", type=int, choices=[1, 2], required=True, help="1: head only; 2: unfreeze last backbone stages")
    t.add_argument("--s1-epochs", type=int, default=40)
    t.add_argument("--s1-freeze", type=int, default=10, help="stage 1 freezes layers 0..N-1 (backbone is 0-10)")
    t.add_argument("--s1-lr0", type=float, default=0.002)
    t.add_argument("--s2-epochs", type=int, default=30)
    t.add_argument("--s2-freeze", type=int, default=5, help="stage 2 freezes layers 0..N-1: 5 unfreezes layers 5-10")
    t.add_argument("--s2-lr0", type=float, default=0.0005)
    t.add_argument("--batch", type=int, default=8)
    t.add_argument("--workers", type=int, default=1, help="1: each Windows worker costs ~1.9 GB RAM")
    t.add_argument("--patience", type=int, default=15)
    t.add_argument("--device", default="0", help="0 = first GPU; cpu = no GPU (slow, no mixed precision)")
    t.add_argument("--weights", default=str(DATA / "runs" / "yolo" / "rdd_base" / "weights" / "best.pt"), help="stage 1 start")
    e = sub.add_parser("evaluate")
    e.add_argument("--name", required=True)
    e.add_argument("--device", default="0", help="0 = first GPU; cpu = no GPU")
    args = parser.parse_args()
    {"strip": cmd_strip, "prepare": cmd_prepare, "audit": cmd_audit, "train": cmd_train, "evaluate": cmd_evaluate}[args.cmd](args)


if __name__ == "__main__":
    main()
