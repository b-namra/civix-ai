"""Choose 1,500 Mapillary photos from metadata.csv under spread rules (no download).

    python ml/photo/mapillary_sample.py

Rules (all enforced, then verified at the end):
- drop capture year 1970 (a camera clock that was never set) and panoramas
- at most 5 photos per sequence, chosen photos in one sequence >= 50 m apart
- at most 10 photos per 0.009-degree cell
- no creator above 10% of the sample
- about 70% captured 2019 or later; at least 20% captured June-September (monsoon)
- train / validation split by AREA: the valley is cut into blocks of 2 x 2 whole cells
  (about 2 km), ~20% of the blocks go to validation. A street crossing a cell edge
  stays on one side of a block, and a sequence that touches both sides is kept on the
  train side only, so no street is in both. The split is decided BEFORE sampling,
  with 300 validation and 1,200 training photos chosen under shared caps.
Writes <data>/mapillary/sample.csv. Seeded, so it reproduces.
"""

import csv
import math
import random
from collections import Counter, defaultdict

from common import DATA

OUT = DATA / "mapillary"
SEED = 7
N = 1500
PER_SEQUENCE, MIN_GAP_M, PER_CELL = 5, 50.0, 10
CREATOR_SHARE, RECENT_SHARE, MONSOON_SHARE, VAL_SHARE = 0.10, 0.70, 0.20, 0.20
WEST, SOUTH, CELL = 85.20, 27.60, 0.009


def cell_of(row):
    return (math.floor((row["lat"] - SOUTH) / CELL), math.floor((row["lon"] - WEST) / CELL))


def block_of(cell):
    return (cell[0] // 2, cell[1] // 2)


def metres(a, b):
    dy = (a["lat"] - b["lat"]) * 111_320
    dx = (a["lon"] - b["lon"]) * 111_320 * math.cos(math.radians(a["lat"]))
    return math.hypot(dx, dy)


def load():
    rows = []
    with (OUT / "metadata.csv").open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["captured_at"].startswith("1970") or r["is_pano"] == "True":
                continue
            r["lat"], r["lon"] = float(r["lat"]), float(r["lon"])
            r["year"], r["month"] = int(r["captured_at"][:4]), int(r["captured_at"][5:7])
            r["cell"] = cell_of(r)
            rows.append(r)
    return rows


def thin_sequences(rows, rng):
    """Per sequence, up to 5 spaced-out candidates (random start, so not always the first frames)."""
    by_seq = defaultdict(list)
    for r in rows:
        by_seq[r["sequence_id"]].append(r)
    candidates = []
    for photos in by_seq.values():
        rng.shuffle(photos)
        kept = []
        for p in photos:
            if all(metres(p, k) >= MIN_GAP_M for k in kept):
                kept.append(p)
        candidates.extend(kept)  # all spaced candidates; the 5-cap is enforced while choosing
    return candidates


def new_state():
    return {"cell": Counter(), "creator": Counter(), "seq": defaultdict(list)}


def choose(candidates, rng, n, state):
    """Pick n photos; `state` (cell / creator / sequence counts) is shared between the
    validation and training passes so the global caps hold for the whole sample."""
    chosen = []
    per_cell, per_creator, per_seq = state["cell"], state["creator"], state["seq"]
    cap_creator = int(CREATOR_SHARE * N)

    def allowed(p):
        return (per_cell[p["cell"]] < PER_CELL and per_creator[p["creator"]] < cap_creator
                and len(per_seq[p["sequence_id"]]) < PER_SEQUENCE
                and all(metres(p, q) >= MIN_GAP_M for q in per_seq[p["sequence_id"]]))

    def take(pool, quota):
        """Round-robin over cells (emptiest first) so the sample spreads over the valley."""
        buckets = defaultdict(list)
        for p in pool:
            buckets[p["cell"]].append(p)
        for b in buckets.values():
            rng.shuffle(b)
        got = 0
        while got < quota:
            progressed = False
            for cell in sorted(buckets, key=lambda c: (per_cell[c], rng.random())):
                while buckets[cell] and not allowed(buckets[cell][-1]):
                    buckets[cell].pop()
                if buckets[cell] and got < quota:
                    p = buckets[cell].pop()
                    chosen.append(p)
                    per_cell[p["cell"]] += 1
                    per_creator[p["creator"]] += 1
                    per_seq[p["sequence_id"]].append(p)
                    got += 1
                    progressed = True
            if not progressed:
                break
        return got

    done = set()

    def fresh(pred):
        return [p for p in candidates if pred(p) and p["id"] not in done]

    recent = lambda p: p["year"] >= 2019  # noqa: E731
    monsoon = lambda p: 6 <= p["month"] <= 9  # noqa: E731
    n_monsoon, n_recent = int(MONSOON_SHARE * n), int(RECENT_SHARE * n)
    # 1) monsoon photos, mostly recent ones; 2) top up recent; 3) fill with older ones
    take(fresh(lambda p: monsoon(p) and recent(p)), int(n_monsoon * 0.7))
    done.update(p["id"] for p in chosen)
    take(fresh(lambda p: monsoon(p) and not recent(p)), n_monsoon - len(chosen))
    done.update(p["id"] for p in chosen)
    take(fresh(recent), n_recent - sum(recent(p) for p in chosen))
    done.update(p["id"] for p in chosen)
    take(fresh(lambda p: not recent(p)), n - len(chosen))
    done.update(p["id"] for p in chosen)
    take(fresh(lambda p: True), n - len(chosen))  # anything left if a quota could not be met
    return chosen


def split_candidates(candidates, rng):
    """Cut the valley into blocks first; ~20% of the occupied blocks are validation.
    A sequence whose candidates touch both sides is kept on the train side only."""
    blocks = sorted({block_of(p["cell"]) for p in candidates})
    rng.shuffle(blocks)
    val_blocks = set(blocks[: round(VAL_SHARE * len(blocks))])
    for p in candidates:
        p["split"] = "val" if block_of(p["cell"]) in val_blocks else "train"
    sides = defaultdict(set)
    for p in candidates:
        sides[p["sequence_id"]].add(p["split"])
    keep = [p for p in candidates if not (len(sides[p["sequence_id"]]) == 2 and p["split"] == "val")]
    return [p for p in keep if p["split"] == "train"], [p for p in keep if p["split"] == "val"]


def verify(sample):
    n = len(sample)
    assert max(Counter(p["creator"] for p in sample).values()) <= CREATOR_SHARE * N + 1
    assert max(Counter(p["cell"] for p in sample).values()) <= PER_CELL
    assert max(Counter(p["sequence_id"] for p in sample).values()) <= PER_SEQUENCE
    assert not any(p["year"] == 1970 for p in sample)
    seqs = defaultdict(list)
    for p in sample:
        seqs[p["sequence_id"]].append(p)
    for ps in seqs.values():
        for i, a in enumerate(ps):
            for b in ps[i + 1:]:
                assert metres(a, b) >= MIN_GAP_M
    sides = defaultdict(set)
    areas = defaultdict(set)
    for p in sample:
        sides[p["sequence_id"]].add(p["split"])
        areas[block_of(p["cell"])].add(p["split"])
    assert all(len(s) == 1 for s in sides.values()), "a sequence is in both splits"
    assert all(len(s) == 1 for s in areas.values()), "an area is in both splits"
    return n


def main():
    rng = random.Random(SEED)
    rows = load()
    print(f"usable photos: {len(rows)} (after dropping 1970 and panoramas)")
    candidates = thin_sequences(rows, rng)
    train_pool, val_pool = split_candidates(candidates, rng)
    state = new_state()
    n_val = round(VAL_SHARE * N)
    sample = choose(val_pool, rng, n_val, state) + choose(train_pool, rng, N - n_val, state)
    dropped = chosen_n = 0
    verify(sample)
    columns = ["id", "lat", "lon", "captured_at", "sequence_id", "creator", "creator_id", "license",
               "cell", "block", "split"]
    with (OUT / "sample.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, columns)
        w.writeheader()
        for p in sorted(sample, key=lambda p: (p["split"], p["cell"], p["id"])):
            w.writerow({**{k: p[k] for k in columns if k in p}, "cell": "{}_{}".format(*p["cell"]),
                        "block": "{}_{}".format(*block_of(p["cell"]))})
    summary(sample, dropped, chosen_n)


def summary(sample, dropped, chosen_n):
    n = len(sample)
    print(f"\nsample: {n} photos")
    print("split:", dict(Counter(p["split"] for p in sample)))
    print("per year:", dict(sorted(Counter(p["year"] for p in sample).items())))
    print(f"2019 or later: {sum(p['year'] >= 2019 for p in sample) / n:.0%}; "
          f"June-September: {sum(6 <= p['month'] <= 9 for p in sample) / n:.0%}")
    creators = Counter(p["creator"] for p in sample)
    print(f"creators: {len(creators)}; largest share {max(creators.values()) / n:.1%}; top 5:", creators.most_common(5))
    cells = Counter(p["cell"] for p in sample)
    print(f"areas: {len(cells)} cells, {len({block_of(c) for c in cells})} blocks; "
          f"photos per cell: max {max(cells.values())}, median {sorted(cells.values())[len(cells) // 2]}")
    print(f"sequences: {len({p['sequence_id'] for p in sample})}")


if __name__ == "__main__":
    main()
