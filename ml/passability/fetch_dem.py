"""Cut the Copernicus GLO-30 DEM to the Kathmandu Valley and save it on D:.

One public COG tile on AWS Open Data, read by window (no login, no bulk download).
Credit: Produced using Copernicus WorldDEM-30 (c) DLR e.V. 2010-2014 and
(c) Airbus Defence and Space GmbH 2014-2018, provided under COPERNICUS by the
European Union and ESA; all rights reserved.
"""
import sys
from pathlib import Path

import rasterio
from rasterio.windows import from_bounds

OUT = Path("D:/civix-passability/dem/glo30_valley.tif")
URL = ("https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N27_00_E085_00_DEM/"
       "Copernicus_DSM_COG_10_N27_00_E085_00_DEM.tif")
# Valley box of validate.py (27.55-27.83, 85.18-85.57) plus 0.07 degrees of rim for upstream area.
WEST, SOUTH, EAST, NORTH = 85.11, 27.48, 85.64, 27.90


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(URL) as src:
        window = from_bounds(WEST, SOUTH, EAST, NORTH, src.transform).round_offsets().round_lengths()
        data = src.read(1, window=window)
        profile = src.profile | {
            "height": data.shape[0], "width": data.shape[1],
            "transform": src.window_transform(window), "tiled": False,
            "compress": "deflate", "driver": "GTiff",
        }
        profile.pop("blockxsize", None); profile.pop("blockysize", None)
    with rasterio.open(OUT, "w", **profile) as dst:
        dst.write(data, 1)
    print(OUT, data.shape, float(data.min()), float(data.max()))


if __name__ == "__main__":
    sys.exit(main())
