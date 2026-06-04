#!/usr/bin/env python3
"""Blender backend for generated runtime asset sheets.

This script is intentionally executed by Blender's bundled Python:

    blender --background --factory-startup --python scripts/blender_asset_renderer.py -- --batch batch.json

Normal repository Python/uv wrappers should not import bpy directly.
"""

from __future__ import annotations

import argparse
import importlib
import json
import math
import sys
from pathlib import Path
from typing import Any

bpy = importlib.import_module("bpy")
Vector = importlib.import_module("mathutils").Vector

VIEW_TRANSFORM = "Standard"
LOOK = "Medium High Contrast"
CYCLES_GPU_BACKEND = "HIP"
CONFIGURED_CYCLES_GPU = False


def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(prog="blender_asset_renderer.py")
    parser.add_argument("--batch", type=Path, required=True)
    return parser.parse_args(argv)


def hex_to_rgba(value: str) -> tuple[float, float, float, float]:
    value = value.strip()
    if value.startswith("#"):
        value = value[1:]
    if len(value) != 6:
        raise ValueError(f"expected #rrggbb color, got {value!r}")
    return (
        int(value[0:2], 16) / 255.0,
        int(value[2:4], 16) / 255.0,
        int(value[4:6], 16) / 255.0,
        1.0,
    )


def shade_rgba(color: tuple[float, float, float, float], amount: float) -> tuple[float, float, float, float]:
    return (
        max(0.0, min(1.0, color[0] * amount)),
        max(0.0, min(1.0, color[1] * amount)),
        max(0.0, min(1.0, color[2] * amount)),
        color[3],
    )


def look_at(obj: Any, target: Any) -> None:
    direction = target - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def clear_scene() -> None:
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    for block in (bpy.data.meshes, bpy.data.materials, bpy.data.lights, bpy.data.cameras):
        for item in list(block):
            block.remove(item)


def configure_cycles_gpu() -> None:
    global CONFIGURED_CYCLES_GPU
    scene = bpy.context.scene
    scene.cycles.device = "GPU"
    if CONFIGURED_CYCLES_GPU:
        return

    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = CYCLES_GPU_BACKEND
    prefs.refresh_devices()
    devices = list(getattr(prefs, "devices", []))
    gpu_devices = [device for device in devices if getattr(device, "type", "CPU") != "CPU"]
    if not gpu_devices:
        raise RuntimeError(f"no Blender Cycles {CYCLES_GPU_BACKEND} GPU device found")
    for device in devices:
        device.use = device in gpu_devices
    names = ", ".join(getattr(device, "name", "unnamed") for device in gpu_devices)
    print(f"blender asset render device: GPU {CYCLES_GPU_BACKEND} ({names})")
    CONFIGURED_CYCLES_GPU = True


def configure_render(width: int, height: int, samples: int) -> None:
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    configure_cycles_gpu()
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = VIEW_TRANSFORM
    scene.view_settings.look = LOOK
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0
    scene.render.use_freestyle = False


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


def create_camera(render: dict[str, Any], profile: dict[str, Any]) -> None:
    project_scale = float(profile["projectScale"])
    source_h = float(profile["sourceH"])
    # Projection profiles are chosen to satisfy the physical yaw-45
    # orthographic-camera constraint. The camera elevation follows from the
    # ground-vs-height coefficients, and projectX is validated as the horizontal
    # coefficient implied by that real camera.
    elevation = camera_elevation_for_profile(profile)
    distance = 10.0
    horizontal = math.cos(elevation) * distance
    height = math.sin(elevation) * distance
    target_z = float(render.get("targetZ", 0.72 if profile["bucket"] == "unit_144" else 0.55))

    cam_data = bpy.data.cameras.new("Camera")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = source_h / project_scale * float(render.get("orthoScaleFactor", 1.42))
    cam_data.clip_end = 1000.0
    cam_data.shift_y = float(render.get("cameraShiftY", 0.0))
    cam = bpy.data.objects.new("Camera", cam_data)
    bpy.context.collection.objects.link(cam)
    cam.location = Vector((-horizontal / math.sqrt(2.0), -horizontal / math.sqrt(2.0), height + target_z))
    look_at(cam, Vector((0.0, 0.0, target_z)))
    bpy.context.scene.camera = cam


def create_lights(render: dict[str, Any]) -> None:
    daylight = render.get("sunDirection", {"x": -0.41, "y": 0.59, "z": 1.10})
    sun_dir = Vector((float(daylight["x"]), float(daylight["y"]), float(daylight["z"]))).normalized()
    sun_data = bpy.data.lights.new("Key_Distant_Sun", "SUN")
    sun_data.energy = float(render.get("sunEnergy", 3.0))
    sun_data.angle = float(render.get("sunAngle", 0.035))
    sun = bpy.data.objects.new("Key_Distant_Sun", sun_data)
    bpy.context.collection.objects.link(sun)
    sun.location = sun_dir * 10.0
    look_at(sun, Vector((0.0, 0.0, 0.4)))

    fill_data = bpy.data.lights.new("Soft_Fill", "POINT")
    fill_data.energy = float(render.get("fillEnergy", 35.0))
    fill = bpy.data.objects.new("Soft_Fill", fill_data)
    bpy.context.collection.objects.link(fill)
    fill.location = Vector((2.0, 3.0, 4.0))


def create_shadow_catcher(enabled: bool, size: float) -> None:
    if not enabled:
        return
    bpy.ops.mesh.primitive_plane_add(size=size, location=(0.0, 0.0, 0.0))
    plane = bpy.context.object
    plane.name = "transparent_shadow_catcher"
    try:
        plane.is_shadow_catcher = True
    except Exception:
        pass


def clamp_channel(value: float) -> float:
    return max(0.0, min(1.0, value))


def tint_rgba(color: tuple[float, float, float, float], amount: float, opacity: float) -> tuple[float, float, float, float]:
    return (
        clamp_channel(color[0] * amount),
        clamp_channel(color[1] * amount),
        clamp_channel(color[2] * amount),
        opacity,
    )


def set_node_input(node: Any, name: str, value: Any) -> None:
    if name in node.inputs:
        node.inputs[name].default_value = value


def make_color_ramp(nodes: Any, colors: list[tuple[float, tuple[float, float, float, float]]]) -> Any:
    ramp = nodes.new(type="ShaderNodeValToRGB")
    while len(ramp.color_ramp.elements) < len(colors):
        ramp.color_ramp.elements.new(0.5)
    for element, (position, color) in zip(ramp.color_ramp.elements, colors):
        element.position = position
        element.color = color
    return ramp


def apply_wood_nodes(mat: Any, bsdf: Any, rgba: tuple[float, float, float, float], role: str, opacity: float) -> None:
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    tex_coord = nodes.new(type="ShaderNodeTexCoord")
    mapping = nodes.new(type="ShaderNodeMapping")
    wave = nodes.new(type="ShaderNodeTexWave")
    ramp = make_color_ramp(nodes, [
        (0.18, tint_rgba(rgba, 0.66, opacity)),
        (0.52, tint_rgba(rgba, 0.95, opacity)),
        (1.00, tint_rgba(rgba, 1.28 if role == "storybook_wood_painted" else 1.18, opacity)),
    ])
    noise = nodes.new(type="ShaderNodeTexNoise")
    bump = nodes.new(type="ShaderNodeBump")

    if hasattr(wave, "wave_type"):
        wave.wave_type = "RINGS" if role == "storybook_wood_natural" else "BANDS"
    if hasattr(wave, "bands_direction"):
        wave.bands_direction = "Z"
    set_node_input(wave, "Scale", 18.0 if role == "storybook_wood_painted" else 13.0)
    set_node_input(wave, "Distortion", 8.0 if role == "storybook_wood_painted" else 14.0)
    set_node_input(noise, "Scale", 46.0)
    set_node_input(noise, "Detail", 8.0)
    set_node_input(noise, "Roughness", 0.58)
    set_node_input(bump, "Strength", 0.035 if role == "storybook_wood_painted" else 0.055)
    set_node_input(bump, "Distance", 0.10)

    links.new(tex_coord.outputs["Generated" if "Generated" in tex_coord.outputs else "Object"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], wave.inputs["Vector"])
    links.new(wave.outputs["Color" if "Color" in wave.outputs else "Fac"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    if "Normal" in bsdf.inputs:
        links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])


def apply_stone_nodes(mat: Any, bsdf: Any, rgba: tuple[float, float, float, float], opacity: float) -> None:
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    tex_coord = nodes.new(type="ShaderNodeTexCoord")
    mapping = nodes.new(type="ShaderNodeMapping")
    brick = nodes.new(type="ShaderNodeTexBrick")
    bump = nodes.new(type="ShaderNodeBump")

    # Stone uses generated per-cuboid UVs, not object/generated coordinates. That
    # keeps block size stable on tall towers and orients rows per face. The brick
    # shader is used as the shared material pattern; big silhouette/detail marks
    # should still be authored as geometry when needed.
    set_node_input(brick, "Color1", tint_rgba(rgba, 1.10, opacity))
    set_node_input(brick, "Color2", tint_rgba(rgba, 0.90, opacity))
    set_node_input(brick, "Mortar", tint_rgba(rgba, 0.42, opacity))
    set_node_input(brick, "Scale", 1.35)
    set_node_input(brick, "Mortar Size", 0.026)
    set_node_input(brick, "Mortar Smooth", 0.035)
    set_node_input(brick, "Bias", 0.30)
    set_node_input(brick, "Brick Width", 0.48)
    set_node_input(brick, "Row Height", 0.48)
    set_node_input(brick, "Offset", 0.42)
    set_node_input(brick, "Offset Frequency", 2.0)
    set_node_input(brick, "Squash", 0.62)
    set_node_input(brick, "Squash Frequency", 3.0)
    set_node_input(bump, "Strength", 0.075)
    set_node_input(bump, "Distance", 0.075)

    links.new(tex_coord.outputs["UV"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], brick.inputs["Vector"])
    links.new(brick.outputs["Color"], bsdf.inputs["Base Color"])
    if "Fac" in brick.outputs:
        # Brick Fac gives a cheap material-depth cue: blocks read raised while
        # mortar reads recessed, without adding geometry per block.
        links.new(brick.outputs["Fac"], bump.inputs["Height"])
    if "Normal" in bsdf.inputs:
        links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])


def apply_plain_stone_nodes(mat: Any, bsdf: Any, rgba: tuple[float, float, float, float], opacity: float) -> None:
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    tex_coord = nodes.new(type="ShaderNodeTexCoord")
    mapping = nodes.new(type="ShaderNodeMapping")
    noise = nodes.new(type="ShaderNodeTexNoise")
    ramp = make_color_ramp(nodes, [
        (0.00, tint_rgba(rgba, 0.72, opacity)),
        (0.42, tint_rgba(rgba, 0.94, opacity)),
        (0.78, tint_rgba(rgba, 1.08, opacity)),
        (1.00, tint_rgba(rgba, 1.18, opacity)),
    ])
    bump_noise = nodes.new(type="ShaderNodeTexNoise")
    bump = nodes.new(type="ShaderNodeBump")

    set_node_input(noise, "Scale", 18.0)
    set_node_input(noise, "Detail", 7.0)
    set_node_input(noise, "Roughness", 0.62)
    set_node_input(bump_noise, "Scale", 54.0)
    set_node_input(bump_noise, "Detail", 9.0)
    set_node_input(bump_noise, "Roughness", 0.68)
    set_node_input(bump, "Strength", 0.055)
    set_node_input(bump, "Distance", 0.07)

    links.new(tex_coord.outputs["Generated" if "Generated" in tex_coord.outputs else "Object"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
    links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    links.new(mapping.outputs["Vector"], bump_noise.inputs["Vector"])
    links.new(bump_noise.outputs["Fac"], bump.inputs["Height"])
    if "Normal" in bsdf.inputs:
        links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])


def apply_cloth_nodes(mat: Any, bsdf: Any, rgba: tuple[float, float, float, float], opacity: float) -> None:
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    tex_coord = nodes.new(type="ShaderNodeTexCoord")
    mapping = nodes.new(type="ShaderNodeMapping")
    wave = nodes.new(type="ShaderNodeTexWave")
    noise = nodes.new(type="ShaderNodeTexNoise")
    ramp = make_color_ramp(nodes, [
        (0.24, tint_rgba(rgba, 0.78, opacity)),
        (0.58, tint_rgba(rgba, 1.00, opacity)),
        (1.00, tint_rgba(rgba, 1.18, opacity)),
    ])
    bump = nodes.new(type="ShaderNodeBump")

    if hasattr(wave, "wave_type"):
        wave.wave_type = "RINGS"
    set_node_input(wave, "Scale", 22.0)
    set_node_input(wave, "Distortion", 5.0)
    set_node_input(noise, "Scale", 34.0)
    set_node_input(noise, "Detail", 7.0)
    set_node_input(noise, "Roughness", 0.62)
    set_node_input(bump, "Strength", 0.022)
    set_node_input(bump, "Distance", 0.05)

    links.new(tex_coord.outputs["Generated" if "Generated" in tex_coord.outputs else "Object"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], wave.inputs["Vector"])
    links.new(wave.outputs["Color" if "Color" in wave.outputs else "Fac"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    if "Normal" in bsdf.inputs:
        links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])


def inferred_material_role(color_key: str, explicit_role: str) -> str:
    if explicit_role != "matte":
        return explicit_role
    key = color_key.lower()
    if key in {"stone", "stone_dark", "stone_light", "stone_shadow"}:
        return "storybook_stone_warm"
    if key in {"wood", "wood_light", "wood_dark", "wood_groove", "timber", "trunk", "trunk_dark", "door", "bow", "bow_dark", "quiver", "quiver_dark", "staff", "handle", "belt"}:
        return "storybook_wood_natural"
    return explicit_role


def make_material(name: str, rgba: tuple[float, float, float, float], role: str, opacity: float) -> Any:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (rgba[0], rgba[1], rgba[2], opacity)
        procedural_wood = role in ("storybook_wood_painted", "storybook_wood_natural")
        procedural_stone = role == "storybook_stone_warm"
        procedural_plain_stone = role == "plain_stone"
        procedural_cloth = role == "storybook_cloth"
        procedural_rough = procedural_wood or procedural_stone or procedural_plain_stone
        bsdf.inputs["Roughness"].default_value = 0.76 if procedural_cloth else (0.82 if procedural_plain_stone else (0.72 if procedural_rough else (0.18 if role == "glass" else 0.58)))
        bsdf.inputs["Metallic"].default_value = 0.0
        if procedural_wood:
            apply_wood_nodes(mat, bsdf, rgba, role, opacity)
        elif procedural_stone:
            apply_stone_nodes(mat, bsdf, rgba, opacity)
        elif procedural_plain_stone:
            apply_plain_stone_nodes(mat, bsdf, rgba, opacity)
        elif procedural_cloth:
            apply_cloth_nodes(mat, bsdf, rgba, opacity)
        if role == "absorbent_ink":
            bsdf.inputs["Base Color"].default_value = (0.0, 0.0, 0.0, opacity)
            bsdf.inputs["Roughness"].default_value = 1.0
            if "Specular IOR Level" in bsdf.inputs:
                bsdf.inputs["Specular IOR Level"].default_value = 0.0
        if role in ("emissive", "emissive_magic") and "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = rgba
            bsdf.inputs["Emission Strength"].default_value = 0.6
        if opacity < 1.0:
            bsdf.inputs["Alpha"].default_value = opacity
            mat.blend_method = "BLEND"
            mat.use_screen_refraction = role == "glass"
    return mat


def rotate_xy(x: float, y: float, angle: float) -> tuple[float, float]:
    ca = math.cos(angle)
    sa = math.sin(angle)
    return (x * ca - y * sa, x * sa + y * ca)


def game_xy_to_blender_xy(x: float, y: float) -> tuple[float, float]:
    # World-object specs are authored in game-local footprint coordinates.
    # Runtime projects game ground as screen_x=(x-y), screen_y=(x+y). The Blender
    # camera projects its own ground with the opposite vertical basis, so convert
    # coordinates before projection instead of mirroring final pixels: preserving
    # Z/up while mapping game +X/+Y to Blender -Y/-X makes the camera's ground
    # projection match runtime world_to_screen.
    return -y, -x


def transform_point(point: tuple[float, float, float], frame_angle: float, part_angle: float = 0.0, origin: tuple[float, float, float] | None = None, game_space_world_object: bool = False) -> tuple[float, float, float]:
    x, y, z = point
    if origin is not None and part_angle != 0.0:
        ox, oy, oz = origin
        rx, ry = rotate_xy(x - ox, y - oy, part_angle)
        x, y, z = rx + ox, ry + oy, z
    x, y = rotate_xy(x, y, frame_angle)
    if game_space_world_object:
        x, y = game_xy_to_blender_xy(x, y)
    return (x, y, z)


def cuboid_mesh(part: dict[str, Any], frame_angle: float, game_space_world_object: bool) -> tuple[list[tuple[float, float, float]], list[tuple[int, ...]]]:
    w, d, h = [float(v) for v in part["size"]]
    px, py, pz = [float(v) for v in part["pos"]]
    sx, sy, sz = w * 0.5, d * 0.5, h * 0.5
    local = [
        (px - sx, py - sy, pz - sz), (px + sx, py - sy, pz - sz),
        (px + sx, py + sy, pz - sz), (px - sx, py + sy, pz - sz),
        (px - sx, py - sy, pz + sz), (px + sx, py - sy, pz + sz),
        (px + sx, py + sy, pz + sz), (px - sx, py + sy, pz + sz),
    ]
    part_angle = float(part.get("rotZ", 0.0))
    if "rotation_deg" in part:
        part_angle += math.radians(float(part["rotation_deg"][2]))
    verts = [transform_point(p, frame_angle, part_angle, (px, py, pz), game_space_world_object) for p in local]
    faces: list[tuple[int, ...]] = [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
    return verts, faces


def rock_mesh(part: dict[str, Any], frame_angle: float, game_space_world_object: bool) -> tuple[list[tuple[float, float, float]], list[tuple[int, ...]]]:
    w, d, h = [float(v) for v in part["size"]]
    px, py, pz = [float(v) for v in part["pos"]]
    part_angle = float(part.get("rotZ", 0.0))
    if "rotation_deg" in part:
        part_angle += math.radians(float(part["rotation_deg"][2]))
    rings = [
        (-0.46, 0.94, 0.82, [1.05, 0.90, 1.10, 0.86, 1.00, 0.92, 1.08, 0.88]),
        (-0.12, 1.02, 0.92, [1.10, 0.98, 1.04, 0.92, 1.02, 1.00, 0.96, 0.88]),
        (0.24, 0.64, 0.58, [0.90, 0.76, 1.02, 0.70, 0.86, 0.82, 0.72, 0.66]),
    ]
    angles = [math.radians(v) for v in (2, 41, 93, 137, 188, 224, 279, 324)]
    verts: list[tuple[float, float, float]] = []
    for z_factor, rx_factor, ry_factor, jitter in rings:
        z = pz + h * z_factor
        for angle, scale in zip(angles, jitter):
            x = px + math.cos(angle) * w * 0.5 * rx_factor * scale
            y = py + math.sin(angle) * d * 0.5 * ry_factor * scale
            verts.append(transform_point((x, y, z), frame_angle, part_angle, (px, py, pz), game_space_world_object))
    top = transform_point((px - w * 0.08, py - d * 0.07, pz + h * 0.48), frame_angle, part_angle, (px, py, pz), game_space_world_object)
    verts.append(top)
    faces: list[tuple[int, ...]] = [tuple(reversed(range(8)))]
    for ring_start in (0, 8):
        next_start = ring_start + 8
        for i in range(8):
            faces.append((ring_start + i, ring_start + (i + 1) % 8, next_start + (i + 1) % 8, next_start + i))
    top_index = len(verts) - 1
    for i in range(8):
        faces.append((16 + i, 16 + (i + 1) % 8, top_index))
    return verts, faces


def gable_points(part: dict[str, Any]) -> list[tuple[float, float, float]]:
    w, d, h = [float(v) for v in part["size"]]
    px, py, z0 = [float(v) for v in part["pos"]]
    sx, sy = w * 0.5, d * 0.5
    return [
        (px - sx, py - sy, z0), (px + sx, py - sy, z0), (px, py - sy, z0 + h),
        (px - sx, py + sy, z0), (px + sx, py + sy, z0), (px, py + sy, z0 + h),
    ]


def gable_mesh(part: dict[str, Any], frame_angle: float, with_bottom: bool, game_space_world_object: bool) -> tuple[list[tuple[float, float, float]], list[tuple[int, ...]]]:
    verts = [transform_point(p, frame_angle, game_space_world_object=game_space_world_object) for p in gable_points(part)]
    faces: list[tuple[int, ...]] = [(0, 3, 5, 2), (1, 2, 5, 4), (0, 2, 1), (3, 4, 5)]
    if with_bottom:
        faces.append((0, 1, 4, 3))
    return verts, faces


def poly_mesh(part: dict[str, Any], frame_angle: float, game_space_world_object: bool) -> tuple[list[tuple[float, float, float]], list[tuple[int, ...]]]:
    verts = [transform_point((float(x), float(y), float(z)), frame_angle, game_space_world_object=game_space_world_object) for x, y, z in part["points"]]
    return verts, [tuple(range(len(verts)))]


def assign_cuboid_uvs(mesh: Any, part: dict[str, Any]) -> None:
    w, d, h = [float(v) for v in part.get("size", [1.0, 1.0, 1.0])]
    face_uvs = [
        [(0.0, 0.0), (w, 0.0), (w, d), (0.0, d)],
        [(0.0, 0.0), (0.0, d), (w, d), (w, 0.0)],
        [(0.0, 0.0), (0.0, h), (w, h), (w, 0.0)],
        [(0.0, 0.0), (0.0, h), (d, h), (d, 0.0)],
        [(0.0, 0.0), (0.0, h), (w, h), (w, 0.0)],
        [(0.0, 0.0), (0.0, h), (d, h), (d, 0.0)],
    ]
    uv_layer = mesh.uv_layers.new(name="asset_uv")
    for poly_index, poly in enumerate(mesh.polygons):
        uvs = face_uvs[poly_index] if poly_index < len(face_uvs) else [(0.0, 0.0)] * len(poly.loop_indices)
        for loop_index, uv in zip(poly.loop_indices, uvs):
            uv_layer.data[loop_index].uv = uv


def should_cast_shadow(part: dict[str, Any], spec: dict[str, Any]) -> bool:
    if part.get("castsShadow") is False or part.get("shadowMode") == "none":
        return False
    if part.get("material") in ("glass", "unlit_detail"):
        return False
    if spec.get("shadow") is False:
        # Existing specs suppress generic ellipse shadows. Keep flat decals from
        # casting, but let raised world geometry such as gates/bridges/traps cast.
        if part.get("type") == "poly":
            return False
        size = part.get("size") or [0, 0, 0]
        return float(size[2]) >= 0.12 and max(abs(float(part.get("pos", [0, 0, 0])[2])), 0.0) >= 0.10
    return True


def build_frame(spec: dict[str, Any], frame: dict[str, Any], palette: dict[str, str], render: dict[str, Any]) -> None:
    frame_angle = float(frame.get("angle", 0.0))
    view_index = int(frame.get("viewIndex", 0))
    game_space_world_object = spec.get("category") in {"tiles", "landmarks", "scenery"}
    material_cache: dict[tuple[str, float, str, float], Any] = {}
    for index, part in enumerate(frame["parts"]):
        if part.get("visibleViews") and view_index not in part["visibleViews"]:
            continue
        part_type = part.get("type", "cuboid")
        if part_type == "cuboid":
            verts, faces = cuboid_mesh(part, frame_angle, game_space_world_object)
        elif part_type == "rock":
            verts, faces = rock_mesh(part, frame_angle, game_space_world_object)
        elif part_type == "gable":
            verts, faces = gable_mesh(part, frame_angle, False, game_space_world_object)
        elif part_type == "tent":
            verts, faces = gable_mesh(part, frame_angle, True, game_space_world_object)
        elif part_type == "poly":
            verts, faces = poly_mesh(part, frame_angle, game_space_world_object)
        else:
            raise ValueError(f"unknown generated asset part type: {part_type}")

        mesh = bpy.data.meshes.new(f"{spec['id']}_{frame.get('label', 'frame')}_{index}_mesh")
        mesh.from_pydata(verts, [], faces)
        mesh.update(calc_edges=True)
        if part_type == "cuboid":
            assign_cuboid_uvs(mesh, part)
        obj = bpy.data.objects.new(part.get("name", f"part_{index}"), mesh)
        bpy.context.collection.objects.link(obj)
        color_key = part.get("color", "#ffffff")
        base = hex_to_rgba(palette.get(color_key, color_key))
        amount = float(part.get("light", 1.0))
        rgba = shade_rgba(base, amount)
        opacity = float(part.get("opacity", 1.0))
        role = inferred_material_role(color_key, part.get("material", "matte"))
        mat_key = (color_key, amount, role, opacity)
        mat = material_cache.get(mat_key)
        if mat is None:
            mat = make_material(f"mat_{color_key}_{len(material_cache)}", rgba, role, opacity)
            material_cache[mat_key] = mat
        obj.data.materials.append(mat)
        obj.visible_shadow = should_cast_shadow(part, spec)

        if part_type == "cuboid" and min(float(v) for v in part.get("size", [1, 1, 1])) > 0.05:
            bevel = obj.modifiers.new("tiny_block_bevel", "BEVEL")
            bevel.width = min(float(v) for v in part["size"]) * 0.035
            bevel.segments = 1
            obj.modifiers.new("weighted_normals", "WEIGHTED_NORMAL")


def render_frame(batch: dict[str, Any], spec: dict[str, Any], frame: dict[str, Any], frame_index: int) -> None:
    profile = spec["profile"]
    render = spec["render"]
    clear_scene()
    configure_render(int(profile["sourceW"]), int(profile["sourceH"]), int(render.get("samples", 16)))
    create_camera(render, profile)
    create_lights(render)
    create_shadow_catcher(bool(render.get("shadowCatcher", True)), float(render.get("shadowCatcherSize", 6.0)))
    palette = dict(batch.get("palette", {}))
    palette.update(spec.get("palette", {}))
    build_frame(spec, frame, palette, render)
    out_path = Path(spec["frameOutputs"][frame_index])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    bpy.context.scene.render.filepath = str(out_path)
    bpy.ops.render.render(write_still=True)


def main() -> None:
    args = parse_args()
    with args.batch.open("r", encoding="utf8") as f:
        batch = json.load(f)
    for spec in batch["specs"]:
        print(f"blender asset {spec['category']}/{spec['id']} frames={len(spec['frames'])}")
        for frame_index, frame in enumerate(spec["frames"]):
            render_frame(batch, spec, frame, frame_index)


if __name__ == "__main__":
    main()
