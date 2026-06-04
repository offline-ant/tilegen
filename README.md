# tilegen

`tilegen` contains the generator tooling for high-angle isometric prototype art:
Blender-rendered world objects, landmarks, scenery, characters, contact sheets,
character bounds validation, and runtime atlas packing.

It is intentionally designed for project-owned definitions. A game repository
keeps its JSON specs, generated intermediates, and shipped runtime resources; the
adjacent `tilegen` repository provides only the reusable generator scripts.

The current pipeline is Lich-oriented and preserves the Lich high-isometric
projection contract, atlas buckets, and frame conventions. Keep those contracts in
sync with the consuming game runtime before changing projection, anchors, bucket
sizes, or frame order.

## Project layout expected by default

When run from a game/project repository, paths default to:

```text
asset_sources/tiles/specs/*.json
asset_sources/landmarks/specs/*.json
asset_sources/scenery/specs/*.json
asset_sources/characters/specs/*.json
asset_sources/build/                         # ignored generated intermediates
asset_sources/build/generated/assets/...     # generated spritesheets + metadata
resources/assets/atlases/...                 # shipped atlas PNGs + manifests
scratch/asset-review/...                     # generated contact sheets
```

Relative paths are resolved against the current working directory. To run from
elsewhere, set `TILEGEN_PROJECT_ROOT=/path/to/project` or use script-specific
options such as `build_runtime_atlases.py --repo-root /path/to/project`.

## Common usage from a project repo

```bash
../tilegen/scripts/render_assets.py --group world
../tilegen/scripts/render_assets.py --group characters
../tilegen/scripts/render_assets.py --asset landmarks/house_2x2 --force

../tilegen/scripts/build_runtime_atlases.py --group high_isometric
../tilegen/scripts/build_runtime_atlases.py --group high_characters
../tilegen/scripts/build_runtime_atlases.py --ensure-sources

../tilegen/scripts/validate_character_bounds.py --include-dead \
  asset_sources/build/generated/assets/characters/png

../tilegen/scripts/write_tile_contact_sheet.py \
  asset_sources/build/generated/assets/landmarks/png \
  scratch/asset-review/landmarks/contact-sheet.html
```

The Lich Makefile wraps these commands as `make generated-art`, `make world-art`,
`make character-art`, and `make atlases`.

## Environment variables

`render_assets.py` accepts these path overrides:

- `TILEGEN_PROJECT_ROOT` or `PROJECT_ROOT` - project root for default paths.
- `ASSET_SOURCE_DIR` - root containing `tiles/specs`, `landmarks/specs`,
  `scenery/specs`, and `characters/specs`.
- `ASSET_BUILD_DIR` - generated frame/cache directory.
- `ASSET_OUTPUT_DIR` - generated spritesheet/metadata output root.

Blender/render tuning variables:

- `BLENDER` - Blender executable path.
- `BLENDER_ASSET_SAMPLES`.
- `BLENDER_ASSET_SUN_X`, `BLENDER_ASSET_SUN_Y`, `BLENDER_ASSET_SUN_Z`.
- `BLENDER_ASSET_SUN_ANGLE`.
- `BLENDER_ASSET_ORTHO_FACTOR`.

## Specs

Project specs are JSON files under category-specific `specs/` directories. Most
specs contain an `id`, optional local `palette`, and `parts` made of simple model
primitives such as cuboids, polygons, gables, cylinders, or rocks. Some specs use
generator features such as Wang connectors or built-in tree variants.

See `examples/landmark_marker.json` for a tiny landmark-style spec. In a project,
copy it to `asset_sources/landmarks/specs/landmark_marker.json` and render with:

```bash
../tilegen/scripts/render_assets.py --asset landmarks/landmark_marker
```

## Runtime atlases

`build_runtime_atlases.py` packs generated spritesheets and `.meta.json` sidecars
into deterministic atlas pages. It writes version-4 atlas manifests consumed by
the runtime build script. The atlas entry lists and page specs currently live in
the atlas builder; if a project needs different sprite ids or bucket pages, move
that policy into project-owned config before treating `tilegen` as fully generic.

## Requirements

- Python 3.10+ through `uv` inline script execution.
- Blender for `render_assets.py`.
- Chromium or another headless browser only if a project Makefile screenshots the
  generated contact-sheet HTML.
