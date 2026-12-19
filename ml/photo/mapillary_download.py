"""Download the sampled Mapillary photos (1024 px thumbnails) to D:.

    MAPILLARY_TOKEN must be set (see mapillary_fetch.py for how).
    python ml/photo/mapillary_download.py

- Only the ids in <data>/mapillary/sample.csv, at the 1024 px thumbnail size (never the originals).
- Saves to <data>/mapillary/images/<id>.jpg. Re-running skips photos already saved (resumable).
- About 4 photos a second at most. The token is read from the environment, sent in a header,
  and never printed or stored.
- Writes images/attribution.csv: image id, creator, capture date, licence (CC-BY-SA-4.0,
  UNVERIFIED: the API has no licence field), sequence and place, for every saved photo.
- Refuses to write anywhere but D:. Images are never committed (see .gitignore).
"""

import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request

from common import DATA

OUT = DATA / "mapillary"
IMAGES = OUT / "images"
API = "https://graph.mapillary.com/"
PAUSE = 0.25  # seconds between photos (the entity API allows 60,000 a minute; we use ~240)
ATTRIBUTION = ["image_id", "file", "creator", "creator_id", "captured_at", "license", "sequence_id",
               "lat", "lon", "cell", "split"]


def api_get(image_id, token):
    request = urllib.request.Request(f"{API}{image_id}?fields=thumb_1024_url",
                                     headers={"Authorization": f"OAuth {token}"})
    with urllib.request.urlopen(request, timeout=60) as r:
        return json.load(r)["thumb_1024_url"]


def file_get(url):
    with urllib.request.urlopen(url, timeout=120) as r:  # image CDN: no token is sent
        return r.read()


def download_all(rows, token, out_dir, get_url=api_get, get_file=file_get, pause=PAUSE, tries=5):
    """Returns (saved, skipped, failed). Resumable: a finished file is never fetched again."""
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = skipped = 0
    failed = []
    for i, row in enumerate(rows, 1):
        target = out_dir / f"{row['id']}.jpg"
        if target.exists() and target.stat().st_size > 0:
            skipped += 1
            continue
        for attempt in range(tries):
            try:
                time.sleep(pause)
                data = get_file(get_url(row["id"], token))
                part = target.with_suffix(".part")
                part.write_bytes(data)
                part.replace(target)
                saved += 1
                break
            except (OSError, KeyError, ValueError) as error:
                if isinstance(error, urllib.error.HTTPError) and error.code in (401, 403):
                    sys.exit(f"Mapillary refused the token (HTTP {error.code}).")
                time.sleep(min(2**attempt, 30))
        else:
            failed.append(row["id"])
        if i % 100 == 0:
            print(f"  {i}/{len(rows)} (saved {saved}, already there {skipped}, failed {len(failed)})", flush=True)
    return saved, skipped, failed


def write_attribution(rows, out_dir):
    kept = [r for r in rows if (out_dir / f"{r['id']}.jpg").exists()]
    with (out_dir / "attribution.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ATTRIBUTION)
        w.writeheader()
        for r in kept:
            w.writerow({"image_id": r["id"], "file": f"{r['id']}.jpg", **{k: r[k] for k in ATTRIBUTION[2:]}})
    return len(kept)


def folder_size_mb(path):
    return sum(f.stat().st_size for f in path.glob("*") if f.is_file()) / 2**20


def main():
    token = os.environ.get("MAPILLARY_TOKEN", "").strip()
    if not token:
        sys.exit("MAPILLARY_TOKEN is not set. In Git Bash:  read -r -s -p 'token: ' MAPILLARY_TOKEN; export MAPILLARY_TOKEN")
    if not str(IMAGES.resolve()).upper().startswith("D:"):
        sys.exit("Images must be saved on D: only.")
    with (OUT / "sample.csv").open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    print(f"{len(rows)} photos to fetch (1024 px thumbnails)", flush=True)
    saved, skipped, failed = download_all(rows, token, IMAGES)
    n = write_attribution(rows, IMAGES)
    print(f"saved {saved}, already there {skipped}, failed {len(failed)}")
    print(f"attribution rows: {n} -> {IMAGES / 'attribution.csv'}")
    print(f"disk used by images: {folder_size_mb(IMAGES):.0f} MiB")
    if failed:
        (OUT / "failed_ids.txt").write_text("\n".join(failed), encoding="utf-8")
        print(f"failed ids listed in {OUT / 'failed_ids.txt'}; rerun to retry them")


if __name__ == "__main__":
    main()
