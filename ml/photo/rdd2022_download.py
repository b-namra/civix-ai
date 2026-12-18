"""Fetch the India, Japan and Czech parts of RDD2022 from the official figshare record.

    python ml/photo/rdd2022_download.py

The official file is one 13 GB zip that holds one zip per country. Only the three
country zips we use are read out of it (HTTP range requests), into
<data>/raw/rdd2022/. Re-running skips what is complete and checks sizes.
"""

import socket
import sys
import time

from common import DATA

URL = "https://ndownloader.figshare.com/files/38030910"
RECORD = "https://doi.org/10.6084/m9.figshare.21431547.v1"
COUNTRIES = ["India", "Japan", "Czech"]
OUT = DATA / "raw" / "rdd2022"


def ipv4_only():
    lookup = socket.getaddrinfo
    socket.getaddrinfo = lambda host, port, family=0, *a, **k: lookup(host, port, socket.AF_INET, *a, **k)


def main():
    ipv4_only()
    from remotezip import RemoteZip

    OUT.mkdir(parents=True, exist_ok=True)
    for country in COUNTRIES:
        member = f"RDD2022/{country}.zip"
        target = OUT / f"{country}.zip"
        for attempt in range(8):
            try:
                with RemoteZip(URL) as z:
                    size = z.getinfo(member).file_size
                    if target.exists() and target.stat().st_size == size:
                        print(f"{country}: already complete ({size / 2**20:.0f} MiB)")
                        break
                    print(f"{country}: downloading {size / 2**20:.0f} MiB", flush=True)
                    with z.open(member) as src, target.with_suffix(".part").open("wb") as dst:
                        while chunk := src.read(1 << 20):
                            dst.write(chunk)
                target.with_suffix(".part").replace(target)
                break
            except Exception as error:  # network resets are common; retry the whole member
                print(f"{country}: attempt {attempt + 1} failed: {error!r}", file=sys.stderr)
                time.sleep(min(2**attempt, 60))
        else:
            sys.exit(f"could not download {country}")
    print("done; source record:", RECORD)


if __name__ == "__main__":
    main()
