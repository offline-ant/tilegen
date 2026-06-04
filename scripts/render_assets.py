#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# ///
"""Generate runtime 3D/block assets through Blender.

This is the only generated model renderer entrypoint. It expands JSON specs,
asks Blender to render transparent frame PNGs, composes source sheets, and writes
sidecar metadata for the atlas builder.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from lib.png_rgba import read_png_rgba, write_png_rgba

TOOL_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = Path(os.environ.get("TILEGEN_PROJECT_ROOT", os.environ.get("PROJECT_ROOT", Path.cwd()))).resolve()
ASSET_SOURCE_DIR = Path(os.environ.get("ASSET_SOURCE_DIR", PROJECT_ROOT / "asset_sources")).resolve()
ASSET_BUILD_DIR = Path(os.environ.get("ASSET_BUILD_DIR", ASSET_SOURCE_DIR / "build")).resolve()
ASSET_OUTPUT_DIR = Path(os.environ.get("ASSET_OUTPUT_DIR", ASSET_BUILD_DIR / "generated" / "assets")).resolve()
RENDER_CACHE_PATH = ASSET_BUILD_DIR / "render-cache-v1.json"

CHARACTER_VIEW_COUNT = 8
# Character specs are authored facing local -Y. Character frame indices are a
# runtime-facing contract: frame 0 visually faces game +X, then frames advance
# through the eight 45-degree game directions. The Blender camera's ground-plane
# projection is vertically opposite the runtime projection, so model-space frame
# angles are generated in the compensated order below rather than raw game-world
# angles.
CARDINAL_FRAME_COUNT = 4
WANG_FRAME_COUNT = 16
SOURCE_TILE_W_PX = 112.0
SOURCE_TILE_H_PX = 96.0
GENERATED_SOURCE_SCALE_PX = 64.0
ASSET_PROJECT_X = SOURCE_TILE_W_PX * 0.5 / GENERATED_SOURCE_SCALE_PX
ASSET_PROJECT_GROUND_Y = SOURCE_TILE_H_PX * 0.5 / GENERATED_SOURCE_SCALE_PX
ASSET_PROJECT_ZY = 0.6373774391990981  # sqrt(2 * (ASSET_PROJECT_X^2 - ASSET_PROJECT_GROUND_Y^2))
# Landmark specs are authored in game-local footprint coordinates with local -Y
# as the default/front/access side. The Blender backend converts world-object
# game XY to Blender XY before projection, preserving Z/up, so these frame
# angles are plain semantic game-space rotations: front -Y -> north/east/south/west.
LANDMARK_ACCESS_FRAMES = (
    ("access_north", 0.0),
    ("access_east", math.tau / 4.0),
    ("access_south", math.tau / 2.0),
    ("access_west", -math.tau / 4.0),
)

PROFILES = {
    "unit_144": {
        "bucket": "unit_144", "sourceW": 144, "sourceH": 144,
        "projectX": ASSET_PROJECT_X, "projectGroundY": ASSET_PROJECT_GROUND_Y, "projectZY": ASSET_PROJECT_ZY,
        "projectScale": GENERATED_SOURCE_SCALE_PX,
    },
    "iso_256": {
        "bucket": "iso_256", "sourceW": 256, "sourceH": 256,
        "projectX": ASSET_PROJECT_X, "projectGroundY": ASSET_PROJECT_GROUND_Y, "projectZY": ASSET_PROJECT_ZY,
        "projectScale": GENERATED_SOURCE_SCALE_PX,
    },
    "iso_large_640": {
        "bucket": "iso_large_640", "sourceW": 640, "sourceH": 640,
        "projectX": ASSET_PROJECT_X, "projectGroundY": ASSET_PROJECT_GROUND_Y, "projectZY": ASSET_PROJECT_ZY,
        "projectScale": GENERATED_SOURCE_SCALE_PX * 2.0,
    },
}

PALETTE = {
    "grass_dark": "#5f862f", "grass": "#78a942", "grass_light": "#a6ca54", "grass_shadow": "#6f9638",
    "dead_grass": "#c7b454", "tiny_bone": "#e8ddb9", "mushroom_cap": "#c95b45", "mushroom_stem": "#e4cf9b",
    "forest_shadow": "#406d2e", "forest": "#5e9234", "moss": "#86b846", "soil": "#9a7139",
    "crop": "#d8ad39", "crop_light": "#f2ca5f", "furrow": "#8a5d2f", "dirt_bed": "#aa7242",
    "dirt": "#ca9254", "dirt_light": "#e6b56f", "dirt_dark": "#a87647", "dirt_pebble": "#bd8b5d",
    "dirt_cool_shadow": "#9a8876", "rut_shadow": "#9a714e", "rut_highlight": "#f0ca86", "road_outline": "#6d4b32",
    "dirt_edge_dark": "#8f623c", "dirt_edge": "#d9a462", "dirt_edge_shadow": "#9a6c42",
    "stone": "#8f8e82", "stone_light": "#b9b29e", "stone_dark": "#686b70", "stone_warm": "#a99a7f",
    "stone_bed": "#787970", "mortar": "#d1c5ad", "curb": "#aaa18d", "curb_dark": "#67665f",
    "wood": "#8c552b", "wood_light": "#c27a38", "wood_dark": "#5b3319", "timber": "#7d4822",
    "roof": "#d9582a", "roof_dark": "#9f321f", "plaster": "#e8c98d", "plaster_dark": "#cda465",
    "glass": "#b9e4f7", "gold": "#f2c85d", "fire": "#f2a23b", "water": "#2d7c9f",
    "water_light": "#62b8d0", "water_foam": "#bce3e4", "edge": "#8bc05a", "edge_dark": "#4f8438",
    "leaf_dark": "#5f8f2d", "leaf": "#82ba38", "leaf_light": "#badb54", "trunk_dark": "#5b3419", "trunk": "#a56532",
    "bone": "#e1d5b4", "bone_light": "#f4edcf", "bone_shadow": "#b7a783",
    "necromancy_cyan": "#6df8e6", "necromancy_lime": "#80f05f", "shadow_purple": "#6540b8", "holy_gold": "#f4d36d",
    "robe": "#512477", "robe_dark": "#1d102f", "trim": "#80f05f", "hat": "#251341", "staff": "#5a351c", "orb": "#6df8e6", "eye": "#55d8ff",
    "market_dark": "#9c7550", "market": "#c89c63", "market_light": "#e0bd80", "market_line": "#efcf90",
    "packed_dark": "#9b805e", "packed": "#c2a06f", "packed_light": "#d9bc87",
    "iron": "#7f8588", "iron_dark": "#4d545a", "rut": "#b68150", "rut_dark": "#875933",
    "mud": "#79623e", "mud_dark": "#4f432e", "mud_mid": "#8d754b", "wet": "#566b69", "wet_light": "#7e9692", "shine": "#b6c2b2",
    "rim": "#7b5a35", "rim_hi": "#b0844a", "side": "#5d4029", "inner": "#352b25", "gap": "#171414", "root": "#5a341c",
    "plate": "#9a8a66", "plate_hi": "#c6b486", "socket": "#5d4c3c", "spike": "#d1c2a0",
    "vine_wood": "#6b4627", "vine_dark": "#3e5623", "vine": "#668737", "vine_light": "#91b84d",
}

LARGE_LANDMARKS = {
    "church", "barracks", "mansion", "castle_keep", "city_hall", "watchtower", "orphanage", "house_2x2",
    "gatehouse", "inn", "smith", "stable", "quarry", "ruin", "goblin_warren", "scrap_barricade", "roadblock",
    "market_stall_red", "market_stall_blue",
}

DAYTIME_SHADOW_RGB = (34, 33, 38)
DAYTIME_SHADOW_ALPHA_SCALE = 0.66
DAYTIME_SHADOW_ALPHA_CAP = 156
SHADOW_NOISE_ALPHA_CUTOFF = 48
TRANSPARENT_ALPHA_CUTOFF = 8

CACHE_VERSION = 1
TRACKED_ENV_KEYS = (
    "BLENDER_ASSET_SAMPLES",
    "BLENDER_ASSET_SUN_X",
    "BLENDER_ASSET_SUN_Y",
    "BLENDER_ASSET_SUN_Z",
    "BLENDER_ASSET_SUN_ANGLE",
    "BLENDER_ASSET_ORTHO_FACTOR",
)
WORLD_CATEGORIES = ("tiles", "landmarks", "scenery")
VALID_ASSET_CATEGORIES = (*WORLD_CATEGORIES, "characters")


def clone(value: Any) -> Any:
    return json.loads(json.dumps(value))


def cuboid(color: str, pos: list[float], size: list[float], **extra: Any) -> dict[str, Any]:
    return {"type": "cuboid", "color": color, "pos": pos, "size": size, **extra}


def poly(color: str, points: list[list[float]], **extra: Any) -> dict[str, Any]:
    return {"type": "poly", "color": color, "points": points, **extra}


def top_rect(color: str, x0: float, y0: float, x1: float, y1: float, z: float, **extra: Any) -> dict[str, Any]:
    return poly(color, [[x0, y0, z], [x1, y0, z], [x1, y1, z], [x0, y1, z]], **extra)


def chamfered_rect(color: str, x0: float, y0: float, x1: float, y1: float, z: float, **extra: Any) -> dict[str, Any]:
    c = min(0.025, abs(x1 - x0) * 0.18, abs(y1 - y0) * 0.18)
    return poly(color, [[x0+c,y0,z],[x1-c,y0,z],[x1,y0+c,z],[x1,y1-c,z],[x1-c,y1,z],[x0+c,y1,z],[x0,y1-c,z],[x0,y0+c,z]], **extra)


def slanted_rect(color: str, cx: float, cy: float, w: float, h: float, angle: float, z: float, **extra: Any) -> dict[str, Any]:
    ca, sa = math.cos(angle), math.sin(angle)
    pts = []
    for x, y in [[-w/2,-h/2],[w/2,-h/2],[w/2,h/2],[-w/2,h/2]]:
        pts.append([cx + x*ca - y*sa, cy + x*sa + y*ca, z])
    return poly(color, pts, **extra)


def bits_for_frame(index: int) -> dict[str, Any]:
    return {"label": format(index, "04b"), "n": bool(index & 8), "e": bool(index & 4), "s": bool(index & 2), "w": bool(index & 1)}


def wall_parts(bits: dict[str, Any]) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    active = any(bits[k] for k in ["n", "e", "s", "w"])
    if not active:
        return parts

    # Wall Wang bits are now authored as vertex/junction masks. Runtime edge
    # barriers will derive one sprite per grid vertex. Each active bit renders a
    # deliberately over-long arm; render postprocessing clips it at the visual
    # edge midpoint, so neighboring vertex sprites form one continuous wall
    # without Blender bevel/end-cap gaps at the join.
    wall_w = 0.34
    arm_len = 2.0
    center_w = 0.44

    def add_block(pos: list[float], size: list[float], *, cap_axis: str | None) -> None:
        parts.append(cuboid("stone_dark", [pos[0], pos[1], 0.08], [size[0] + 0.08, size[1] + 0.08, 0.16], strokeWidth=0.38))
        parts.append(cuboid("stone", [pos[0], pos[1], 0.40], [size[0], size[1], 0.64], strokeWidth=0.55))
        if cap_axis == "x":
            cap = [size[0] + 0.08, 0.20, 0.16]
        elif cap_axis == "y":
            cap = [0.20, size[1] + 0.08, 0.16]
        else:
            cap = [size[0] + 0.10, size[1] + 0.10, 0.18]
        parts.append(cuboid("stone_light", [pos[0], pos[1], 0.78], cap, strokeWidth=0.46))

    def add_stub(dx: float, dy: float) -> None:
        if dx != 0.0:
            add_block([dx * arm_len * 0.5, 0.0], [arm_len, wall_w], cap_axis="x")
        else:
            add_block([0.0, dy * arm_len * 0.5], [wall_w, arm_len], cap_axis="y")

    if bits["n"]: add_stub(0.0, -1.0)
    if bits["s"]: add_stub(0.0, 1.0)
    if bits["e"]: add_stub(1.0, 0.0)
    if bits["w"]: add_stub(-1.0, 0.0)

    add_block([0.0, 0.0], [center_w, center_w], cap_axis=None)
    parts.append(cuboid("stone_light", [0.0, 0.0, 0.98], [0.24, 0.24, 0.20], strokeWidth=0.34))
    return parts



def fence_parts(bits: dict[str, Any]) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    active = any(bits[k] for k in ["n", "e", "s", "w"])
    if not active:
        return parts

    # Small rail fence: readable terrain dressing, not the heavier palisade.
    arm_len = 2.0
    post_gap = 0.30
    post_size = 0.13
    post_h = 0.54
    rail_h = 0.08

    def add_post(x: float, y: float, *, center: bool = False) -> None:
        size = post_size * (1.15 if center else 1.0)
        parts.append(cuboid("wood_dark", [x, y, 0.11], [size + 0.035, size + 0.035, 0.10], strokeWidth=0.24, material="storybook_wood_natural"))
        parts.append(cuboid("wood", [x, y, 0.34], [size, size, post_h], strokeWidth=0.32, material="storybook_wood_natural"))
        parts.append(cuboid("wood_light", [x - size * 0.12, y - size * 0.10, 0.52], [size * 0.58, size * 0.52, 0.16], strokeWidth=0.18, material="storybook_wood_natural", light=1.08))
        parts.append(cuboid("wood_tip", [x, y, 0.68], [size * 0.72, size * 0.72, 0.10], strokeWidth=0.18, material="storybook_wood_natural"))

    def add_rail(pos: list[float], size: list[float], *, light: float, color: str) -> None:
        parts.append(cuboid(color, pos, size, strokeWidth=0.24, material="storybook_wood_natural", light=light))

    def add_stub(dx: float, dy: float) -> None:
        horizontal = dx != 0.0
        cx = dx * arm_len * 0.5
        cy = dy * arm_len * 0.5
        if horizontal:
            add_rail([cx, -0.055, 0.30], [arm_len, rail_h, 0.12], light=0.92, color="wood_dark")
            add_rail([cx, 0.055, 0.43], [arm_len, rail_h, 0.11], light=1.04, color="wood")
            for i in range(1, 7):
                add_post(dx * post_gap * i, 0.0)
        else:
            add_rail([-0.055, cy, 0.30], [rail_h, arm_len, 0.12], light=0.92, color="wood_dark")
            add_rail([0.055, cy, 0.43], [rail_h, arm_len, 0.11], light=1.04, color="wood")
            for i in range(1, 7):
                add_post(0.0, dy * post_gap * i)

    if bits["n"]: add_stub(0.0, -1.0)
    if bits["s"]: add_stub(0.0, 1.0)
    if bits["e"]: add_stub(1.0, 0.0)
    if bits["w"]: add_stub(-1.0, 0.0)

    add_post(0.0, 0.0, center=True)
    return parts



def palisade_parts(bits: dict[str, Any]) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    active = any(bits[k] for k in ["n", "e", "s", "w"])
    if not active:
        return parts

    # Dense upright house-style timber beams. This stays below the stone wall
    # silhouette while reading as a real non-traversable palisade.
    arm_len = 2.0
    post_gap = 0.22
    post_size = 0.17

    def add_log(x: float, y: float, index: int, *, center: bool = False) -> None:
        size = post_size * (1.14 if center else 1.0)
        height = 0.58 + (0.03 if index % 2 == 0 else 0.0)
        body_z = 0.10 + height * 0.5
        color = "wood" if index % 2 == 0 else "timber"
        light = 1.03 if index % 2 == 0 else 0.98
        parts.append(cuboid("wood_dark", [x, y, 0.075], [size + 0.045, size + 0.045, 0.11], strokeWidth=0.28, material="storybook_wood_natural"))
        parts.append(cuboid(color, [x, y, body_z], [size, size, height], strokeWidth=0.36, material="storybook_wood_natural", light=light))
        parts.append(cuboid("wood_light", [x - size * 0.16, y - size * 0.12, body_z + height * 0.12], [size * 0.36, size * 0.30, height * 0.72], strokeWidth=0.12, material="storybook_wood_natural", light=1.08, castsShadow=False))
        parts.append(cuboid("wood_groove", [x, y, body_z - height * 0.18], [size * 1.04, size * 1.04, 0.035], strokeWidth=0.10, material="storybook_wood_natural", light=0.95, castsShadow=False))
        parts.append(cuboid("wood_groove", [x, y, body_z + height * 0.18], [size * 1.04, size * 1.04, 0.035], strokeWidth=0.10, material="storybook_wood_natural", light=0.95, castsShadow=False))
        parts.append(cuboid("wood_light", [x, y, 0.10 + height + 0.05], [size * 0.66, size * 0.66, 0.10], strokeWidth=0.22, material="storybook_wood_natural", light=1.02))

    def add_lashing(pos: list[float], size: list[float]) -> None:
        parts.append(cuboid("wood_groove", pos, size, strokeWidth=0.18, material="storybook_wood_natural", light=0.92, castsShadow=False))

    def add_stub(dx: float, dy: float) -> None:
        horizontal = dx != 0.0
        cx = dx * arm_len * 0.5
        cy = dy * arm_len * 0.5
        if horizontal:
            add_lashing([cx, 0.0, 0.34], [arm_len, 0.055, 0.055])
            add_lashing([cx, 0.0, 0.58], [arm_len, 0.055, 0.055])
            for i in range(1, 9):
                add_log(dx * post_gap * i, 0.0, i)
        else:
            add_lashing([0.0, cy, 0.34], [0.055, arm_len, 0.055])
            add_lashing([0.0, cy, 0.58], [0.055, arm_len, 0.055])
            for i in range(1, 9):
                add_log(0.0, dy * post_gap * i, i)

    if bits["n"]: add_stub(0.0, -1.0)
    if bits["s"]: add_stub(0.0, 1.0)
    if bits["e"]: add_stub(1.0, 0.0)
    if bits["w"]: add_stub(-1.0, 0.0)

    add_log(0.0, 0.0, 0, center=True)
    return parts



def stone_gate_parts(orientation: str, closed: bool) -> list[dict[str, Any]]:
    # Orientation names are the game-space line axis of the wall/gate asset.
    # "ew" spans a south tile edge; "ns" spans an east tile edge.
    ew = orientation == "ew"
    parts = [cuboid("stone_dark", [-.54,0,.55] if ew else [0,-.54,.55], [.30,.34,1.0] if ew else [.34,.30,1.0], strokeWidth=.6), cuboid("stone", [.54,0,.55] if ew else [0,.54,.55], [.30,.34,1.0] if ew else [.34,.30,1.0], strokeWidth=.6), cuboid("stone", [0,0,1.26], [1.32,.40,.24] if ew else [.40,1.32,.24], strokeWidth=.65)]
    if closed:
        parts.append(cuboid("wood", [0,0,.50], [.78,.12,.74] if ew else [.12,.78,.74], strokeWidth=.35))
    return parts


def transform_parts(parts: list[dict[str, Any]], offset: list[float], scale: float = 1.0) -> list[dict[str, Any]]:
    out = []
    for part in parts:
        p = clone(part)
        if "pos" in p:
            p["pos"] = [p["pos"][0]*scale+offset[0], p["pos"][1]*scale+offset[1], p["pos"][2]*scale+offset[2]]
        if "size" in p:
            p["size"] = [p["size"][0]*scale, p["size"][1]*scale, p["size"][2]*scale]
        if "points" in p:
            p["points"] = [[x*scale+offset[0], y*scale+offset[1], z*scale+offset[2]] for x,y,z in p["points"]]
        out.append(p)
    return out


def base_tree_parts() -> list[dict[str, Any]]:
    # Tall, chunky storybook trees: broad toy-like canopy stacks with a visible
    # trunk. Runtime draws generated assets at 0.5x source pixels, so trees need
    # to occupy much more than a tiny cropped corner of their iso_256 source cell.
    return [
        cuboid("trunk_dark", [-.08, .09, .90], [.30, .28, 1.80], strokeWidth=.42),
        cuboid("trunk", [.10, -.06, 1.00], [.24, .22, 2.00], strokeWidth=.42),
        cuboid("leaf_dark", [-.22, .12, 1.66], [.72, .66, .70], strokeWidth=.18, castsShadow=False),
        cuboid("leaf", [.04, -.08, 2.02], [.80, .72, .80], strokeWidth=.18, castsShadow=False),
        cuboid("leaf_dark", [-.08, .14, 2.42], [.62, .56, .66], strokeWidth=.16, castsShadow=False),
        cuboid("leaf", [-.16, -.18, 2.74], [.66, .56, .64], strokeWidth=.16, castsShadow=False),
        cuboid("leaf_light", [.00, -.18, 3.12], [.46, .38, .50], strokeWidth=.14, castsShadow=False),
        cuboid("leaf_light", [-.26, .02, 3.38], [.36, .32, .40], strokeWidth=.14, castsShadow=False),
    ]


def tree_parts(variant: str = "single") -> list[dict[str, Any]]:
    base = base_tree_parts()
    if variant == "single": return base
    if variant == "pair": return transform_parts(base, [-.18,.12,0], .88) + transform_parts(base, [.24,-.12,0], .74)
    if variant == "tall_sapling": return transform_parts(base, [-.12,.05,0], 1.04) + transform_parts(base, [.28,-.20,0], .52)
    return base


def boulder_parts() -> list[dict[str, Any]]:
    # Tile-blocking boulder silhouette: one low-poly rough stone mass, not a
    # stack of cuboids or brick blocks. Keep it broad enough to read as occupying
    # a full 1x1 blocker landmark while leaving the footprint inside one tile.
    return [
        {"type": "rock", "color": "stone", "material": "plain_stone", "pos": [0.0, 0.0, 0.70], "size": [2.10, 1.68, 1.38], "rotZ": -0.18, "light": 1.02},
    ]


def model_parts(model: dict[str, Any]) -> list[dict[str, Any]]:
    f = model["feature"]
    if f == "tree": return tree_parts(model.get("variant", "single"))
    if f == "boulder": return boulder_parts()
    if f == "stone_gate": return stone_gate_parts(model.get("orientation", "ew"), bool(model.get("closed", False)))
    if f == "stone_gate_closed": return stone_gate_parts(model.get("orientation", "ew"), True)
    raise ValueError(f"unknown model feature {f}")


def wang_parts(spec: dict[str, Any], bits: dict[str, Any]) -> list[dict[str, Any]]:
    f = spec["wang"]["feature"]
    if f == "stone_wall": return wall_parts(bits)
    if f == "fence": return fence_parts(bits)
    if f == "palisade": return palisade_parts(bits)
    raise ValueError(f"unknown wang feature {f}")


def expand_base_spec(raw: dict[str, Any], spec_path: Path) -> dict[str, Any]:
    spec = clone(raw)
    if "wang" in spec:
        spec["frames"] = []
        for index in range(WANG_FRAME_COUNT):
            bits = bits_for_frame(index)
            frame = {"label": f"nesw_{bits['label']}", "angle": 0, "viewIndex": index, "parts": wang_parts(spec, bits)}
            if spec["wang"].get("feature") in {"stone_wall", "fence", "palisade"}:
                frame["wallClipMask"] = index
            spec["frames"].append(frame)
        spec.pop("parts", None)
    else:
        tree_variants = spec.get("model", {}).get("variants") if spec.get("model", {}).get("feature") == "tree" else None
        if tree_variants:
            spec["frames"] = []
            for variant in tree_variants:
                for view in range(CARDINAL_FRAME_COUNT):
                    spec["frames"].append({"label": f"{variant}_view_{view}", "angle": view * math.tau / CARDINAL_FRAME_COUNT, "viewIndex": view, "parts": tree_parts(variant)})
        else:
            if "model" in spec:
                spec["parts"] = model_parts(spec["model"])
            if "parts" not in spec:
                raise ValueError(f"invalid spec {spec_path}")
            frame_count = int(spec.get("frameCount", CARDINAL_FRAME_COUNT))
            frame_mode = spec.get("frameMode", "rotations")
            spec["frames"] = []
            for index in range(frame_count):
                angle = 0 if frame_mode == "static" else index * math.tau / CARDINAL_FRAME_COUNT
                spec["frames"].append({"label": f"static_{index}" if frame_mode == "static" else f"view_{index}", "angle": angle, "viewIndex": index % CARDINAL_FRAME_COUNT, "parts": clone(spec["parts"])})
    if "modelScale" in spec:
        # modelScale was intentionally removed: it created a second, hidden
        # coordinate space for authored models. Bake scale into each part's
        # pos/size/points so every spec uses the same world-unit coordinates.
        raise ValueError(f"unsupported modelScale in {spec_path}; bake scale into part coordinates")
    for i, frame in enumerate(spec["frames"]):
        if not isinstance(frame.get("parts"), list):
            raise ValueError(f"invalid expanded spec {spec_path} frame {i}")
    return spec


def expand_character(raw: dict[str, Any], spec_path: Path) -> dict[str, Any]:
    if not raw.get("id") or not isinstance(raw.get("parts"), list):
        raise ValueError(f"invalid character spec {spec_path}")
    is_dead = raw["id"].endswith("_dead")
    spec = clone(raw)
    spec["category"] = "characters"
    spec["bucket"] = "unit_144"
    spec["frames"] = []
    for index in range(CHARACTER_VIEW_COUNT):
        parts = []
        for part in clone(spec["parts"]):
            part.setdefault("type", "cuboid")
            parts.append(part)
        spec["frames"].append({"label": f"view_{index}", "angle": -index * math.tau / CHARACTER_VIEW_COUNT, "viewIndex": index, "parts": parts})
    return spec


def bucket_for_world(spec_id: str) -> tuple[str, str | None]:
    if spec_id in LARGE_LANDMARKS:
        return "iso_large_640", "large_landmark_shadow_margin"
    return "iso_256", None


def expand_world(raw: dict[str, Any], spec_path: Path, category: str) -> dict[str, Any]:
    spec = expand_base_spec(raw, spec_path)
    if category == "landmarks":
        base_parts = clone(spec["frames"][0]["parts"])
        spec["frames"] = [
            {"label": label, "angle": angle, "viewIndex": index, "parts": clone(base_parts)}
            for index, (label, angle) in enumerate(LANDMARK_ACCESS_FRAMES)
        ]
    bucket, reason = bucket_for_world(spec["id"])
    spec["category"] = category
    spec["bucket"] = bucket
    spec["bucketReason"] = reason
    return spec


def camera_elevation_for_profile(profile: dict[str, Any]) -> float:
    project_x = float(profile["projectX"])
    ground_y = float(profile["projectGroundY"])
    zy = float(profile["projectZY"])
    implied_x = math.sqrt(ground_y * ground_y + zy * zy * 0.5)
    if abs(implied_x - project_x) > 1e-6:
        raise ValueError(
            f"projection profile {profile['bucket']} violates yaw-45 orthographic constraint: "
            f"projectX={project_x:.12f}, implied={implied_x:.12f} from projectGroundY/projectZY"
        )
    return math.atan((ground_y * math.sqrt(2.0)) / zy)


def projected_ground_origin_anchor(profile: dict[str, Any], render: dict[str, Any]) -> dict[str, float]:
    source_w = float(profile["sourceW"])
    source_h = float(profile["sourceH"])
    project_scale = float(profile["projectScale"])
    elevation = camera_elevation_for_profile(profile)
    target_z = float(render.get("targetZ", 0.72 if profile["bucket"] == "unit_144" else 0.55))
    ortho_scale = source_h / project_scale * float(render.get("orthoScaleFactor", 1.42))
    camera_shift_y = float(render.get("cameraShiftY", 0.0))
    return {
        "x": source_w * 0.5,
        "y": source_h * (0.5 + target_z * math.cos(elevation) / ortho_scale + camera_shift_y),
    }


def anchor_for(spec: dict[str, Any], profile: dict[str, Any], render: dict[str, Any], frame_index: int) -> dict[str, float]:
    per_frame_anchors = spec.get("anchorPxByFrame")
    if per_frame_anchors is not None:
        if frame_index >= len(per_frame_anchors):
            raise ValueError(f"{spec['category']}/{spec['id']} missing anchorPxByFrame for frame {frame_index}")
        anchor = per_frame_anchors[frame_index]
        if not isinstance(anchor, list) or len(anchor) != 2:
            raise ValueError(f"{spec['category']}/{spec['id']} anchorPxByFrame frame {frame_index} must be [x, y]")
        return {"x": float(anchor[0]), "y": float(anchor[1])}
    shared_anchor = spec.get("anchorPx")
    if shared_anchor is not None:
        if not isinstance(shared_anchor, list) or len(shared_anchor) != 2:
            raise ValueError(f"{spec['category']}/{spec['id']} anchorPx must be [x, y]")
        return {"x": float(shared_anchor[0]), "y": float(shared_anchor[1])}
    return projected_ground_origin_anchor(profile, render)


def clean_spec_output(category: str, spec_id: str) -> None:
    directory = ASSET_OUTPUT_DIR / category / "png"
    directory.mkdir(parents=True, exist_ok=True)
    for suffix in (".png", ".meta.json"):
        path = directory / f"{spec_id}{suffix}"
        if path.exists():
            path.unlink()


def display_path(path: Path) -> str:
    try:
        return path.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        try:
            return path.relative_to(TOOL_ROOT).as_posix()
        except ValueError:
            return path.as_posix()


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def collect_specs(group: str, assets: list[str] | None = None, character_id: str | None = None) -> tuple[list[dict[str, Any]], set[str]]:
    specs: list[dict[str, Any]] = []
    scanned_categories: set[str] = set()
    if character_id is not None:
        if assets:
            raise SystemExit("error: use either --asset or --character, not both")
        assets = [f"characters/{character_id}"]
    if assets:
        seen: set[str] = set()
        for asset in assets:
            try:
                category, spec_id = asset.split("/", 1)
            except ValueError:
                raise SystemExit("error: --asset must be CATEGORY/ID, e.g. landmarks/house_2x2 or characters/lich")
            if category not in VALID_ASSET_CATEGORIES or not spec_id:
                raise SystemExit(f"error: invalid asset {asset!r}; category must be one of {', '.join(VALID_ASSET_CATEGORIES)}")
            key = f"{category}/{spec_id}"
            if key in seen:
                continue
            seen.add(key)
            spec_path = ASSET_SOURCE_DIR / category / "specs" / f"{spec_id}.json"
            if not spec_path.exists():
                raise SystemExit(f"error: asset spec not found: {spec_path}")
            raw = read_json(spec_path)
            if raw.get("id") != spec_id:
                raise SystemExit(f"error: {spec_path} has id {raw.get('id')!r}, expected {spec_id!r}")
            if category == "characters":
                specs.append(expand_character(raw, spec_path))
            else:
                specs.append(expand_world(raw, spec_path, category))
        return specs, set()
    if group in {"all", "world"}:
        for category in WORLD_CATEGORIES:
            scanned_categories.add(category)
            spec_dir = ASSET_SOURCE_DIR / category / "specs"
            for path in sorted(spec_dir.glob("*.json")):
                specs.append(expand_world(read_json(path), path, category))
    if group in {"all", "characters"}:
        scanned_categories.add("characters")
        spec_dir = ASSET_SOURCE_DIR / "characters" / "specs"
        for path in sorted(spec_dir.glob("*.json")):
            specs.append(expand_character(read_json(path), path))
    return specs, scanned_categories


def clean_stale_outputs(category: str, live_ids: set[str]) -> None:
    output_dir = ASSET_OUTPUT_DIR / category / "png"
    output_dir.mkdir(parents=True, exist_ok=True)
    for old in output_dir.iterdir():
        if not (old.suffix == ".png" or old.name.endswith(".meta.json")):
            continue
        stem = old.name[:-len(".meta.json")] if old.name.endswith(".meta.json") else old.stem
        if stem not in live_ids:
            old.unlink()

def clean_selected_outputs(specs: list[dict[str, Any]], scanned_categories: set[str]) -> None:
    ids_by_category: dict[str, set[str]] = {category: set() for category in scanned_categories}
    for spec in specs:
        if spec["category"] in scanned_categories:
            ids_by_category[spec["category"]].add(spec["id"])
    for category, live_ids in ids_by_category.items():
        clean_stale_outputs(category, live_ids)


def cleanup_alpha(pixels: bytearray, threshold: int = TRANSPARENT_ALPHA_CUTOFF) -> None:
    for i in range(0, len(pixels), 4):
        if pixels[i+3] <= threshold:
            pixels[i:i+4] = b"\x00\x00\x00\x00"


def apply_wall_junction_clip(pixels: bytearray, width: int, height: int, profile: dict[str, Any], anchor: dict[str, float], mask: int) -> None:
    if mask == 0:
        for i in range(0, len(pixels), 4):
            pixels[i:i+4] = b"\x00\x00\x00\x00"
        return

    # Render wall arms long, then cut the finished PNG with literal vertical
    # image-space slice lines. This intentionally preserves shadows cast into
    # the slice by geometry outside the slice, so repeated vertex sprites read as
    # one continuous rendered wall rather than separately capped 3D chunks.
    ax = float(anchor["x"])
    # Each wall-junction arm clips at the projected midpoint of the adjacent
    # tile edge. Derive that source-space distance from the same profile used to
    # render the PNG; there is no wall-only preview projection.
    half_tile_x = float(profile["projectX"]) * float(profile["projectScale"]) * 0.5
    overlap_px = 2.0
    left_cut = ax - half_tile_x - overlap_px if mask & 0b0011 else -1.0e9
    right_cut = ax + half_tile_x + overlap_px if mask & 0b1100 else 1.0e9

    for y in range(height):
        for x in range(width):
            i = (y * width + x) * 4
            if pixels[i + 3] == 0:
                continue
            px = x + 0.5
            if px < left_cut or px > right_cut:
                pixels[i:i+4] = b"\x00\x00\x00\x00"


def apply_daytime_shadow_style(pixels: bytearray) -> None:
    # Blender shadow catchers render black alpha. Runtime PNG compositing has no
    # lighting pass, so bake the visual style here: cool blue-purple, translucent
    # sunny-day shadows. The same pass is written back to build-frame PNGs so
    # individual rendered frames are reviewable without raw black catcher pixels.
    for i in range(0, len(pixels), 4):
        r, g, b, a = pixels[i], pixels[i+1], pixels[i+2], pixels[i+3]
        if 0 < a < 245 and r < 35 and g < 40 and b < 35:
            if a <= SHADOW_NOISE_ALPHA_CUTOFF:
                pixels[i:i+4] = b"\x00\x00\x00\x00"
            else:
                pixels[i] = DAYTIME_SHADOW_RGB[0]
                pixels[i+1] = DAYTIME_SHADOW_RGB[1]
                pixels[i+2] = DAYTIME_SHADOW_RGB[2]
                pixels[i+3] = min(DAYTIME_SHADOW_ALPHA_CAP, int(round(a * DAYTIME_SHADOW_ALPHA_SCALE)))
        elif a <= TRANSPARENT_ALPHA_CUTOFF:
            pixels[i:i+4] = b"\x00\x00\x00\x00"


def alpha_bounds(pixels: bytearray, image_w: int, x0: int, y0: int, w: int, h: int) -> dict[str, int] | None:
    min_x, min_y, max_x, max_y = w, h, -1, -1
    for y in range(h):
        for x in range(w):
            if pixels[((y0+y)*image_w + x0+x)*4 + 3]:
                min_x, min_y = min(min_x, x), min(min_y, y)
                max_x, max_y = max(max_x, x), max(max_y, y)
    if max_x < 0:
        return None
    return {"x": min_x, "y": min_y, "w": max_x - min_x + 1, "h": max_y - min_y + 1}


def compose_sheet(spec: dict[str, Any], frame_paths: list[Path], profile: dict[str, Any], render: dict[str, Any], out_path: Path) -> tuple[int, int, bytearray]:
    cell_w, cell_h = int(profile["sourceW"]), int(profile["sourceH"])
    width, height = cell_w * len(frame_paths), cell_h
    pixels = bytearray(width * height * 4)
    for index, frame_path in enumerate(frame_paths):
        fw, fh, fp = read_png_rgba(frame_path)
        if (fw, fh) != (cell_w, cell_h):
            raise ValueError(f"{frame_path} was {fw}x{fh}, expected {cell_w}x{cell_h}")
        apply_daytime_shadow_style(fp)
        clip_mask = spec["frames"][index].get("wallClipMask")
        if clip_mask is not None:
            apply_wall_junction_clip(fp, fw, fh, profile, anchor_for(spec, profile, render, index), int(clip_mask))
        cleanup_alpha(fp)
        write_png_rgba(frame_path, fw, fh, fp)
        for y in range(cell_h):
            src = y * cell_w * 4
            dst = (y * width + index * cell_w) * 4
            pixels[dst:dst+cell_w*4] = fp[src:src+cell_w*4]
    write_png_rgba(out_path, width, height, pixels)
    return width, height, pixels


def metadata_for(spec: dict[str, Any], profile: dict[str, Any], render: dict[str, Any], width: int, height: int, pixels: bytearray) -> dict[str, Any]:
    frames = []
    for index, frame in enumerate(spec["frames"]):
        anchor = anchor_for(spec, profile, render, index)
        bounds = alpha_bounds(pixels, width, index * profile["sourceW"], 0, profile["sourceW"], profile["sourceH"])
        clipped = bool(bounds and (bounds["x"] <= 0 or bounds["y"] <= 0 or bounds["x"] + bounds["w"] >= profile["sourceW"] or bounds["y"] + bounds["h"] >= profile["sourceH"]))
        frames.append({"index": index, "label": frame.get("label", f"frame_{index}"), "anchor": {"x": round(anchor["x"], 2), "y": round(anchor["y"], 2)}, "alpha_bounds": bounds, "clipped": clipped})
    return {"version": 2, "id": spec["id"], "category": spec["category"], "bucket": spec["bucket"], "bucket_reason": spec.get("bucketReason"), "cell": {"w": profile["sourceW"], "h": profile["sourceH"]}, "frames": frames}


def blender_render_settings(spec: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    samples = int(os.environ.get("BLENDER_ASSET_SAMPLES", "16" if spec["category"] == "characters" else "12"))
    default_ortho = "1.70" if spec["category"] == "characters" else "1.42"
    sun_direction = {
        "x": float(os.environ.get("BLENDER_ASSET_SUN_X", "-0.41")),
        "y": float(os.environ.get("BLENDER_ASSET_SUN_Y", "0.59")),
        "z": float(os.environ.get("BLENDER_ASSET_SUN_Z", "1.10")),
    }
    return {"samples": samples, "sunDirection": sun_direction, "sunEnergy": 1.75 if spec["category"] == "characters" else 1.55, "sunAngle": float(os.environ.get("BLENDER_ASSET_SUN_ANGLE", "0.015")), "fillEnergy": 24.0 if spec["category"] == "characters" else 30.0, "shadowCatcher": True, "shadowCatcherSize": 4.0 if profile["bucket"] == "unit_144" else 8.0, "targetZ": 0.72 if profile["bucket"] == "unit_144" else 0.58, "orthoScaleFactor": float(os.environ.get("BLENDER_ASSET_ORTHO_FACTOR", default_ortho))}


def safe_frame_label(label: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in label.strip())
    return safe or "frame"


def run_blender(batch_path: Path) -> None:
    blender = os.environ.get("BLENDER") or shutil.which("blender")
    if not blender:
        raise SystemExit("error: Blender executable not found. Install it with: sudo xbps-install -S blender")
    script = TOOL_ROOT / "scripts" / "blender_asset_renderer.py"
    result = subprocess.run([blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script), "--", "--batch", str(batch_path)])
    if result.returncode != 0:
        raise SystemExit(result.returncode)


def cache_key(spec: dict[str, Any]) -> str:
    return f"{spec['category']}/{spec['id']}"


def stable_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def script_digest() -> dict[str, str]:
    return {
        "render_assets.py": file_sha256(TOOL_ROOT / "scripts" / "render_assets.py"),
        "blender_asset_renderer.py": file_sha256(TOOL_ROOT / "scripts" / "blender_asset_renderer.py"),
        "lib/png_rgba.py": file_sha256(TOOL_ROOT / "scripts" / "lib" / "png_rgba.py"),
    }


def load_cache() -> dict[str, Any]:
    if not RENDER_CACHE_PATH.exists():
        return {"version": CACHE_VERSION, "assets": {}}
    try:
        cache = json.loads(RENDER_CACHE_PATH.read_text())
    except Exception:
        return {"version": CACHE_VERSION, "assets": {}}
    if cache.get("version") != CACHE_VERSION or not isinstance(cache.get("assets"), dict):
        return {"version": CACHE_VERSION, "assets": {}}
    return cache


def save_cache(cache: dict[str, Any]) -> None:
    RENDER_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    RENDER_CACHE_PATH.write_text(json.dumps(cache, indent=2, sort_keys=True) + "\n")


def asset_fingerprint(spec: dict[str, Any], profile: dict[str, Any], render: dict[str, Any], script_hashes: dict[str, str]) -> str:
    payload = {
        "cache_version": CACHE_VERSION,
        "spec": spec,
        "profile": profile,
        "render": render,
        "palette": PALETTE,
        "scripts": script_hashes,
        "env": {key: os.environ.get(key) for key in TRACKED_ENV_KEYS},
    }
    return hashlib.sha256(stable_json(payload).encode("utf8")).hexdigest()


def generated_outputs_exist(out_path: Path, meta_path: Path) -> bool:
    if not out_path.exists() or not meta_path.exists():
        return False
    try:
        meta = json.loads(meta_path.read_text())
    except Exception:
        return False
    return meta.get("version") == 2


def frame_outputs_exist(frame_outputs: list[Path], profile: dict[str, Any]) -> bool:
    cell_w, cell_h = int(profile["sourceW"]), int(profile["sourceH"])
    for frame_path in frame_outputs:
        if not frame_path.exists():
            return False
        try:
            fw, fh, _pixels = read_png_rgba(frame_path)
        except Exception:
            return False
        if (fw, fh) != (cell_w, cell_h):
            return False
    return True


def write_asset_metadata(spec: dict[str, Any], profile: dict[str, Any], render: dict[str, Any], frame_outputs: list[Path], out_path: Path, meta_path: Path) -> None:
    width, height, pixels = compose_sheet(spec, frame_outputs, profile, render, out_path)
    meta_path.write_text(json.dumps(metadata_for(spec, profile, render, width, height, pixels), indent=2) + "\n")
    print(f"wrote {display_path(out_path)} {width}x{height} bucket={spec['bucket']}")
    print(f"wrote {display_path(meta_path)}")


def batch_spec_for(spec: dict[str, Any], profile: dict[str, Any], render: dict[str, Any], frame_outputs: list[Path]) -> dict[str, Any]:
    return {
        "id": spec["id"],
        "category": spec["category"],
        "palette": spec.get("palette", {}),
        "shadow": spec.get("shadow"),
        "profile": profile,
        "render": render,
        "frames": spec["frames"],
        "frameOutputs": [str(p) for p in frame_outputs],
    }


def rerender_single_asset(spec: dict[str, Any], profile: dict[str, Any], frame_outputs: list[Path]) -> None:
    batch_path = ASSET_BUILD_DIR / "batch.json"
    render = blender_render_settings(spec, profile)
    batch_path.write_text(json.dumps({"palette": PALETTE, "specs": [batch_spec_for(spec, profile, render, frame_outputs)]}, indent=2) + "\n")
    run_blender(batch_path)


def render_specs(specs: list[dict[str, Any]], scanned_categories: set[str], force: bool = False) -> None:
    ASSET_BUILD_DIR.mkdir(parents=True, exist_ok=True)
    clean_selected_outputs(specs, scanned_categories)
    cache = load_cache()
    cache_assets = cache.setdefault("assets", {})
    script_hashes = script_digest()
    batch_specs = []
    dirty_pending = []
    compose_pending = []
    cached_count = 0
    for spec in specs:
        profile = PROFILES[spec["bucket"]]
        category_dir = ASSET_OUTPUT_DIR / spec["category"] / "png"
        category_dir.mkdir(parents=True, exist_ok=True)
        frame_dir = ASSET_BUILD_DIR / spec["category"] / spec["id"]
        frame_dir.mkdir(parents=True, exist_ok=True)
        frame_outputs = [frame_dir / f"{i:03}_{safe_frame_label(frame.get('label', f'frame_{i}'))}.png" for i, frame in enumerate(spec["frames"])]
        out_path = category_dir / f"{spec['id']}.png"
        meta_path = category_dir / f"{spec['id']}.meta.json"
        render = blender_render_settings(spec, profile)
        key = cache_key(spec)
        fingerprint = asset_fingerprint(spec, profile, render, script_hashes)
        cached = cache_assets.get(key, {})
        has_fresh_cache = not force and cached.get("fingerprint") == fingerprint
        has_generated = generated_outputs_exist(out_path, meta_path)
        has_frames = frame_outputs_exist(frame_outputs, profile)
        if has_fresh_cache and has_generated:
            cached_count += 1
            continue
        if has_fresh_cache and has_frames:
            compose_pending.append((spec, profile, frame_outputs, out_path, meta_path, key, fingerprint))
            continue
        clean_spec_output(spec["category"], spec["id"])
        frame_dir.mkdir(parents=True, exist_ok=True)
        frame_outputs = [frame_dir / f"{i:03}_{safe_frame_label(frame.get('label', f'frame_{i}'))}.png" for i, frame in enumerate(spec["frames"])]
        batch_specs.append(batch_spec_for(spec, profile, render, frame_outputs))
        dirty_pending.append((spec, profile, frame_outputs, out_path, meta_path, key, fingerprint))
    batch_path = ASSET_BUILD_DIR / "batch.json"
    if batch_specs:
        batch_path.write_text(json.dumps({"palette": PALETTE, "specs": batch_specs}, indent=2) + "\n")
        run_blender(batch_path)
    for pending in compose_pending + dirty_pending:
        spec, profile, frame_outputs, out_path, meta_path, key, fingerprint = pending
        if pending in dirty_pending and not frame_outputs_exist(frame_outputs, profile):
            print(f"warning: missing rendered frames for {spec['category']}/{spec['id']}; retrying that asset", file=sys.stderr)
            rerender_single_asset(spec, profile, frame_outputs)
        render = blender_render_settings(spec, profile)
        write_asset_metadata(spec, profile, render, frame_outputs, out_path, meta_path)
        cache_assets[key] = {"fingerprint": fingerprint}
    live_keys = {cache_key(spec) for spec in specs}
    if scanned_categories:
        live_scanned_keys = {key for key in live_keys if key.split("/", 1)[0] in scanned_categories}
        for key in list(cache_assets.keys()):
            if key.split("/", 1)[0] in scanned_categories and key not in live_scanned_keys:
                del cache_assets[key]
    save_cache(cache)
    print(f"asset render cache: {cached_count} cached, {len(compose_pending)} recomposed, {len(dirty_pending)} rendered")
    if not dirty_pending:
        print("asset render cache: Blender skipped")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render generated assets through Blender")
    parser.add_argument("--group", choices=["all", "world", "characters"], default="all")
    parser.add_argument("--asset", action="append", metavar="CATEGORY/ID", help="render one asset spec; repeat for a batched exact render, e.g. --asset landmarks/house_2x2 --asset characters/lich")
    parser.add_argument("--force", action="store_true", help="ignore the render cache and rerender the selected assets")
    parser.add_argument(
        "--character",
        "--exact-character",
        dest="character",
        metavar="ID",
        help="render exactly one character spec id, e.g. lich; compatibility alias for --asset characters/ID",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    specs, scanned_categories = collect_specs(args.group, args.asset, args.character)
    render_specs(specs, scanned_categories, force=args.force)


if __name__ == "__main__":
    main()
