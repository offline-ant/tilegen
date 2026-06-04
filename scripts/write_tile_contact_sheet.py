#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# ///
from __future__ import annotations

import html
import json
import math
import os
import sys
from pathlib import Path

from lib.png_rgba import png_size

PADDING = 12
LABEL_H = 30
GAP = 8
MAX_COLUMNS = 5
MAX_PREVIEW_W = 256
MAX_PREVIEW_H = 192
# Keep in sync with src/ui/ground_projection.rs and scripts/render_assets.py.
ASSET_PROJECT_X = 0.875
ASSET_PROJECT_GROUND_Y = 0.75


def load_meta(path: Path) -> dict | None:
    meta_path = path.with_suffix(".meta.json")
    if not meta_path.exists():
        return None
    return json.loads(meta_path.read_text(encoding="utf-8"))


def overlay_svg(meta: dict | None, source_w: int, source_h: int, scale: float) -> str:
    if not meta:
        return ""
    cell = meta.get("cell") or {}
    cell_w = int(cell.get("w") or 0)
    cell_h = int(cell.get("h") or 0)
    if cell_w <= 0 or cell_h <= 0:
        return ""
    frames = meta.get("frames") or []
    lines: list[str] = []
    for frame in frames:
        index = int(frame.get("index", 0))
        ox = index * cell_w
        lines.append(f'<rect x="{ox * scale:.2f}" y="0" width="{cell_w * scale:.2f}" height="{cell_h * scale:.2f}" fill="none" stroke="#ffffff" stroke-opacity="0.22" stroke-width="1"/>')
        bounds = frame.get("alpha_bounds")
        if bounds:
            lines.append(
                f'<rect x="{(ox + bounds["x"]) * scale:.2f}" y="{bounds["y"] * scale:.2f}" width="{bounds["w"] * scale:.2f}" height="{bounds["h"] * scale:.2f}" fill="none" stroke="#53e6ff" stroke-opacity="0.76" stroke-width="1"/>'
            )
        anchor = frame.get("anchor") or {}
        ax = (ox + float(anchor.get("x", cell_w * 0.5))) * scale
        ay = float(anchor.get("y", cell_h * 0.5)) * scale
        lines.append(f'<path d="M {ax - 5:.2f} {ay:.2f} L {ax + 5:.2f} {ay:.2f} M {ax:.2f} {ay - 5:.2f} L {ax:.2f} {ay + 5:.2f}" stroke="#ff4fd8" stroke-width="1.4" stroke-opacity="0.92"/>')
        if meta.get("category") == "characters" and len(frames) == 8:
            world_angle = index * math.tau / 8.0
            dx = math.cos(world_angle)
            dy = math.sin(world_angle)
            sx = (dx - dy) * ASSET_PROJECT_X
            sy = (dx + dy) * ASSET_PROJECT_GROUND_Y
            mag = math.hypot(sx, sy) or 1.0
            ux = sx / mag
            uy = sy / mag
            length = 18.0 * scale
            ex = ax + ux * length
            ey = ay + uy * length
            left_x = ex - ux * 4.0 * scale - uy * 2.5 * scale
            left_y = ey - uy * 4.0 * scale + ux * 2.5 * scale
            right_x = ex - ux * 4.0 * scale + uy * 2.5 * scale
            right_y = ey - uy * 4.0 * scale - ux * 2.5 * scale
            lines.append(
                f'<path d="M {ax:.2f} {ay:.2f} L {ex:.2f} {ey:.2f} M {left_x:.2f} {left_y:.2f} L {ex:.2f} {ey:.2f} L {right_x:.2f} {right_y:.2f}" '
                f'stroke="#ffef6e" stroke-width="1.6" stroke-opacity="0.96" fill="none"/>'
            )
            lines.append(f'<text x="{(ox + 4) * scale:.2f}" y="{(cell_h - 5) * scale:.2f}" fill="#ffef6e" font-size="{9 * scale:.2f}" font-family="monospace">{index}</text>')
    return f'<svg class="overlay" viewBox="0 0 {source_w * scale:.2f} {source_h * scale:.2f}" aria-hidden="true">{"".join(lines)}</svg>'


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: write_tile_contact_sheet.py <png-dir> <output.html>", file=sys.stderr)
        return 2

    png_dir = Path(sys.argv[1])
    output = Path(sys.argv[2])
    pngs = sorted(png_dir.glob("*.png"))
    if not pngs:
        print(f"error: no png files found in {png_dir}", file=sys.stderr)
        return 1

    entries = [(png, *png_size(png), load_meta(png)) for png in pngs]
    fixed_32 = all((w, h) == (32, 32) for _, w, h, _ in entries)
    if fixed_32:
        max_w = 32
        max_h = 32
        columns = 5
        cell_w = 168
        cell_h = 58
    else:
        max_w = min(max(w for _, w, _, _ in entries), MAX_PREVIEW_W)
        max_h = min(max(h for _, _, h, _ in entries), MAX_PREVIEW_H)
        columns = min(MAX_COLUMNS, max(1, 1080 // max(max_w + 128, 180)))
        cell_w = max(max_w + 116, 168)
        cell_h = max(max_h + LABEL_H + GAP, 58)
    rows = math.ceil(len(pngs) / columns)
    width = PADDING * 2 + columns * cell_w
    height = PADDING * 2 + rows * cell_h

    cells = []
    for png, w, h, meta in entries:
        rel = html.escape(os.path.relpath(png, output.parent).replace(os.sep, "/"))
        label = html.escape(png.stem if fixed_32 else f"{png.stem} ({w}x{h})")
        if fixed_32:
            cells.append(f'<div class="cell"><img class="plain32" src="{rel}" alt=""><div class="label">{label}</div></div>')
            continue
        scale = min(max_w / w, max_h / h, 1.0)
        preview_w = max(1, int(round(w * scale)))
        preview_h = max(1, int(round(h * scale)))
        overlay = overlay_svg(meta, w, h, scale)
        bucket = html.escape((meta or {}).get("bucket", ""))
        extra = f'<br><span class="bucket">{bucket}</span>' if bucket else ""
        cells.append(
            f'<div class="cell"><div class="preview" style="width:{preview_w}px;height:{preview_h}px">'
            f'<img src="{rel}" alt="" style="width:{preview_w}px;height:{preview_h}px">{overlay}</div>'
            f'<div class="label">{label}{extra}</div></div>'
        )

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>
html, body {{ margin: 0; padding: 0; width: {width}px; min-height: {height}px; background: #17191c; color: #ddd8c9; font: 11px monospace; }}
.sheet {{ box-sizing: border-box; width: {width}px; min-height: {height}px; padding: {PADDING}px; display: grid; grid-template-columns: repeat({columns}, {cell_w}px); grid-auto-rows: {cell_h}px; }}
.cell {{ display: grid; grid-template-columns: {max_w + 10}px 1fr; align-items: center; gap: 8px; overflow: hidden; }}
.preview {{ position: relative; image-rendering: pixelated; background: repeating-conic-gradient(#2b2f35 0% 25%, #20242a 0% 50%) 50% / 8px 8px; border: 1px solid #444b54; overflow: hidden; }}
.preview img {{ position: absolute; inset: 0; image-rendering: pixelated; }}
.overlay {{ position: absolute; inset: 0; pointer-events: none; }}
.plain32 {{ width: 32px; height: 32px; image-rendering: pixelated; background: repeating-conic-gradient(#2b2f35 0% 25%, #20242a 0% 50%) 50% / 8px 8px; border: 1px solid #444b54; }}
.label {{ overflow-wrap: anywhere; line-height: 12px; }}
.bucket {{ color: #8fe9ff; }}
</style>
</head>
<body><div class="sheet">
{''.join(cells)}
</div></body>
</html>
""", encoding="utf-8")
    print(f"{width}x{height}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
