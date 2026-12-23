"""Focused tests for finetune_kathmandu.py (no GPU, no real data). Run: timeout 120 python -m unittest test_finetune_kathmandu"""

import csv
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

import finetune_kathmandu as ft


def task(stem, boxes=None, cancelled=False, claude_skip=False, yolo=0, annotated=True):
    result = [{"type": "rectanglelabels", "value": {"x": x, "y": y, "width": w, "height": h, "rectanglelabels": [lab]}}
              for lab, x, y, w, h in (boxes or [])]
    t = {"data": {"image": f"/data/local-files/?d=images/{stem}.jpg", "claude_tag": "skip" if claude_skip else "ok"}}
    if annotated:
        t["annotations"] = [{"result": result, "was_cancelled": cancelled}]
    if yolo:
        t["predictions"] = [{"model_version": "yolo-rdd-base-conf0.15", "result": [{}] * yolo},
                            {"model_version": "claude-pass-1", "result": [{}] * 5}]
    return t


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def export(self, tasks):
        p = self.tmp / f"export{len(list(self.tmp.glob('export*.json')))}.json"
        p.write_text(json.dumps(tasks))
        return p


class ExportTests(Base):
    def test_percent_box_becomes_normalised_yolo_and_is_clipped(self):
        cx, cy, w, h = ft.percent_to_yolo(10, 20, 20, 40)
        self.assertEqual((round(cx, 3), round(cy, 3), round(w, 3), round(h, 3)), (0.2, 0.4, 0.2, 0.4))
        cx, cy, w, h = ft.percent_to_yolo(90, 90, 30, 30)  # runs off the image
        self.assertEqual((round(w, 3), round(h, 3)), (0.1, 0.1))
        self.assertTrue(cx <= 1 and cy <= 1)

    def test_only_people_count_skips_and_unreviewed_are_excluded(self):
        items = ft.parse_ls_export(self.export([
            task("a", [("pothole", 10, 10, 10, 10)]),
            task("b"),                      # submitted empty = a real "no damage"
            task("c", cancelled=True),      # skipped by the reviewer
            task("d", annotated=False),     # not reviewed yet
        ]))
        self.assertEqual(items["a"]["status"], "ok")
        self.assertEqual(items["a"]["boxes"][0][0], ft.CLASSES.index("pothole"))
        self.assertEqual((items["b"]["status"], items["b"]["boxes"]), ("ok", []))
        self.assertEqual((items["c"]["status"], items["d"]["status"]), ("skipped", "unreviewed"))
        self.assertFalse(ft.usable(items["c"]) or ft.usable(items["d"]))

    def test_unknown_label_is_an_error(self):
        with self.assertRaises(ValueError):
            ft.parse_ls_export(self.export([task("a", [("garbage", 1, 1, 5, 5)])]))

    def test_hard_negative_needs_a_yolo_box_and_an_empty_review(self):
        items = ft.parse_ls_export(self.export([
            task("hard", yolo=2), task("plain"), task("real", [("crack", 5, 5, 20, 20)], yolo=1),
            task("sky", claude_skip=True, yolo=1)]))
        self.assertTrue(ft.is_hard_negative(items["hard"]))
        self.assertFalse(ft.is_hard_negative(items["plain"]) or ft.is_hard_negative(items["real"]))
        self.assertFalse(ft.usable(items["sky"]))  # claude-tagged skip left empty: dropped, not a free negative


class SplitTests(Base):
    def test_phone_split_rules(self):
        train, val = {"1_1"}, {"2_2"}
        self.assertEqual(ft.phone_split("1_1", train, val), "train")  # area already trains the model
        self.assertEqual(ft.phone_split("2_2", train, val), "test")   # area already held out
        new = {b: ft.phone_split(b, train, val) for b in (f"9_{i}" for i in range(200))}
        self.assertEqual(ft.phone_split("9_5", train, val), new["9_5"])  # stable: more photos never move a block
        share = sum(v == "test" for v in new.values()) / 200
        self.assertTrue(0.2 < share < 0.4)
        self.assertEqual(set(new.values()), {"train", "val", "test"})

    def world(self):
        """Mapillary: two train photos, one validation photo. Phone: three photos in different blocks."""
        mly, phone = self.tmp / "mapillary", self.tmp / "phone"
        for d in (mly / "images", phone / "images_nogps"):
            d.mkdir(parents=True)
        for stem in ("m1", "m2", "m3", "p1", "p2", "p3"):
            Image.new("RGB", (32, 24), "gray").save((mly / "images" if stem[0] == "m" else phone / "images_nogps") / f"{stem}.jpg")
        for patch in (mock.patch.object(ft, "MLY", mly), mock.patch.object(ft, "PHONE", phone)):
            patch.start()
            self.addCleanup(patch.stop)
        meta = {"m1": {"split": "train", "block": "1_1", "sequence": "s1"}, "m2": {"split": "train", "block": "1_2", "sequence": "s2"},
                "m3": {"split": "val", "block": "5_5", "sequence": "s9"}}
        rows = [{"file": "p1.jpg", "block": "1_1", "date": "2026-01-01", "split": "train"},
                {"file": "p2.jpg", "block": "7_7", "date": "2026-01-02", "split": "val"},
                {"file": "p3.jpg", "block": "5_5", "date": "2026-01-03", "split": "test"}]
        return meta, rows

    def items(self, names):
        return ft.parse_ls_export(self.export([
            task(n, [] if n == "m2" else [("pothole", 10, 10, 20, 20)], yolo=2 if n == "m2" else 0) for n in names]))

    def test_plan_assigns_roles_repeats_hard_negatives_and_materialises(self):
        meta, rows = self.world()
        entries = ft.plan(self.items(["m1", "m2", "m3"]), meta, self.items(["p1", "p2", "p3"]), rows, hardneg_repeat=3)
        role = {e["name"]: e["split"] for e in entries}
        self.assertEqual(role, {"m_m1": "train", "m_m2": "train", "m_m3": "fa", "p_p1": "train", "p_p2": "val", "p_p3": "test"})
        self.assertEqual(next(e for e in entries if e["name"] == "m_m2")["repeat"], 3)  # hard negative repeated
        out = self.tmp / "ds"
        summary = ft.materialise(entries, out)
        self.assertEqual((summary["train"]["hard_negatives"], summary["test"]["photos"], summary["fa"]["photos"]), (1, 1, 1))
        self.assertEqual((out / "labels" / "train" / "m_m2.txt").read_text(), "")             # empty label file
        self.assertTrue((out / "labels" / "test" / "p_p3.txt").read_text().startswith("0 ")) # pothole = class 0
        lines = (out / "train.txt").read_text().split()
        self.assertEqual(sum(l.endswith("m_m2.jpg") for l in lines), 3)
        self.assertFalse(any("/test/" in l or "/fa/" in l or "/val/" in l for l in lines))   # held-out never trains
        self.assertIn("names:\n  0: pothole\n  1: crack", (out / "data.yaml").read_text())
        self.assertTrue(ft.warnings_for(summary))  # a tiny test set is flagged, not hidden

    def test_leaks_are_refused(self):
        meta, rows = self.world()
        mly, phone = self.items(["m1", "m2", "m3"]), self.items(["p1", "p2", "p3"])
        in_train_block = dict(meta, m3={"split": "val", "block": "1_1", "sequence": "s9"})
        with self.assertRaisesRegex(SystemExit, "LEAK"):
            ft.plan(mly, in_train_block, phone, rows)
        in_train_sequence = dict(meta, m3={"split": "val", "block": "5_5", "sequence": "s1"})
        with self.assertRaisesRegex(SystemExit, "LEAK"):
            ft.plan(mly, in_train_sequence, phone, rows)
        Image.new("RGB", (8, 8)).save(self.tmp / "phone" / "images_nogps" / "p4.jpg")
        two_roles = rows + [{"file": "p4.jpg", "block": "7_7", "date": "x", "split": "train"}]  # 7_7 is val and train
        with self.assertRaisesRegex(SystemExit, "LEAK"):
            ft.plan(mly, meta, dict(phone, **self.items(["p4"])), two_roles)
        test_in_trained_area = [dict(r, block="1_2") if r["file"] == "p3.jpg" else r for r in rows]
        with self.assertRaisesRegex(SystemExit, "LEAK"):
            ft.plan(mly, meta, phone, test_in_trained_area)

    def test_mly_val_holdout_moves_whole_blocks_cuts_shared_sequences_and_is_stable(self):
        def e(name, block, seq):
            return {"name": name, "split": "train", "group": block, "sequence": seq, "block": block}
        def world():
            w = [e("p_x", "3_3", ""), e("m_c", "3_3", "sC")]                    # 3_3 holds a phone photo: stays train
            w += [e(f"m_n{i}", f"9_{i}", f"s{i}") for i in range(200)]
            w += [e(f"m_k{i}", f"8_{i}", "sLong") for i in range(40)]          # one sequence across 40 blocks
            return w
        entries = world()
        held, dropped = ft.mly_val_holdout(entries, 0.2)
        role = {x["name"]: x["split"] for x in entries}
        self.assertEqual((role["m_c"], role["p_x"]), ("train", "train"))
        share = sum(role.get(f"m_n{i}") == "val" for i in range(200)) / 200
        self.assertTrue(0.1 < share < 0.3)
        self.assertNotIn("3_3", held)
        self.assertTrue(dropped and all(n.startswith("m_k") for n in dropped))   # train side of sLong is dropped
        self.assertFalse(any(x["split"] == "train" and x["sequence"] == "sLong" for x in entries))
        self.assertEqual(ft.mly_val_holdout(world(), 0.2)[0], held)            # seeded: same blocks every time
        self.assertEqual(ft.mly_val_holdout(world(), 0.0), (set(), []))
        ft.check_no_leak(entries, {})                                           # no block or sequence in two roles

    def test_extra_normals_train_without_boxes_and_never_touch_held_out_areas(self):
        meta, rows = self.world()
        mly, phone = self.items(["m1", "m2", "m3"]), self.items(["p1", "p2", "p3"])
        extra = [{"file": "x.jpg", "id": "x1", "block": "1_2", "sequence": "s7"},
                 {"file": "y.jpg", "id": "m1", "block": "1_1", "sequence": "s1"}]   # already reviewed: skipped
        entries = ft.plan(mly, meta, phone, rows, extra_normals=extra)
        x = next(en for en in entries if en["name"] == "x_x1")
        self.assertEqual((x["split"], x["boxes"], x["provenance"]), ("train", [], "ai_unreviewed"))
        self.assertFalse(any(en["name"] == "x_m1" for en in entries))
        in_fa_block = [{"file": "z.jpg", "id": "z1", "block": "5_5", "sequence": "s8"}]
        with self.assertRaisesRegex(SystemExit, "LEAK"):
            ft.plan(mly, meta, phone, rows, extra_normals=in_fa_block)
        in_fa_sequence = [{"file": "z.jpg", "id": "z1", "block": "1_2", "sequence": "s9"}]
        with self.assertRaisesRegex(SystemExit, "LEAK"):
            ft.plan(mly, meta, phone, rows, extra_normals=in_fa_sequence)


class ScoringTests(Base):
    def test_iou_and_matching_rules(self):
        a = (0.0, 0.0, 0.5, 0.5)
        self.assertEqual(ft.iou(a, a), 1)
        self.assertEqual(ft.iou(a, (0.5, 0.5, 1, 1)), 0)
        gt = [("pothole", 0.1, 0.1, 0.3, 0.3)]
        right = ("pothole", 0.9, 0.1, 0.1, 0.3, 0.3)
        wrong_class = ("crack", 0.9, 0.1, 0.1, 0.3, 0.3)
        elsewhere = ("pothole", 0.8, 0.6, 0.6, 0.9, 0.9)
        low = ("pothole", 0.1, 0.1, 0.1, 0.3, 0.3)
        got = ft.match_photo(gt, [right, wrong_class, elsewhere, low], conf=0.25)
        self.assertEqual(got["pothole"], [1, 1, 0])  # one hit, one false box; the 0.1 box is under the cut-off
        self.assertEqual(got["crack"], [0, 1, 0])    # right place, wrong class = false alarm, not a hit
        self.assertEqual(ft.match_photo(gt, [], 0.25)["pothole"], [0, 0, 1])
        twice = ft.match_photo(gt, [right, ("pothole", 0.8, 0.1, 0.1, 0.3, 0.3)], 0.25)
        self.assertEqual(twice["pothole"], [1, 1, 0])  # one real box cannot be found twice

    def test_score_choose_conf_false_alarms_and_bootstrap(self):
        box = ("pothole", 0.1, 0.1, 0.3, 0.3)
        photos = {"a": {"gt": [box], "preds": [("pothole", 0.9, *box[1:]), ("pothole", 0.2, 0.6, 0.6, 0.9, 0.9)]},
                  "b": {"gt": [], "preds": [("crack", 0.3, 0.1, 0.1, 0.4, 0.4)]}}
        low, high = ft.score(photos, 0.1)["overall"], ft.score(photos, 0.5)["overall"]
        self.assertEqual((low["tp"], low["fp"], low["fn"]), (1, 2, 0))
        self.assertEqual((high["tp"], high["fp"]), (1, 0))
        self.assertGreaterEqual(ft.choose_conf(photos), 0.35)                    # a cut-off that drops the false boxes
        self.assertIsNone(ft.choose_conf({"x": {"gt": [], "preds": []}}))        # nothing to choose with
        self.assertEqual(ft.false_alarms(photos, 0.1), {"photos": 2, "false_boxes": 2, "per_100_photos": 100.0})
        self.assertIsNone(ft.score({"x": {"gt": [], "preds": []}}, 0.5)["overall"]["f1"])  # undefined, not a fake 0
        ci = ft.bootstrap_f1(photos, {"a": "g1", "b": "g2"}, 0.5)
        self.assertTrue(0 <= ci["low"] <= ci["high"] <= 1 and ci["groups"] == 2)


class PhoneTests(Base):
    def test_strip_copy_removes_gps_and_shrinks(self):
        src = self.tmp / "orig.jpg"
        exif = Image.Exif()
        exif[0x8825] = {1: "N", 2: (27.0, 42.0, 0.0), 3: "E", 4: (85.0, 19.0, 12.0)}
        Image.new("RGB", (3000, 2000), "gray").save(src, exif=exif)
        with Image.open(src) as im:
            where, _ = ft.exif_gps_and_date(im)
        self.assertIsNotNone(where)
        self.assertAlmostEqual(where[0], 27.7, places=6)
        self.assertAlmostEqual(where[1], 85.32, places=6)
        dst = self.tmp / "copy.jpg"
        ft.strip_copy(src, dst)
        with Image.open(dst) as out:
            self.assertEqual(max(out.size), ft.LONG_EDGE)
            self.assertFalse(out.getexif().get_ifd(0x8825))
            self.assertIsNone(ft.exif_gps_and_date(out)[0])

    def test_refuses_to_write_off_the_data_drive(self):
        ft.require_data_drive(ft.DATA / "x")
        other = "C:\\somewhere" if str(ft.DATA)[:2].upper() != "C:" else "D:\\somewhere"
        with self.assertRaises(SystemExit):
            ft.require_data_drive(other)


class TwoStageTests(Base):
    def args(self):
        return types.SimpleNamespace(weights="base.pt", s1_freeze=10, s1_lr0=0.002, s1_epochs=40,
                                     s2_freeze=5, s2_lr0=0.0005, s2_epochs=30)

    def test_stage_two_starts_from_stage_one_unfreezes_more_and_learns_slower(self):
        one, two = ft.stage_settings(1, "x", self.args()), ft.stage_settings(2, "x", self.args())
        self.assertEqual(one["weights"], "base.pt")
        self.assertTrue(two["weights"].replace("\\", "/").endswith("ft_x_s1/weights/best.pt"))
        self.assertNotEqual(one["run"], two["run"])           # both runs are kept
        self.assertLess(two["freeze"], one["freeze"])         # more layers learn in stage 2
        self.assertLess(two["lr0"], one["lr0"])               # but more gently
        self.assertEqual((one["freeze"], two["freeze"]), (10, 5))  # backbone is layers 0-10: stage 2 frees layers 5-10

    def test_only_val_chooses_between_stages(self):
        self.assertEqual(ft.pick_by_val({"s1": 0.40, "s2": 0.55}), "s2")
        self.assertEqual(ft.pick_by_val({"s1": 0.50, "s2": 0.50}), "s1")   # tie: the simpler model
        self.assertEqual(ft.pick_by_val({"s1": None, "s2": 0.1}), "s2")    # undefined counts as 0


class HeicTests(Base):
    def test_heic_with_gps_is_read_and_stripped(self):
        if not ft.register_heif():
            self.skipTest("pillow-heif not installed")
        src = self.tmp / "IMG_1.heic"
        exif = Image.Exif()
        exif[0x8825] = {1: "N", 2: (27.0, 42.0, 0.0), 3: "E", 4: (85.0, 19.0, 12.0)}
        Image.new("RGB", (2000, 1500), "gray").save(src, format="HEIF", exif=exif)
        with Image.open(src) as im:
            where, _ = ft.exif_gps_and_date(im)
        self.assertIsNotNone(where)
        self.assertAlmostEqual(where[0], 27.7, places=4)
        self.assertAlmostEqual(where[1], 85.32, places=4)
        dst = self.tmp / "IMG_1.jpg"
        ft.strip_copy(src, dst)
        with Image.open(dst) as out:
            self.assertEqual(out.format, "JPEG")
            self.assertEqual(max(out.size), ft.LONG_EDGE)
            self.assertIsNone(ft.exif_gps_and_date(out)[0])

    def test_strip_command_takes_heic_and_keeps_same_named_jpg_apart(self):
        if not ft.register_heif():
            self.skipTest("pillow-heif not installed")
        originals, out = self.tmp / "originals", self.tmp / "nogps"
        originals.mkdir()
        exif = Image.Exif()
        exif[0x8825] = {1: "N", 2: (27.0, 42.0, 0.0), 3: "E", 4: (85.0, 19.0, 12.0)}
        Image.new("RGB", (400, 300), "gray").save(originals / "IMG_1.heic", format="HEIF", exif=exif)
        Image.new("RGB", (400, 300), "gray").save(originals / "IMG_1.jpg", exif=exif)
        (self.tmp / "sample.csv").write_text("id,split,block,sequence_id\nm1,train,1_1,s1\n")
        with mock.patch.object(ft, "MLY", self.tmp), mock.patch.object(ft, "require_data_drive"):
            ft.cmd_strip(types.SimpleNamespace(originals=str(originals), out=str(out), manifest=str(self.tmp / "m.csv")))
        with (self.tmp / "m.csv").open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 2)
        self.assertEqual(len({r["file"] for r in rows}), 2)            # no overwrite
        self.assertEqual(len(list(out.glob("*.jpg"))), 2)
        self.assertTrue(all(r["block"] and r["split"] for r in rows))


T0, T1 = "2026-12-19T10:00:00.000000Z", "2026-12-19T10:00:30.000000Z"


def anno(aid, boxes, cancelled=False, touched=False):
    result = [{"type": "rectanglelabels", "value": {"x": x, "y": y, "width": w, "height": h, "rectanglelabels": [lab]}}
              for lab, x, y, w, h in boxes]
    return {"id": aid, "result": result, "was_cancelled": cancelled, "created_at": T0, "updated_at": T1 if touched else T0}


def audit_task(stem, annotations, audit=True, split="val"):
    return {"data": {"image": f"/data/local-files/?d=images/{stem}.jpg", "split": split, "claude_tag": "ok",
                     **({"audit_set": "audit"} if audit else {})}, "annotations": annotations}


def log_entry(boxes, cancelled=False):
    return {"original_boxes": [list(b) for b in boxes], "cancelled": cancelled}


POT = ("pothole", 10.0, 10.0, 20.0, 20.0)
CRK = ("crack", 50.0, 50.0, 20.0, 10.0)


class ProvenanceTests(Base):
    def test_human_always_wins_and_edits_are_detected(self):
        log = {"1": log_entry([POT]), "2": log_entry([POT]), "3": log_entry([POT]), "4": log_entry([POT]),
               "5": log_entry([], cancelled=True), "6": log_entry([POT])}
        items = ft.parse_ls_export(self.export([
            audit_task("untouched", [anno(1, [POT])]),
            audit_task("confirmed", [anno(2, [POT], touched=True)]),
            audit_task("edited", [anno(3, [CRK], touched=True)]),
            audit_task("own", [anno(4, [POT]), anno(90, [CRK])]),                  # a person's own annotation next to the AI one
            audit_task("ai_skip", [anno(5, [], cancelled=True)]),
            audit_task("human_skip", [anno(6, [POT]), anno(91, [], cancelled=True)]),
            audit_task("mine_only", [anno(92, [POT])], audit=False),               # never in the log
        ]), log)
        got = {k: (v["status"], v["provenance"], v["reviewed"]) for k, v in items.items()}
        self.assertEqual(got["untouched"], ("ok", "ai_unreviewed", False))
        self.assertEqual(got["confirmed"], ("ok", "ai_confirmed", True))
        self.assertEqual(got["edited"], ("ok", "human_edited_ai", True))
        self.assertEqual(items["edited"]["boxes"][0][0], ft.CLASSES.index("crack"))   # YOUR version is the label
        self.assertEqual(got["own"], ("ok", "human", True))
        self.assertEqual(items["own"]["boxes"][0][0], ft.CLASSES.index("crack"))      # not the AI pothole
        self.assertEqual(got["ai_skip"], ("skipped", "ai_unreviewed", False))         # an AI skip is a skip, never "no damage"
        self.assertEqual(got["human_skip"], ("skipped", "human", True))               # a person's skip beats the AI label
        self.assertEqual(got["mine_only"], ("ok", "human", True))

    def test_without_a_log_everything_is_human_as_before(self):
        items = ft.parse_ls_export(self.export([audit_task("a", [anno(1, [POT])])]))
        self.assertEqual(items["a"]["provenance"], "human")

    def test_ai_labels_are_flagged_in_the_prepare_warnings(self):
        summary = {s: {"photos": 10, "boxes": {}, "label_provenance": {}} for s in ("train", "val", "test", "fa")}
        summary["test"].update(blocks=0)
        summary["fa"]["label_provenance"] = {"ai_unreviewed": 7, "ai_confirmed": 2, "human_edited_ai": 1}
        notes = ft.warnings_for(summary)
        self.assertTrue(any("AI-generated" in n and "9 of 10" in n and "2 were opened and confirmed" in n for n in notes))


class AuditReportTests(Base):
    def items(self):
        log = {"1": log_entry([POT]), "2": log_entry([CRK]), "3": log_entry([]), "4": log_entry([], cancelled=True),
               "5": log_entry([POT])}
        tasks = [
            audit_task("t1", [anno(1, [POT], touched=True)]),                 # confirmed: damage -> damage, box kept
            audit_task("t2", [anno(2, [], touched=True)]),                    # you deleted Claude's crack
            audit_task("t3", [anno(3, [POT], touched=True)]),                 # you added a pothole Claude missed
            audit_task("t4", [anno(4, [], cancelled=True, touched=True)]),    # skip confirmed
            audit_task("t5", [anno(5, [POT])]),                               # never opened: must be excluded
            audit_task("t6", [anno(93, [POT])], audit=False),                 # not an audit photo
        ]
        return ft.parse_ls_export(self.export(tasks), log)

    def test_status_and_agreement_numbers(self):
        items = self.items()
        status = ft.audit_status(items)
        self.assertEqual((status["audit_tasks"], status["reviewed"], status["not_yet_reviewed"]), (5, 4, 1))
        r = ft.audit_agreement(items)
        self.assertEqual((r["audit_tasks"], r["reviewed"], r["not_reviewed_excluded"]), (5, 4, 1))
        self.assertEqual((r["photo_level"]["n"], r["photo_level"]["same_category"]), (4, 2))   # t1 and t4 agree
        self.assertEqual(r["photo_level"]["agreement"], 0.5)
        self.assertEqual(r["photo_level"]["pairs"], {"damage -> damage": 1, "damage -> no_damage": 1,
                                                     "no_damage -> damage": 1, "skip -> skip": 1})
        b = r["box_level"]
        self.assertEqual((b["photos"], b["kept"], b["removed_by_person"], b["added_by_person"]), (3, 1, 1, 1))  # t4 (skip) is not a box-level photo
        self.assertEqual((b["share_of_claude_boxes_kept"], b["share_of_person_boxes_found_by_claude"], b["f1"]), (0.5, 0.5, 0.5))
        self.assertEqual(r["photo_level"]["by_split"], {"val": {"same": 2, "n": 4}})
        self.assertEqual(ft.wilson(0, 0), None)
        lo, hi = ft.wilson(2, 4)
        self.assertTrue(0 < lo < 0.5 < hi < 1)

    def test_class_must_match_for_a_box_to_count_as_kept(self):
        log = {"1": log_entry([POT])}
        items = ft.parse_ls_export(self.export([audit_task("x", [anno(1, [("crack",) + POT[1:]], touched=True)])]), log)
        b = ft.audit_agreement(items)["box_level"]
        self.assertEqual((b["kept"], b["removed_by_person"], b["added_by_person"]), (0, 1, 1))

    def test_markdown_section_is_replaced_not_duplicated_and_other_text_survives(self):
        report = self.tmp / "RDD_BASELINE.md"
        report.write_text("# Baseline\n\nnumbers here\n")
        text = ft.audit_markdown(ft.audit_agreement(self.items()), "2026-12-20")
        ft.update_markdown_section(report, text)
        ft.update_markdown_section(report, text.replace("2026-12-20", "2026-12-21"))
        body = report.read_text()
        self.assertEqual(body.count(ft.AUDIT_START), 1)
        self.assertIn("2026-12-21", body)
        self.assertNotIn("2026-12-20", body)
        self.assertTrue(body.startswith("# Baseline\n\nnumbers here"))
        self.assertIn("2 of 4 = 50%", body)
        self.assertIn("not reviewed (excluded): 1", body)

    def test_audit_command_refuses_to_report_before_the_audit_is_done_and_writes_after(self):
        log_path = self.tmp / "log.json"
        log_path.write_text(json.dumps({"annotations": {"1": log_entry([POT])}}))
        report, results = self.tmp / "RDD_BASELINE.md", self.tmp / "results"
        results.mkdir()
        args = types.SimpleNamespace(auto_log=str(log_path), report=str(report), results=str(results), dry=False,
                                     export=str(self.export([audit_task("x", [anno(1, [POT])])])))   # nobody touched it
        with self.assertRaises(SystemExit):
            ft.cmd_audit(args)
        self.assertFalse(report.exists())
        args.export = str(self.export([audit_task("x", [anno(1, [POT], touched=True)])]))
        ft.cmd_audit(args)
        self.assertIn(ft.AUDIT_START, report.read_text())
        self.assertTrue((results / "audit_agreement.json").exists())


if __name__ == "__main__":
    unittest.main()
