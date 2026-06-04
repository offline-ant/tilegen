#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# ///
"""Fail when generated character sprites touch the frame edge.

The character renderer outputs 1152x144 sheets containing eight 144x144 frames
that match the runtime 45-degree isometric facing directions. A non-transparent
pixel on the outer edge of a live/upright frame usually means the Blender camera,
anchor, or model extents are clipping the generated frame. Dead/prone sheets are
currently allowed to touch the bottom frame edge because their corpse/blood-pool
silhouettes intentionally use the full cell height.
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

from lib.png_rgba import PngRowsImage as PngImage
from lib.png_rgba import read_png_rows

FRAME_PX = 144
VIEW_COUNT = 8
EXPECTED_WIDTH = FRAME_PX * VIEW_COUNT
EXPECTED_HEIGHT = FRAME_PX


def edge_counts(image: PngImage, frame: int, margin: int, alpha_threshold: int) -> dict[str, int]:
    start_x = frame * FRAME_PX
    end_x = start_x + FRAME_PX
    counts = {"left": 0, "right": 0, "top": 0, "bottom": 0}
    for y, row in enumerate(image.rows):
        for x in range(start_x, end_x):
            alpha = row[x * image.channels + 3]
            if alpha <= alpha_threshold:
                continue
            local_x = x - start_x
            if local_x < margin:
                counts["left"] += 1
            if local_x >= FRAME_PX - margin:
                counts["right"] += 1
            if y < margin:
                counts["top"] += 1
            if y >= FRAME_PX - margin:
                counts["bottom"] += 1
    return counts


def validate_file(path: str, margin: int, alpha_threshold: int, skip_dead: bool) -> tuple[list[str], bool]:
    stem = os.path.splitext(os.path.basename(path))[0]
    if skip_dead and stem.endswith("_dead"):
        return [], True
    image = read_png_rows(path)
    if image.width != EXPECTED_WIDTH or image.height != EXPECTED_HEIGHT:
        return [
            f"character bounds validation failed: {path}: expected {EXPECTED_WIDTH}x{EXPECTED_HEIGHT}, "
            f"got {image.width}x{image.height}"
        ], False

    errors: list[str] = []
    for frame in range(VIEW_COUNT):
        counts = edge_counts(image, frame, margin, alpha_threshold)
        touched = {edge: count for edge, count in counts.items() if count > 0}
        if touched:
            detail = " ".join(f"{edge}={count}" for edge, count in touched.items())
            errors.append(
                f"character bounds validation failed: visual overflows {path} frame={frame} "
                f"margin_px={margin} edge_pixels={detail}; shrink or recenter the character spec"
            )
    return errors, False


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate generated character sprite frame bounds.")
    parser.add_argument("png_dir", nargs="?", default="asset_sources/build/generated/assets/characters/png")
    parser.add_argument("--margin", type=int, default=1, help="edge band width in pixels")
    parser.add_argument("--alpha-threshold", type=int, default=0)
    parser.add_argument("--include-dead", action="store_true", help="also validate *_dead corpse/prone sheets")
    args = parser.parse_args()

    if args.margin < 1:
        parser.error("--margin must be at least 1")
    paths = sorted(glob.glob(os.path.join(args.png_dir, "*.png")))
    if not paths:
        print(f"character bounds validation failed: no PNG files found in {args.png_dir}", file=sys.stderr)
        return 1

    errors: list[str] = []
    skipped = 0
    for path in paths:
        file_errors, was_skipped = validate_file(path, args.margin, args.alpha_threshold, not args.include_dead)
        errors.extend(file_errors)
        if was_skipped:
            skipped += 1
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print(f"character bounds validation passed files={len(paths) - skipped} skipped={skipped} margin_px={args.margin}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
