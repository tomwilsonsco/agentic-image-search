"""Survey an area and pick dates for it: `python -m image_search 285000 775000 315000 805000 2023-05-01 2023-06-30`."""

import argparse
import logging
from datetime import date
from pathlib import Path

import numpy as np
from shapely.geometry import box

from image_search.archive import find_images
from image_search.config import SearchSettings
from image_search.grid import Grid
from image_search.mosaic import write_mosaic
from image_search.picker import pick_dates
from image_search.stats import survey


def main():
    defaults = SearchSettings()
    parser = argparse.ArgumentParser(prog="image_search", description=__doc__)
    for name in ("left", "bottom", "right", "top"):
        parser.add_argument(name, type=float, help="EPSG:27700 metres")
    parser.add_argument("start", type=date.fromisoformat)
    parser.add_argument("end", type=date.fromisoformat)
    parser.add_argument("--cell-size", type=int, default=defaults.cell_size_m)
    parser.add_argument("--max-cloud", type=float, default=defaults.max_cloud_pct)
    parser.add_argument("--mosaic", type=Path, help="GeoTIFF to write")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)

    settings = SearchSettings(cell_size_m=args.cell_size, max_cloud_pct=args.max_cloud)
    aoi = box(args.left, args.bottom, args.right, args.top)
    grid = Grid(aoi, settings.cell_size_m)
    wanted = grid.in_aoi()
    skipped = {}
    images = find_images(aoi, args.start, args.end, skipped=skipped)
    result = survey(images, grid, settings)
    result.failed |= skipped

    print(f"{len(images)} images, {wanted.sum()} cells of {grid.cell_size} m")
    covered = np.zeros(grid.shape, dtype=bool)
    for stats in result.stats:
        passed = stats.passes_on(grid, settings) & wanted
        covered |= passed
        percent = 100 * passed.sum() / wanted.sum()
        print(f"{stats.image.date}  {stats.image.tile}  {percent:5.1f}% of cells pass")
    print(f"All images together: {100 * covered.sum() / wanted.sum():.1f}%")
    for image_id, error in result.failed.items():
        print(f"COULD NOT USE {image_id}: {error}")

    pick = pick_dates(result.stats, grid, settings, args.start, args.end)
    print("\nPicked:" if pick.dates else "\nNo date has a clear cell")
    for d in pick.dates:
        print(f"{d.date}  {d.cells} cells, {d.days_from_midpoint:g} days from midpoint")
    print(f"Gaps: {pick.gaps.sum()} of {wanted.sum()} cells")
    if pick.gaps.any() and result.failed:
        print("Some images could not be used, so the gaps may not be real")
    if args.mosaic and pick.dates:
        write_mosaic(args.mosaic, grid, pick.images, pick.choice)
        print(f"Wrote {args.mosaic}")


if __name__ == "__main__":
    main()
