"""Terrain rasters from the Copernicus GLO-30 DEM: slope, HAND, upstream area, depression depth.

Output on D:/civix-passability/terrain/. HAND (height above nearest drainage) is the
elevation above the nearest cell of a stream network that is cut from the DEM itself
where more than STREAM_KM2 square kilometres drain through a cell.
Credit: Copernicus DEM, see fetch_dem.py.
"""
import sys
from pathlib import Path

import numpy as np
import rasterio

if not hasattr(np, "in1d"):  # pysheds 0.5 still calls it; numpy 2.4 removed it
    np.in1d = np.isin
from pysheds.grid import Grid
from scipy import ndimage

DEM = Path("D:/civix-passability/dem/glo30_valley.tif")
OUT = Path("D:/civix-passability/terrain")
STREAM_KM2 = 0.25


def cell_size_m(transform, lat):
    dy = abs(transform.e) * 111_320.0
    dx = abs(transform.a) * 111_320.0 * np.cos(np.radians(lat))
    return dx, dy


def slope_degrees(dem, dx, dy):
    gy, gx = np.gradient(dem.astype("float64"), dy, dx)
    return np.degrees(np.arctan(np.hypot(gx, gy))).astype("float32")


def tpi(dem, radius_cells):
    """Elevation minus the mean of a square neighbourhood. Negative = hollow."""
    size = 2 * radius_cells + 1
    return (dem - ndimage.uniform_filter(dem.astype("float64"), size=size, mode="nearest")).astype("float32")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with rasterio.open(DEM) as src:
        profile = src.profile
        transform = src.transform
        dem = src.read(1).astype("float32")
        lat0 = (src.bounds.top + src.bounds.bottom) / 2
    dx, dy = cell_size_m(transform, lat0)
    cell_km2 = dx * dy / 1e6
    print(f"cell {dx:.1f} x {dy:.1f} m, {cell_km2 * 1e6:.0f} m2")

    grid = Grid.from_raster(str(DEM))
    raster = grid.read_raster(str(DEM))
    pit = grid.fill_pits(raster)
    filled = grid.fill_depressions(pit)
    flat = grid.resolve_flats(filled)
    fdir = grid.flowdir(flat)
    acc_r = grid.accumulation(fdir)
    acc = np.asarray(acc_r).astype("float32")
    upstream_km2 = acc * cell_km2
    stream = upstream_km2 >= STREAM_KM2
    stream_r = acc_r > (STREAM_KM2 / cell_km2)
    hand = np.asarray(grid.compute_hand(fdir, raster, stream_r))
    hand = np.where(np.isfinite(hand), hand, np.nan).astype("float32")
    depression = (np.asarray(filled) - dem).astype("float32")
    dist_stream = (ndimage.distance_transform_edt(~stream, sampling=(dy, dx))).astype("float32")

    layers = {
        "dem": dem, "slope_deg": slope_degrees(dem, dx, dy), "hand_m": hand,
        "upstream_km2": upstream_km2.astype("float32"), "depression_m": depression,
        "dist_dem_stream_m": dist_stream, "tpi_300m": tpi(dem, max(1, round(300 / dx))),
    }
    prof = profile | {"dtype": "float32", "count": 1, "nodata": np.nan, "compress": "deflate"}
    for name, arr in layers.items():
        with rasterio.open(OUT / f"{name}.tif", "w", **prof) as dst:
            dst.write(arr, 1)
        print(name, float(np.nanmin(arr)), float(np.nanmax(arr)), f"nan={int(np.isnan(arr).sum())}")


if __name__ == "__main__":
    sys.exit(main())
