#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# ///
"""Build bucketed runtime atlases from generated Lich PNG sheets and metadata."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from lib.png_rgba import RgbaImage, load_rgba_png, write_rgba_png

ENSURE_RETRIES = 3
ENSURE_RETRY_SLEEP_SECONDS = 10


@dataclass(frozen=True)
class AtlasEntrySpec:
    kind: str
    path: str


@dataclass(frozen=True)
class BucketPageSpec:
    page_id: str
    bucket: str
    image: str
    width: int
    height: int
    cell_w: int
    cell_h: int
    padding: int = 1

    @property
    def stride_w(self) -> int:
        return self.cell_w + self.padding * 2

    @property
    def stride_h(self) -> int:
        return self.cell_h + self.padding * 2

    @property
    def columns(self) -> int:
        return self.width // self.stride_w

    @property
    def capacity(self) -> int:
        return self.columns * (self.height // self.stride_h)


HIGH_ISOMETRIC_SPECS: tuple[AtlasEntrySpec, ...] = (
    AtlasEntrySpec("TileMissing", "assets/tiles/png/missing.png"),
    AtlasEntrySpec("LandmarkMissing", "assets/landmarks/png/missing.png"),
    AtlasEntrySpec("SpikeTrap", "assets/tiles/png/spike_trap.png"),
    AtlasEntrySpec("StoneWall", "assets/tiles/png/stone_wall.png"),
    AtlasEntrySpec("Palisade", "assets/tiles/png/palisade.png"),
    AtlasEntrySpec("Fence", "assets/tiles/png/fence.png"),
    AtlasEntrySpec("StoneGateEw", "assets/tiles/png/stone_gate_ew.png"),
    AtlasEntrySpec("StoneGateNs", "assets/tiles/png/stone_gate_ns.png"),
    AtlasEntrySpec("StoneGateClosedEw", "assets/tiles/png/stone_gate_closed_ew.png"),
    AtlasEntrySpec("StoneGateClosedNs", "assets/tiles/png/stone_gate_closed_ns.png"),
    AtlasEntrySpec("House2x2", "assets/landmarks/png/house_2x2.png"),
    AtlasEntrySpec("MarketStallRed", "assets/landmarks/png/market_stall_red.png"),
    AtlasEntrySpec("MarketStallBlue", "assets/landmarks/png/market_stall_blue.png"),
    AtlasEntrySpec("Church", "assets/landmarks/png/church.png"),
    AtlasEntrySpec("Barracks", "assets/landmarks/png/barracks.png"),
    AtlasEntrySpec("ArcheryRange", "assets/landmarks/png/archery_range.png"),
    AtlasEntrySpec("HunterBlind", "assets/landmarks/png/hunter_blind.png"),
    AtlasEntrySpec("Watchtower", "assets/landmarks/png/watchtower.png"),
    AtlasEntrySpec("Gatehouse", "assets/landmarks/png/gatehouse.png"),
    AtlasEntrySpec("Bell", "assets/landmarks/png/bell.png"),
    AtlasEntrySpec("Inn", "assets/landmarks/png/inn.png"),
    AtlasEntrySpec("Smith", "assets/landmarks/png/smith.png"),
    AtlasEntrySpec("Stable", "assets/landmarks/png/stable.png"),
    AtlasEntrySpec("Mansion", "assets/landmarks/png/mansion.png"),
    AtlasEntrySpec("CastleKeep", "assets/landmarks/png/castle_keep.png"),
    AtlasEntrySpec("Orphanage", "assets/landmarks/png/orphanage.png"),
    AtlasEntrySpec("CityHall", "assets/landmarks/png/city_hall.png"),
    AtlasEntrySpec("Quarry", "assets/landmarks/png/quarry.png"),
    AtlasEntrySpec("Shrine", "assets/landmarks/png/shrine.png"),
    AtlasEntrySpec("Ruin", "assets/landmarks/png/ruin.png"),
    AtlasEntrySpec("Graveyard", "assets/landmarks/png/graveyard.png"),
    AtlasEntrySpec("GoblinWarren", "assets/landmarks/png/goblin_warren.png"),
    AtlasEntrySpec("WarDrum", "assets/landmarks/png/war_drum.png"),
    AtlasEntrySpec("CorpsePit", "assets/landmarks/png/corpse_pit.png"),
    AtlasEntrySpec("ScrapBarricade", "assets/landmarks/png/scrap_barricade.png"),
    AtlasEntrySpec("Roadblock", "assets/landmarks/png/roadblock.png"),
    AtlasEntrySpec("Mystery", "assets/landmarks/png/mystery.png"),
    AtlasEntrySpec("Well", "assets/landmarks/png/well.png"),
    AtlasEntrySpec("GrainClump", "assets/scenery/png/grain_clump.png"),
    AtlasEntrySpec("VegetableClump", "assets/scenery/png/vegetable_clump.png"),
    AtlasEntrySpec("Scarecrow", "assets/scenery/png/scarecrow.png"),
    AtlasEntrySpec("LampPost", "assets/scenery/png/lamp_post.png"),
    AtlasEntrySpec("Tree", "assets/scenery/png/tree.png"),
    AtlasEntrySpec("Boulder", "assets/landmarks/png/boulder.png"),
)

HIGH_CHARACTER_MASK_MIN_ALPHA = 56
HIGH_CHARACTER_SPLIT_PAGE_SUFFIXES = {
    "unit": "assets/atlases/high_units_144_unit_0.png",
    "shadow": "assets/atlases/high_units_144_shadow_0.png",
    "mask": "assets/atlases/high_units_144_mask_0.png",
}
HIGH_CHARACTER_SPECS: tuple[AtlasEntrySpec, ...] = (
    AtlasEntrySpec("FallbackOrange", "assets/characters/png/fallback_orange.png"),
    AtlasEntrySpec("FallbackOrangeDead", "assets/characters/png/fallback_orange_dead.png"),
    AtlasEntrySpec("Skeleton", "assets/characters/png/skeleton.png"),
    AtlasEntrySpec("SkeletonDead", "assets/characters/png/skeleton_dead.png"),
    AtlasEntrySpec("Civilian", "assets/characters/png/civilian.png"),
    AtlasEntrySpec("CivilianDead", "assets/characters/png/civilian_dead.png"),
    AtlasEntrySpec("BoneCart", "assets/characters/png/bone_cart.png"),
    AtlasEntrySpec("Lich", "assets/characters/png/lich.png"),
    AtlasEntrySpec("Soldier", "assets/characters/png/soldier.png"),
    AtlasEntrySpec("SoldierDead", "assets/characters/png/soldier_dead.png"),
    AtlasEntrySpec("Archer", "assets/characters/png/archer.png"),
    AtlasEntrySpec("ArcherDead", "assets/characters/png/archer_dead.png"),
    AtlasEntrySpec("GoblinCutter", "assets/characters/png/goblin_cutter.png"),
    AtlasEntrySpec("GoblinCutterDead", "assets/characters/png/goblin_cutter_dead.png"),
    AtlasEntrySpec("GoblinSlinger", "assets/characters/png/goblin_slinger.png"),
    AtlasEntrySpec("GoblinSlingerDead", "assets/characters/png/goblin_slinger_dead.png"),
    AtlasEntrySpec("HobgoblinBrute", "assets/characters/png/hobgoblin_brute.png"),
    AtlasEntrySpec("HobgoblinBruteDead", "assets/characters/png/hobgoblin_brute_dead.png"),
    AtlasEntrySpec("Priest", "assets/characters/png/priest.png"),
    AtlasEntrySpec("King", "assets/characters/png/king.png"),
    AtlasEntrySpec("KingDead", "assets/characters/png/king_dead.png"),
)

PAGE_SPECS: dict[str, BucketPageSpec] = {
    "unit_144": BucketPageSpec("Unit144_0", "unit_144", "assets/atlases/high_units_144_unit_0.png", 4096, 2048, 144, 144),
    "iso_256": BucketPageSpec("Iso256_0", "iso_256", "assets/atlases/high_iso_256_color_0.png", 4096, 4096, 256, 256),
    "iso_large_640": BucketPageSpec("IsoLarge640_0", "iso_large_640", "assets/atlases/high_iso_large_640_color_0.png", 4096, 4096, 640, 640),
}

DAYTIME_SHADOW_RGB = (34, 33, 38)
DAYTIME_SHADOW_ALPHA_CAP = 156


@dataclass(frozen=True)
class FrameSource:
    spec: AtlasEntrySpec
    image: RgbaImage
    meta: dict
    frame: dict


@dataclass
class PackedFrame:
    source: FrameSource
    index: int
    crop_x: int
    crop_y: int
    crop_w: int
    crop_h: int
    atlas_x: int = 0
    atlas_y: int = 0
    anchor_x: float = 0.0
    anchor_y: float = 0.0

    @property
    def pack_w(self) -> int:
        page = PAGE_SPECS[self.source.meta["bucket"]]
        return self.crop_w + page.padding * 2

    @property
    def pack_h(self) -> int:
        page = PAGE_SPECS[self.source.meta["bucket"]]
        return self.crop_h + page.padding * 2


def blit_crop_with_edge_padding(atlas: RgbaImage, dst_x: int, dst_y: int, src: RgbaImage, src_x: int, src_y: int, crop_w: int, crop_h: int, padding: int) -> None:
    outer_x = dst_x - padding
    outer_y = dst_y - padding
    for out_y in range(crop_h + padding * 2):
        sy = src_y + min(max(out_y - padding, 0), crop_h - 1)
        ay = outer_y + out_y
        for out_x in range(crop_w + padding * 2):
            sx = src_x + min(max(out_x - padding, 0), crop_w - 1)
            ax = outer_x + out_x
            src_i = (sy * src.width + sx) * 4
            dst_i = (ay * atlas.width + ax) * 4
            atlas.pixels[dst_i:dst_i + 4] = src.pixels[src_i:src_i + 4]


def blit_character_split_with_edge_padding(
    unit_atlas: RgbaImage,
    shadow_atlas: RgbaImage,
    mask_atlas: RgbaImage,
    packed: PackedFrame,
    selected: list[bool],
) -> None:
    page = PAGE_SPECS[packed.source.meta["bucket"]]
    cell_w = int(packed.source.meta["cell"]["w"])
    src_cell_x = int(packed.source.frame["index"]) * cell_w
    outer_x = packed.atlas_x - page.padding
    outer_y = packed.atlas_y - page.padding
    for out_y in range(packed.crop_h + page.padding * 2):
        cell_y = packed.crop_y + min(max(out_y - page.padding, 0), packed.crop_h - 1)
        ay = outer_y + out_y
        for out_x in range(packed.crop_w + page.padding * 2):
            cell_x = packed.crop_x + min(max(out_x - page.padding, 0), packed.crop_w - 1)
            ax = outer_x + out_x
            mask_i = cell_y * cell_w + cell_x
            src_i = (cell_y * packed.source.image.width + src_cell_x + cell_x) * 4
            dst_i = (ay * unit_atlas.width + ax) * 4
            pixel = packed.source.image.pixels[src_i:src_i + 4]
            if pixel[3] == 0:
                continue
            if selected[mask_i] or not is_daytime_shadow_pixel(pixel):
                unit_atlas.pixels[dst_i:dst_i + 4] = pixel
                mask_atlas.pixels[dst_i:dst_i + 4] = b"\xff\xff\xff\xff"
            else:
                shadow_atlas.pixels[dst_i:dst_i + 4] = pixel


def is_daytime_shadow_pixel(pixel: bytes | bytearray) -> bool:
    return 0 < pixel[3] <= DAYTIME_SHADOW_ALPHA_CAP and tuple(pixel[:3]) == DAYTIME_SHADOW_RGB


def split_color_shadow_page(source: RgbaImage) -> tuple[RgbaImage, RgbaImage]:
    color = RgbaImage(source.width, source.height, bytearray(source.width * source.height * 4))
    shadow = RgbaImage(source.width, source.height, bytearray(source.width * source.height * 4))
    for i in range(0, len(source.pixels), 4):
        pixel = source.pixels[i:i + 4]
        if pixel[3] == 0:
            continue
        if is_daytime_shadow_pixel(pixel):
            shadow.pixels[i:i + 4] = pixel
        else:
            color.pixels[i:i + 4] = pixel
    return color, shadow


def asset_id_for_source(spec: AtlasEntrySpec) -> str:
    parts = Path(spec.path).parts
    if len(parts) != 4 or parts[0] != "assets" or parts[2] != "png":
        raise ValueError(f"cannot infer source asset id from atlas path {spec.path!r}")
    return f"{parts[1]}/{Path(parts[3]).stem}"


def run_render_assets(render_assets: Path, repo_root: Path, args: list[str], label: str) -> None:
    command = [str(render_assets), *args]
    env = os.environ.copy()
    env.setdefault("TILEGEN_PROJECT_ROOT", str(repo_root))
    result = subprocess.run(command, cwd=repo_root, env=env)
    if result.returncode != 0:
        raise RuntimeError(f"source render failed for {label} with exit code {result.returncode}")


def ensure_generated_sources(render_assets: Path, repo_root: Path, specs: tuple[AtlasEntrySpec, ...], force: bool = False) -> None:
    asset_ids = list(dict.fromkeys(asset_id_for_source(spec) for spec in specs))
    args = [arg for asset_id in asset_ids for arg in ("--asset", asset_id)]
    if force:
        args.append("--force")
    run_render_assets(render_assets, repo_root, args, f"{len(asset_ids)} atlas sources")


def load_one_source(generated_root: Path, spec: AtlasEntrySpec) -> list[FrameSource]:
    src_path = generated_root / spec.path
    meta_path = src_path.with_suffix(".meta.json")
    image = load_rgba_png(src_path)
    meta: dict[str, Any] = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("version") != 2:
        raise ValueError(f"{meta_path} unsupported metadata version {meta.get('version')}; rerun scripts/render_assets.py")
    bucket = meta.get("bucket")
    if bucket not in PAGE_SPECS:
        raise ValueError(f"{meta_path} unknown bucket {bucket!r}")
    page = PAGE_SPECS[bucket]
    cell = meta.get("cell") or {}
    if cell.get("w") != page.cell_w or cell.get("h") != page.cell_h:
        raise ValueError(f"{meta_path} cell {cell} does not match bucket {bucket}")
    meta_frames = meta.get("frames")
    if not isinstance(meta_frames, list) or not meta_frames:
        raise ValueError(f"{meta_path} has no frames")
    frame_count = len(meta_frames)
    expected_w = page.cell_w * frame_count
    if image.width != expected_w or image.height != page.cell_h:
        raise ValueError(f"{src_path} is {image.width}x{image.height}, expected {expected_w}x{page.cell_h}")
    frames = []
    for frame_index, raw_frame in enumerate(meta_frames):
        if not isinstance(raw_frame, dict):
            raise ValueError(f"{meta_path} frame {frame_index} is not an object")
        frame = cast(dict[str, Any], raw_frame)
        if frame.get("index") != frame_index:
            raise ValueError(f"{meta_path} frame index mismatch at {frame_index}")
        frames.append(FrameSource(spec, image, meta, frame))
    return frames


def load_frame_sources(generated_root: Path, specs: tuple[AtlasEntrySpec, ...]) -> list[FrameSource]:
    frames: list[FrameSource] = []
    for spec in specs:
        frames.extend(load_one_source(generated_root, spec))
    return frames


def ensure_atlas_sources(render_assets: Path, repo_root: Path, generated_root: Path, specs: tuple[AtlasEntrySpec, ...]) -> None:
    last_error: Exception | None = None
    for attempt in range(1, ENSURE_RETRIES + 1):
        ensure_generated_sources(render_assets, repo_root, specs, force=attempt == ENSURE_RETRIES and last_error is not None)
        try:
            load_frame_sources(generated_root, specs)
            return
        except Exception as exc:
            last_error = exc
            if attempt == ENSURE_RETRIES:
                raise
            print(
                f"warning: atlas sources not ready ({exc}); retrying selected sources "
                f"in {ENSURE_RETRY_SLEEP_SECONDS}s ({attempt}/{ENSURE_RETRIES})",
                file=sys.stderr,
            )
            time.sleep(ENSURE_RETRY_SLEEP_SECONDS)
    assert last_error is not None
    raise last_error


def source_alpha_bounds(source: FrameSource) -> tuple[int, int, int, int] | None:
    bounds = source.frame.get("alpha_bounds")
    if bounds:
        return (int(bounds["x"]), int(bounds["y"]), int(bounds["w"]), int(bounds["h"]))
    cell = source.meta["cell"]
    cell_w = int(cell["w"])
    cell_h = int(cell["h"])
    src_x = int(source.frame["index"]) * cell_w
    min_x, min_y, max_x, max_y = cell_w, cell_h, -1, -1
    for y in range(cell_h):
        for x in range(cell_w):
            if source.image.pixels[(y * source.image.width + src_x + x) * 4 + 3]:
                min_x = min(min_x, x)
                min_y = min(min_y, y)
                max_x = max(max_x, x)
                max_y = max(max_y, y)
    if max_x < 0:
        return None
    return (min_x, min_y, max_x - min_x + 1, max_y - min_y + 1)


def character_unit_mask(source: FrameSource, min_alpha: int = HIGH_CHARACTER_MASK_MIN_ALPHA) -> list[bool]:
    cell_w = int(source.meta["cell"]["w"])
    cell_h = int(source.meta["cell"]["h"])
    src_x = int(source.frame["index"]) * cell_w
    candidate = [False] * (cell_w * cell_h)
    seed = [False] * (cell_w * cell_h)
    for y in range(cell_h):
        for x in range(cell_w):
            src_i = (y * source.image.width + src_x + x) * 4
            r, g, b, a = source.image.pixels[src_i:src_i + 4]
            if a == 0:
                continue
            mx = max(r, g, b)
            mn = min(r, g, b)
            saturation = 0.0 if mx <= 0 else (mx - mn) / mx
            shadow_like = mx < 105 and saturation < 0.38 and a < 230
            index = y * cell_w + x
            candidate[index] = a >= min_alpha and not shadow_like
            seed[index] = (a >= 245) or (a >= 210 and (mx >= 96 or saturation >= 0.30)) or (a >= 55 and mx >= 120 and saturation >= 0.35)

    selected = [False] * (cell_w * cell_h)
    queue: list[int] = []
    for index, is_candidate in enumerate(candidate):
        if is_candidate and seed[index]:
            selected[index] = True
            queue.append(index)
    head = 0
    while head < len(queue):
        index = queue[head]
        head += 1
        x = index % cell_w
        y = index // cell_w
        for ny in range(max(0, y - 1), min(cell_h - 1, y + 1) + 1):
            for nx in range(max(0, x - 1), min(cell_w - 1, x + 1) + 1):
                next_i = ny * cell_w + nx
                if candidate[next_i] and not selected[next_i]:
                    selected[next_i] = True
                    queue.append(next_i)
    return selected




def packed_frame_for_source(source: FrameSource, index: int) -> PackedFrame:
    cell = source.meta["cell"]
    cell_w = int(cell["w"])
    cell_h = int(cell["h"])
    crop_padding = 1
    bounds = source_alpha_bounds(source)
    if bounds is None:
        crop_x, crop_y, crop_w, crop_h = 0, 0, 1, 1
    else:
        x, y, w, h = bounds
        crop_x = max(0, x - crop_padding)
        crop_y = max(0, y - crop_padding)
        right = min(cell_w, x + w + crop_padding)
        bottom = min(cell_h, y + h + crop_padding)
        crop_w = max(1, right - crop_x)
        crop_h = max(1, bottom - crop_y)
    anchor = source.frame["anchor"]
    return PackedFrame(
        source=source,
        index=index,
        crop_x=crop_x,
        crop_y=crop_y,
        crop_w=crop_w,
        crop_h=crop_h,
        anchor_x=float(anchor["x"]) - crop_x,
        anchor_y=float(anchor["y"]) - crop_y,
    )


def pack_bucket_frames(bucket: str, sources: list[FrameSource]) -> tuple[RgbaImage, list[PackedFrame]]:
    page = PAGE_SPECS[bucket]
    frames = [packed_frame_for_source(source, index) for index, source in enumerate(sources)]
    if not frames:
        return RgbaImage(1, 1, bytearray(4)), []

    max_frame_w = max(frame.pack_w for frame in frames)
    candidates = [512, 768, 1024, 1536, 2048, 3072, 4096]
    candidates = [width for width in candidates if width >= max_frame_w and width <= page.width]
    if page.width not in candidates and page.width >= max_frame_w:
        candidates.append(page.width)
    if not candidates:
        raise ValueError(f"{page.page_id} cannot fit widest cropped frame {max_frame_w}px")

    order = sorted(range(len(frames)), key=lambda i: (-frames[i].pack_h, -frames[i].pack_w, frames[i].source.spec.kind, int(frames[i].source.frame["index"])))
    best: tuple[int, int, dict[int, tuple[int, int]]] | None = None
    for candidate_width in sorted(set(candidates)):
        x = y = row_h = 0
        placements: dict[int, tuple[int, int]] = {}
        max_right = 0
        for i in order:
            frame = frames[i]
            if x > 0 and x + frame.pack_w > candidate_width:
                y += row_h
                x = 0
                row_h = 0
            placements[i] = (x, y)
            max_right = max(max_right, x + frame.pack_w)
            x += frame.pack_w
            row_h = max(row_h, frame.pack_h)
        height = y + row_h
        if height > page.height:
            continue
        area = max_right * height
        if best is None or (area, max_right, height) < (best[0] * best[1], best[0], best[1]):
            best = (max_right, height, placements)
    if best is None:
        raise ValueError(f"{page.page_id} cannot fit {len(frames)} cropped frames within {page.width}x{page.height}")

    width, height, placements = best
    atlas = RgbaImage(max(1, width), max(1, height), bytearray(max(1, width) * max(1, height) * 4))
    for i, frame in enumerate(frames):
        outer_x, outer_y = placements[i]
        frame.atlas_x = outer_x + page.padding
        frame.atlas_y = outer_y + page.padding
        cell_w = int(frame.source.meta["cell"]["w"])
        src_x = int(frame.source.frame["index"]) * cell_w + frame.crop_x
        src_y = frame.crop_y
        blit_crop_with_edge_padding(atlas, frame.atlas_x, frame.atlas_y, frame.source.image, src_x, src_y, frame.crop_w, frame.crop_h, page.padding)
    return atlas, frames


def build_character_split_pages(repo_root: Path, page_images: dict[str, RgbaImage], packed_frames: list[PackedFrame]) -> None:
    page = PAGE_SPECS["unit_144"]
    base_image = page_images.get("unit_144")
    if base_image is None:
        raise ValueError("high character split pages require unit_144 base atlas")
    unit_atlas = RgbaImage(base_image.width, base_image.height, bytearray(base_image.width * base_image.height * 4))
    shadow_atlas = RgbaImage(base_image.width, base_image.height, bytearray(base_image.width * base_image.height * 4))
    mask_atlas = RgbaImage(base_image.width, base_image.height, bytearray(base_image.width * base_image.height * 4))
    for packed in packed_frames:
        if packed.source.meta["bucket"] != "unit_144":
            continue
        selected = character_unit_mask(packed.source)
        blit_character_split_with_edge_padding(unit_atlas, shadow_atlas, mask_atlas, packed, selected)
    for key, image in [("unit", unit_atlas), ("shadow", shadow_atlas), ("mask", mask_atlas)]:
        out_path = repo_root / "resources" / HIGH_CHARACTER_SPLIT_PAGE_SUFFIXES[key]
        write_rgba_png(out_path, image)
        print(f"wrote {out_path} {image.width}x{image.height} split={key}")


def build_high_isometric_split_pages(repo_root: Path, page_images: dict[str, RgbaImage]) -> None:
    for bucket, source in page_images.items():
        if bucket not in ("iso_256", "iso_large_640"):
            continue
        page = PAGE_SPECS[bucket]
        color, shadow = split_color_shadow_page(source)
        color_path = repo_root / "resources" / page.image
        shadow_path = color_path.with_name(color_path.name.replace("_color_", "_shadow_"))
        write_rgba_png(color_path, color)
        write_rgba_png(shadow_path, shadow)
        print(f"wrote {color_path} {color.width}x{color.height} split=color")
        print(f"wrote {shadow_path} {shadow.width}x{shadow.height} split=shadow")


def build_manifest(repo_root: Path, generated_root: Path, group_name: str, specs: tuple[AtlasEntrySpec, ...], allowed_buckets: tuple[str, ...]) -> None:
    sources = load_frame_sources(generated_root, specs)
    per_bucket: dict[str, list[FrameSource]] = {bucket: [] for bucket in allowed_buckets}
    for source in sources:
        bucket = source.meta["bucket"]
        if bucket not in per_bucket:
            raise ValueError(f"{source.spec.path} used bucket {bucket}, not allowed for {group_name}")
        per_bucket[bucket].append(source)

    manifest_dir = repo_root / "resources/assets/atlases"
    manifest_lines = ["version 4"]
    packed_by_key: dict[tuple[str, int], PackedFrame] = {}
    page_images: dict[str, RgbaImage] = {}
    for bucket in allowed_buckets:
        page = PAGE_SPECS[bucket]
        image, packed_frames = pack_bucket_frames(bucket, per_bucket[bucket])
        page_images[bucket] = image
        manifest_lines.append(f"page {page.page_id} bucket {page.bucket} image {page.image} size {image.width} {image.height}")
        for packed in packed_frames:
            packed_by_key[(packed.source.spec.kind, int(packed.source.frame["index"]))] = packed

    for source in sources:
        bucket = source.meta["bucket"]
        page = PAGE_SPECS[bucket]
        src_frame = int(source.frame["index"])
        packed = packed_by_key[(source.spec.kind, src_frame)]
        manifest_lines.append(
            f"entry {source.spec.kind} page {page.page_id} frame {src_frame} index {packed.index} "
            f"x {packed.atlas_x} y {packed.atlas_y} source_w {packed.crop_w} source_h {packed.crop_h} "
            f"anchor_x {packed.anchor_x:.3f} anchor_y {packed.anchor_y:.3f}"
        )

    if group_name == "high_characters":
        build_character_split_pages(repo_root, page_images, list(packed_by_key.values()))
    elif group_name == "high_isometric":
        build_high_isometric_split_pages(repo_root, page_images)
    else:
        for bucket, image in page_images.items():
            page = PAGE_SPECS[bucket]
            write_rgba_png(repo_root / "resources" / page.image, image)
            print(f"wrote {repo_root / 'resources' / page.image} {image.width}x{image.height} frames={len(per_bucket[bucket])}")
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / f"{group_name}.atlas.txt"
    manifest_path.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    print(f"wrote {manifest_path}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Build bucketed runtime atlas PNGs and manifests")
    parser.add_argument("--repo-root", default=Path.cwd(), type=Path)
    parser.add_argument("--generated-root", default=Path("asset_sources/build/generated"), type=Path, help="root containing generated assets/ intermediates")
    parser.add_argument("--render-assets", default=Path(__file__).with_name("render_assets.py"), type=Path, help="render_assets.py command used by --ensure-sources")
    parser.add_argument("--group", choices=("all", "high_isometric", "high_characters"), default="all")
    parser.add_argument("--ensure-sources", dest="ensure_sources", action="store_true", default=False, help="render missing or stale generated source PNGs in one exact batch before atlas packing")
    parser.add_argument("--no-ensure-sources", dest="ensure_sources", action="store_false", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    repo_root = args.repo_root.resolve()
    render_assets = args.render_assets.resolve()
    generated_root = args.generated_root if args.generated_root.is_absolute() else repo_root / args.generated_root
    generated_root = generated_root.resolve()
    os.chdir(repo_root)
    if args.group == "all":
        selected_specs = (*HIGH_ISOMETRIC_SPECS, *HIGH_CHARACTER_SPECS)
    elif args.group == "high_isometric":
        selected_specs = HIGH_ISOMETRIC_SPECS
    else:
        selected_specs = HIGH_CHARACTER_SPECS
    if args.ensure_sources:
        ensure_atlas_sources(render_assets, repo_root, generated_root, selected_specs)
    if args.group in ("all", "high_isometric"):
        build_manifest(repo_root, generated_root, "high_isometric", HIGH_ISOMETRIC_SPECS, ("iso_256", "iso_large_640"))
    if args.group in ("all", "high_characters"):
        build_manifest(repo_root, generated_root, "high_characters", HIGH_CHARACTER_SPECS, ("unit_144",))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
