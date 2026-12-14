"""Build a 3D floor plan in Blender from a roborock_get_map geometry file.

Run headless:

    /Applications/Blender.app/Contents/MacOS/Blender --background \
        --python scripts/blender_floorplan.py -- floorplan-map0.json --out build/

Writes floorplan.blend, floorplan.glb and preview.png into --out. Each room
becomes a coloured floor slab with walls standing on its outline, labelled with
its name and area.

Walls are built from the room outlines, not from the map's wall pixels: the
vacuum marks every obstacle it bumped into as "wall", so that layer is a maze
of furniture rather than architecture. Pass --obstacles to add it anyway.

This only runs inside Blender (it imports bpy), so it is not covered by the
pytest suite; the geometry it consumes is tested in tests/test_mapgeom.py.
"""

import argparse
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector
from mathutils.geometry import tessellate_polygon

WALL_HEIGHT_M = 2.4
WALL_THICKNESS_M = 0.09
FLOOR_THICKNESS_M = 0.04
LABEL_CLEARANCE_M = 0.3
"""Labels float above the walls so nothing occludes them from above."""

# Muted, distinguishable room colours; cycled by segment id.
ROOM_COLORS = [
    (0.86, 0.44, 0.36),
    (0.95, 0.68, 0.31),
    (0.45, 0.62, 0.78),
    (0.55, 0.73, 0.53),
    (0.76, 0.55, 0.74),
    (0.92, 0.82, 0.49),
    (0.47, 0.74, 0.72),
    (0.80, 0.62, 0.48),
]
WALL_COLOR = (0.88, 0.87, 0.85)
OBSTACLE_COLOR = (0.42, 0.43, 0.47)
LABEL_COLOR = (0.12, 0.12, 0.14)


def parse_args(argv):
    argv = argv[argv.index("--") + 1 :] if "--" in argv else []
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("geometry", help="floorplan JSON written by roborock_get_map")
    parser.add_argument("--out", default=".", help="output directory")
    parser.add_argument("--wall-height", type=float, default=WALL_HEIGHT_M)
    parser.add_argument("--no-labels", action="store_true")
    parser.add_argument(
        "--obstacles",
        action="store_true",
        help="also extrude the map's wall/obstacle pixels (furniture included)",
    )
    return parser.parse_args(argv)


def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_material(name, color):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    principled = material.node_tree.nodes.get("Principled BSDF")
    if principled:
        principled.inputs["Base Color"].default_value = (*color, 1.0)
        principled.inputs["Roughness"].default_value = 0.8
    material.diffuse_color = (*color, 1.0)
    return material


def new_object(name, mesh, material, collection, thickness=None):
    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(material)
    if thickness:
        solidify = obj.modifiers.new("solidify", "SOLIDIFY")
        solidify.thickness = thickness
        solidify.offset = 0.0  # grow evenly to both sides of the surface
    collection.objects.link(obj)
    return obj


def slab_mesh(name, outline, holes, origin):
    """Flat filled polygon (with holes) at z=0, in metres relative to `origin`."""
    loops = [[Vector((x - origin[0], y - origin[1], 0.0)) for x, y in ring] for ring in [outline, *holes]]
    vertices = [vertex for loop in loops for vertex in loop]
    faces = tessellate_polygon(loops)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.validate()
    mesh.update()
    return mesh


def curtain_mesh(name, rings, origin, height):
    """Vertical surfaces standing on each ring — the wall faces of the plan."""
    vertices, faces = [], []
    for ring in rings:
        base = len(vertices)
        count = len(ring)
        for x, y in ring:
            vertices.append(Vector((x - origin[0], y - origin[1], 0.0)))
            vertices.append(Vector((x - origin[0], y - origin[1], height)))
        for index in range(count):
            low = base + 2 * index
            next_low = base + 2 * ((index + 1) % count)
            faces.append((low, next_low, next_low + 1, low + 1))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.validate()
    mesh.update()
    return mesh


def add_label(name, text, position, size, collection):
    curve = bpy.data.curves.new(type="FONT", name=name)
    curve.body = text
    curve.align_x = "CENTER"
    curve.align_y = "CENTER"
    curve.size = size
    obj = bpy.data.objects.new(name, curve)
    obj.location = position
    collection.objects.link(obj)
    return obj


# Camera directions, as an offset from the plan's centre. The near-vertical
# default keeps every floor visible; the isometric one shows the walls.
VIEWS = {
    "top": Vector((0.16, -0.30, 1.0)),
    "iso": Vector((0.45, -0.80, 0.95)),
}


def add_camera(size_x, size_y, height, direction, margin=1.06):
    span = max(size_x, size_y, 1.0)
    target = Vector((size_x / 2, size_y / 2, height / 2))
    camera_data = bpy.data.cameras.new("camera")
    camera_data.type = "ORTHO"
    camera = bpy.data.objects.new("camera", camera_data)
    offset = direction.normalized() * span * 3
    camera.location = target + offset
    camera.rotation_euler = (-offset).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(camera)

    # Fit the whole plan: project its bounding box into camera space and size
    # the orthographic frame around it, whichever sensor axis is tighter.
    bpy.context.view_layer.update()
    to_camera = camera.matrix_world.inverted()
    local = [
        to_camera @ Vector((x, y, z))
        for x in (0.0, size_x)
        for y in (0.0, size_y)
        for z in (0.0, height)
    ]
    render_settings = bpy.context.scene.render
    aspect = render_settings.resolution_x / render_settings.resolution_y
    half_width = max(abs(point.x) for point in local)
    half_height = max(abs(point.y) for point in local)
    camera_data.ortho_scale = 2 * max(half_width, half_height * aspect) * margin
    return camera


def light_scene():
    sun_data = bpy.data.lights.new("sun", type="SUN")
    sun_data.energy = 4.0
    sun_data.angle = 0.5  # soft shadow edges
    sun = bpy.data.objects.new("sun", sun_data)
    # to_track_quat aims the lamp's -Z axis, so pass the direction light travels.
    sun.rotation_euler = Vector((0.35, 0.5, -1.0)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(sun)

    world = bpy.data.worlds.new("world")
    world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (0.20, 0.23, 0.27, 1.0)
    background.inputs["Strength"].default_value = 1.0
    bpy.context.scene.world = world


def setup_render(width=1600, height=1200):
    scene = bpy.context.scene
    for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "CYCLES"):
        try:
            scene.render.engine = engine
            break
        except TypeError:
            continue
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.film_transparent = False
    if hasattr(scene, "eevee"):
        scene.eevee.taa_render_samples = 64


def render(path):
    bpy.context.scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def build(args):
    plan = json.loads(Path(args.geometry).read_text())
    bounds = plan["bounds_m"]
    origin = (bounds["min_x"], bounds["min_y"])
    size_x = bounds["max_x"] - bounds["min_x"]
    size_y = bounds["max_y"] - bounds["min_y"]

    reset_scene()
    scene_collection = bpy.context.scene.collection

    floors = bpy.data.collections.new("floors")
    walls = bpy.data.collections.new("walls")
    scene_collection.children.link(floors)
    scene_collection.children.link(walls)
    wall_material = make_material("wall", WALL_COLOR)

    for index, room in enumerate(plan["rooms"]):
        if not room["outline_m"]:
            continue
        name = room["name"]
        material = make_material(f"floor-{name}", ROOM_COLORS[index % len(ROOM_COLORS)])
        outlines = [room["outline_m"], *room.get("extra_outlines_m", [])]
        for part, outline in enumerate(outlines):
            holes = room["holes_m"] if part == 0 else []
            mesh = slab_mesh(name, outline, holes, origin)
            new_object(name, mesh, material, floors, thickness=FLOOR_THICKNESS_M)
        # Walls stand on every boundary of the room, holes included.
        rings = [*outlines, *room["holes_m"]]
        wall_mesh = curtain_mesh(f"walls-{name}", rings, origin, args.wall_height)
        new_object(f"walls-{name}", wall_mesh, wall_material, walls, thickness=WALL_THICKNESS_M)

    if args.obstacles and plan["walls_m"]:
        obstacles = bpy.data.collections.new("obstacles")
        scene_collection.children.link(obstacles)
        mesh = curtain_mesh("obstacles", plan["walls_m"], origin, args.wall_height * 0.4)
        new_object("obstacles", mesh, make_material("obstacle", OBSTACLE_COLOR), obstacles)

    if not args.no_labels:
        labels = bpy.data.collections.new("labels")
        scene_collection.children.link(labels)
        label_material = make_material("label", LABEL_COLOR)
        size = max(0.22, min(size_x, size_y) / 26)
        for room in plan["rooms"]:
            centroid = room["centroid_m"]
            position = Vector(
                (
                    centroid[0] - origin[0],
                    centroid[1] - origin[1],
                    args.wall_height + LABEL_CLEARANCE_M,
                )
            )
            label = add_label(
                f"label-{room['segment_id']}",
                f"{room['name']}\n{room['area_m2']:.1f} m²",
                position,
                size,
                labels,
            )
            label.data.materials.append(label_material)

    light_scene()
    setup_render()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, direction in VIEWS.items():
        bpy.context.scene.camera = add_camera(size_x, size_y, args.wall_height, direction)
        render(out / f"preview-{name}.png")
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "floorplan.blend"))
    try:
        bpy.ops.export_scene.gltf(filepath=str(out / "floorplan.glb"), export_format="GLB")
    except (AttributeError, RuntimeError) as err:  # exporter add-on not enabled
        print(f"glTF export skipped: {err}", file=sys.stderr)

    print(f"floor plan: {len(plan['rooms'])} rooms, {plan['total_area_m2']} m2 -> {out}")


if __name__ == "__main__":
    build(parse_args(sys.argv))
