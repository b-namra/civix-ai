"""Download the approved public data into D:\\civix-photo-data\\raw.

    python ml/photo/download_data.py [sturm] [roadflood] [rdd] [plitter]

Re-running skips files that are already there. Samples use a fixed seed.
"""

import http.client
import io
import json
import random
import re
import socket
import struct
import sys
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor

from common import DATA, RAW

AGENT = {"User-Agent": "civix-research"}
SEED = 42
RDD_IMAGES = 2500
PLITTER_IMAGES = 800
PLITTER_PER_VIDEO = 8
HF = "https://huggingface.co"
RDD_REPO = "dronefreak/RDD2022"


def ipv4_only():
    """Some networks reset IPv6 connections to these hosts; IPv4 works."""
    lookup = socket.getaddrinfo

    def only_v4(host, port, family=0, *args, **kwargs):
        return lookup(host, port, socket.AF_INET, *args, **kwargs)

    socket.getaddrinfo = only_v4


def fetch(url, tries=8):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=90) as r:
                return r.read(), r.headers
        except (OSError, http.client.HTTPException) as error:
            if attempt == tries - 1 or getattr(error, "code", 0) == 404:
                raise
            headers = getattr(error, "headers", None)
            wait = headers.get("Retry-After") if headers else None
            time.sleep(int(wait) if wait and wait.isdigit() else min(2**attempt, 60))


def save(url, path):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_bytes(fetch(url)[0])
        part.replace(path)


def zip_member(url, info):
    """Fetch one file from a remote zip, given its entry in the zip's index."""
    # 30-byte header + name + extra field (at most a few hundred bytes) + data.
    end = info.header_offset + 30 + len(info.filename.encode()) + 1024 + info.compress_size
    for attempt in range(8):
        try:
            request = urllib.request.Request(
                url, headers={**AGENT, "Range": f"bytes={info.header_offset}-{end}"}
            )
            with urllib.request.urlopen(request, timeout=90) as r:
                raw = r.read()
            name_length, extra_length = struct.unpack("<HH", raw[26:30])
            start = 30 + name_length + extra_length
            data = raw[start : start + info.compress_size]
            if info.compress_type == zipfile.ZIP_DEFLATED:
                data = zlib.decompress(data, -15)
            if zlib.crc32(data) != info.CRC:
                raise ValueError(f"checksum mismatch for {info.filename}")
            return data
        except (OSError, http.client.HTTPException, ValueError, zlib.error, struct.error) as error:
            if attempt == 7:
                raise
            print(f"retry {info.filename}: {type(error).__name__}", flush=True)
            time.sleep(min(5 * 2**attempt, 90))


def archive(url, zip_name, folder):
    zip_path = DATA / "downloads" / folder / zip_name
    save(url, zip_path)
    target = RAW / folder
    if not target.exists():
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(target)


def sturm():
    archive(
        "https://zenodo.org/records/14833532/files/flooded_cars.zip?download=1",
        "flooded_cars.zip",
        "sturm",
    )


def roadflood():
    archive(
        "https://www.kaggle.com/api/v1/datasets/download/saurabhshahane/roadway-flooding-image-dataset",
        "roadflood.zip",
        "roadflood",
    )


def hf_list(path):
    url = f"{HF}/api/datasets/{RDD_REPO}/tree/main/{path}?limit=1000"
    while url:
        body, headers = fetch(url)
        yield from json.loads(body)
        nxt = re.search(r'<([^>]+)>; rel="next"', headers.get("Link") or "")
        url = nxt.group(1) if nxt else None


def rdd():
    """A random sample of the India photos in the unofficial RDD2022 mirror."""
    listing = DATA / "downloads" / "rdd" / "india_files.json"
    if not listing.exists():
        found = []
        for split in ("train", "valid", "test"):
            for shard in hf_list(f"data/images/{split}"):
                found += [
                    f["path"]
                    for f in hf_list(shard["path"])
                    if f["path"].rsplit("/", 1)[-1].startswith("India_")
                ]
        listing.parent.mkdir(parents=True, exist_ok=True)
        listing.write_text(json.dumps(sorted(found)))
    paths = json.loads(listing.read_text())
    chosen = random.Random(SEED).sample(paths, min(RDD_IMAGES, len(paths)))
    print(f"rdd: {len(paths)} India images in the mirror, taking {len(chosen)}")

    def one(path):
        name = path.rsplit("/", 1)[-1]
        label = path.replace("data/images/", "data/labels/").rsplit(".", 1)[0] + ".txt"
        base = f"{HF}/datasets/{RDD_REPO}/resolve/main/"
        save(base + path, RAW / "rdd_india" / "images" / name)
        save(base + label, RAW / "rdd_india" / "labels" / (name.rsplit(".", 1)[0] + ".txt"))

    with ThreadPoolExecutor(4) as pool:
        for done, _ in enumerate(pool.map(one, chosen), 1):
            if done % 250 == 0:
                print(f"rdd: {done}/{len(chosen)}", flush=True)


def plitter():
    """Pull single photos out of the 13.7 GB pLitterStreet zip with range requests."""
    from PIL import Image, ImageOps
    from remotezip import RemoteFetcher, RemoteZip

    archive(
        "https://zenodo.org/records/8288500/files/annotations.zip?download=1",
        "annotations.zip",
        "plitter_annotations",
    )
    source = RAW / "plitter_annotations" / "annotations" / "10_class_splits" / "annotations_all.json"
    data = json.loads(source.read_text())
    names = {c["id"]: c["name"] for c in data["categories"]}
    boxes = {}
    for a in data["annotations"]:
        boxes.setdefault(a["image_id"], []).append(names[a["category_id"]])

    by_video, piles = {}, set()
    for image in data["images"]:
        found = boxes.get(image["id"], [])
        if "pile" in found:
            piles.add(image["file_name"])
        if "pile" in found or len(found) >= 5:
            video = re.sub(r"_\d+\.\w+$", "", image["file_name"])
            by_video.setdefault(video, []).append(image["file_name"])
    rng = random.Random(SEED)
    pool = []
    for video in sorted(by_video):
        frames = sorted(by_video[video])
        pool += rng.sample(frames, min(PLITTER_PER_VIDEO, len(frames)))
    sample = rng.sample(pool, min(PLITTER_IMAGES, len(pool)))
    # A garbage *problem* here means an annotated pile. Photos with only a few tiny
    # items looked clean on inspection, so they are left out, not called "no".
    chosen = [name for name in sample if name in piles]
    print(f"plitter: taking {len(chosen)} photos with a garbage pile")

    target = RAW / "plitter"
    target.mkdir(parents=True, exist_ok=True)
    (target / "positives.json").write_text(json.dumps(sorted(chosen)))
    todo = [n for n in chosen if not (target / n).exists()]
    if not todo:
        return
    url = "https://zenodo.org/records/8288500/files/images.zip?download=1"

    class TailSafeFetcher(RemoteFetcher):
        """Zenodo answers 500 to a range naming the last byte, so leave the end open."""

        def fetch(self, data_range, stream=False):
            if data_range[0] < 0 and data_range[1] is None:
                data_range = (self.get_file_size() + data_range[0], None)
            return super().fetch(data_range, stream)

    for attempt in range(8):
        try:
            with RemoteZip(url, headers=AGENT, fetcher=TailSafeFetcher) as z:
                members = {m.filename.rsplit("/", 1)[-1]: m for m in z.infolist()}
            break
        except Exception as error:  # remotezip raises its own types on 504s and rate limits
            if attempt == 7:
                raise
            print(f"plitter: index retry after {type(error).__name__}", flush=True)
            time.sleep(min(10 * 2**attempt, 120))

    def one(name):
        with Image.open(io.BytesIO(zip_member(url, members[name]))) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")  # keep phone photos upright
            im.thumbnail((960, 960))
            part = target / (name + ".part")
            im.save(part, "JPEG", quality=90)
        part.replace(target / name)

    # Six at once stays well under Zenodo's limit of 133 requests a minute.
    with ThreadPoolExecutor(6) as pool:
        for done, _ in enumerate(pool.map(one, todo), 1):
            if done % 100 == 0:
                print(f"plitter: {done}/{len(todo)}", flush=True)


if __name__ == "__main__":
    ipv4_only()
    steps = {"sturm": sturm, "roadflood": roadflood, "rdd": rdd, "plitter": plitter}
    for step in sys.argv[1:] or steps:
        steps[step]()
        print(f"{step}: done", flush=True)
