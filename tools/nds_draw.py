"""Run inside Blender by tools/import_ndsatlas.py: draws DS map pieces from above, unlit, 16 px per tile.

  Blender -b --factory-startup -P tools/nds_draw.py -- jobs.json

jobs.json: [{"out": png, "chunk": glb, "buildings": [[glb, x, y, z, yaw], ...]}], positions in the game's units (a tile is
16, a piece's model is centred on 0, 0). glTF is Y-up, so the game's z (south) becomes Blender's -y. A job may also
give "view": [x, z, width, height], what to show instead of the piece's own square (a whole map whose models spill
past their pieces), and "ground", the height that stays on its tiles. The ground used is written to <png>.ground;
a job with "ground only" writes just that, and draws nothing. "pieces": [[glb, x, z], ...] are a whole map's other
pieces, set beside the first; the ground is picked over them all. A job that fails is skipped: its picture is not written.

The view is slanted like the games' own: whatever stands above the ground leans north by LEAN of its height, so house
fronts and tree trunks show while the ground stays on its tiles (and the Atlas' pins with it). The picture is TOP px
taller than the piece, for what leans past its north edge; tools/import_ndsatlas.py lays pieces north to south.
"""
import collections, json, math, sys

import bpy
import mathutils

SIZE, TOP, LEAN = 512, 128, 0.75  # one piece: 32 tiles x 16 units, at 16 px per tile


def lean(objs, ground=None):
    """Bakes each object's placement into its mesh, then shears it: y += LEAN x (height above the ground). The ground is
    the height most of the piece's own model sits at, unless given. Returns it."""
    world = {o: o.matrix_world.copy() for o in objs}
    for o in objs:
        o.parent = None
    meshes = [o for o in objs if o.type == "MESH"]
    for o in meshes:
        if o.data.users > 1:
            o.data = o.data.copy()
        o.data.transform(world[o])
        o.matrix_world.identity()
    if ground is None:
        heights = collections.Counter(round(v.co.z) for o in meshes if o.get("piece") for v in o.data.vertices)
        ground = heights.most_common(1)[0][0] if heights else 0
    for o in meshes:
        for v in o.data.vertices:
            v.co.y += LEAN * (v.co.z - ground)
    return ground


def draw(job):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=job["chunk"])
    for path, x, z in job.get("pieces", []):
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=path)
        for o in bpy.data.objects:
            if o not in before and o.parent is None:
                o.matrix_world = mathutils.Matrix.Translation((x, -z, 0)) @ o.matrix_world
    for o in bpy.data.objects:
        o["piece"] = True
    for path, x, y, z, yaw in job["buildings"]:
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=path)
        for o in bpy.data.objects:
            if o not in before and o.parent is None:  # turned about its own origin (yaw: degrees, anticlockwise), then placed
                o.matrix_world = (mathutils.Matrix.Translation((x, -z, y)) @ mathutils.Matrix.Rotation(math.radians(yaw), 4, "Z")
                                  @ o.matrix_world)
    bpy.context.view_layer.update()
    open(job["out"] + ".ground", "w").write(str(lean(list(bpy.data.objects), job.get("ground"))))
    if job.get("ground only"):
        return
    x0, z0, w, h = job.get("view", (-SIZE / 2, -SIZE / 2, SIZE, SIZE))
    sc = bpy.context.scene
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.type, cam.data.ortho_scale, cam.data.clip_end = "ORTHO", max(w, h + TOP), 8000
    cam.location, cam.rotation_euler = (x0 + w / 2, -(z0 + (h - TOP) / 2), 4000), (0, 0, 0)
    engines = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
    sc.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engines else "BLENDER_EEVEE"
    sc.render.resolution_x, sc.render.resolution_y = w, h + TOP
    sc.render.film_transparent = True
    sc.render.filter_size = 0.0
    sc.render.image_settings.color_mode = "RGBA"
    sc.view_settings.view_transform = "Standard"
    sc.render.filepath = job["out"]
    bpy.ops.render.render(write_still=True)


for job in json.load(open(sys.argv[sys.argv.index("--") + 1])):
    try:
        draw(job)
    except Exception as e:
        print("not drawn:", job["out"], e, flush=True)
