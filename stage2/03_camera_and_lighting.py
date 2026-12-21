"""
03_camera_and_lighting.py  -  Blender 5.3 (bpy)

* Dark-studio world (near-black blue with a faint star field)
* Three-point area lighting (warm key, cool fill, strong rim) + 6 cyan
  "plasma glow" point lights around the torus (so EEVEE lights the interior)
* Render settings for EEVEE (default) or Cycles, AgX colour, compositor bloom
* One smooth Bezier camera path per act (Act I and Act VI have an extra
  cosmic shot). Each camera rides its path with Follow Path, aims at a moving
  target empty with Track To, and uses depth of field focused on that target.
  Timeline markers bound to cameras switch shots automatically.

Timeline (24 fps, 18 min = 25,920 frames):
  Act I 150 s | Act II 180 s | Act III 210 s | Act IV 180 s | Act V 180 s | Act VI 180 s

Run after 01 and 02.
"""

import math

import bpy
from mathutils import Vector

# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #
ENGINE = "BLENDER_EEVEE"        # "BLENDER_EEVEE" (fast) or "CYCLES" (slow on CPU)
RESOLUTION = (1920, 1080)       # set (3840, 2160) for 4K
RESOLUTION_PERCENT = 100
FPS = 24
EEVEE_SAMPLES = 64
CYCLES_SAMPLES = 256
OUTPUT_PATH = "//render/frame_"  # PNG sequence next to the .blend (crash-safe)

ACT_SECONDS = [150, 180, 210, 180, 180, 180]
SUN = Vector((0.0, -1500.0, 200.0))      # must match 01_build_tokamak.py
COL_NAME = "CAMERAS_LIGHTS"


def act_start_frame(act):           # act is 1-based
    return 1 + sum(ACT_SECONDS[:act - 1]) * FPS


# Shot list: (name, act, start_s, end_s, path points, target start, target end, lens, f-stop)
# Start/end seconds are relative to the act. The reactor's cutaway faces -Y.
def S(x, y, z):
    return Vector((x, y, z))


SHOTS = [
    ("CAM_A1_cosmic", 1, 0, 77,
     [SUN + S(-120, 330, 60), SUN + S(-60, 260, 30), SUN + S(-10, 180, 10)],
     SUN, SUN, 50, 16.0),
    ("CAM_A1_reveal", 1, 77, 150,
     [S(0, -60, 12), S(6, -38, 8), S(10, -30, 6)],
     S(0, 0, 0), S(0, 0, -0.5), 35, 8.0),
    ("CAM_A2_cutaway", 2, 0, 180,
     [S(-14, -26, 6), S(-9, -16, 3), S(-7.0, -9.5, 1.2)],
     S(0, 0, 0), S(2.5, -5.8, 0), 28, 4.0),
    ("CAM_A3_exploded", 3, 0, 210,
     [S(-38, -30, 20), S(-10, -46, 16), S(22, -38, 14)],
     S(0, 0, 1), S(0, 0, 0), 28, 11.0),
    ("CAM_A4_fieldline", 4, 0, 180,
     [S(12.5 * math.cos(math.radians(a)), 12.5 * math.sin(math.radians(a)), 4.0)
      for a in (228, 246, 264, 282, 300)],
     S(6.2 * math.cos(math.radians(260)), 6.2 * math.sin(math.radians(260)), 0),
     S(6.2 * math.cos(math.radians(330)), 6.2 * math.sin(math.radians(330)), 0), 24, 4.0),
    ("CAM_A5_heating", 5, 0, 180,
     [S(-4, -24, -7), S(-2, -17, -3), S(-1, -11.5, -0.5)],
     S(0, 0, 3), S(0, -6.2, 0), 30, 4.0),
    ("CAM_A6_pullout", 6, 0, 160,
     [S(8, -16, 4), S(14, -30, 22), S(3, -12, 52), S(0.5, -2, 60)],
     S(0, 0, 0), S(0, 0, 0), 35, 16.0),
    ("CAM_A6_cosmic", 6, 160, 180,
     [SUN + S(-60, 260, 30), SUN + S(-120, 330, 60)],
     SUN, SUN, 50, 16.0),
]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def reset_collection():
    col = bpy.data.collections.get(COL_NAME)
    if col:
        for ob in list(col.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
        bpy.data.collections.remove(col)
    bpy.data.orphans_purge(do_local_ids=True, do_recursive=True)   # unused cameras/lights/curves
    col = bpy.data.collections.new(COL_NAME)
    bpy.context.scene.collection.children.link(col)
    for m in list(bpy.context.scene.timeline_markers):
        if m.name.startswith("CAM_"):
            bpy.context.scene.timeline_markers.remove(m)
    return col


def aim(ob, target):
    direction = Vector(target) - ob.location
    ob.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def area_light(col, name, loc, energy, size, color, target=(0, 0, 0)):
    data = bpy.data.lights.new(name, "AREA")
    data.energy, data.size, data.color = energy, size, color
    data.shape = "DISK"
    ob = bpy.data.objects.new(name, data)
    ob.location = loc
    aim(ob, target)
    col.objects.link(ob)
    return ob


def point_light(col, name, loc, energy, radius, color):
    data = bpy.data.lights.new(name, "POINT")
    data.energy, data.shadow_soft_size, data.color = energy, radius, color
    ob = bpy.data.objects.new(name, data)
    data.use_shadow = False                # sits inside the vessel; shadows add cost, not value
    ob.location = loc
    ob.visible_camera = False
    col.objects.link(ob)
    return ob


# --------------------------------------------------------------------------- #
# World, lights, render
# --------------------------------------------------------------------------- #
def build_world():
    scene = bpy.context.scene
    world = bpy.data.worlds.get("World_DarkStudio") or bpy.data.worlds.new("World_DarkStudio")
    scene.world = world
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    out.location = (600, 0)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-800, 0)
    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.location = (-600, 0)
    vor.inputs["Scale"].default_value = 350.0
    nt.links.new(tc.outputs["Generated"], vor.inputs["Vector"])
    stars = nt.nodes.new("ShaderNodeMapRange")          # tiny bright dots
    stars.location = (-400, 0)
    stars.inputs["From Min"].default_value = 0.0
    stars.inputs["From Max"].default_value = 0.035
    stars.inputs["To Min"].default_value = 1.0
    stars.inputs["To Max"].default_value = 0.0
    nt.links.new(vor.outputs["Distance"], stars.inputs["Value"])
    pw = nt.nodes.new("ShaderNodeMath")
    pw.operation = "POWER"
    pw.location = (-200, 0)
    pw.inputs[1].default_value = 4.0
    nt.links.new(stars.outputs["Result"], pw.inputs[0])
    star_bg = nt.nodes.new("ShaderNodeBackground")
    star_bg.location = (0, -150)
    star_bg.inputs["Color"].default_value = (0.8, 0.85, 1.0, 1.0)
    nt.links.new(pw.outputs[0], star_bg.inputs["Strength"])
    base = nt.nodes.new("ShaderNodeBackground")
    base.location = (0, 100)
    base.inputs["Color"].default_value = (0.004, 0.006, 0.014, 1.0)
    add = nt.nodes.new("ShaderNodeAddShader")
    add.location = (300, 0)
    nt.links.new(base.outputs[0], add.inputs[0])
    nt.links.new(star_bg.outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], out.inputs["Surface"])


def build_lights(col):
    area_light(col, "Key", (-18, -22, 16), 30000, 6.0, (1.0, 0.92, 0.82))
    area_light(col, "Fill", (24, -14, 4), 6000, 10.0, (0.6, 0.75, 1.0))
    area_light(col, "Rim", (6, 26, 14), 40000, 4.0, (0.75, 0.85, 1.0))
    area_light(col, "Top", (0, 0, 24), 8000, 8.0, (1.0, 1.0, 1.0))
    for k in range(6):                                    # light the vessel interior
        a = 2 * math.pi * k / 6 + math.radians(-90)
        point_light(col, f"PlasmaLight_{k}", (6.2 * math.cos(a), 6.2 * math.sin(a), 0.0),
                    1500, 1.2, (0.45, 0.75, 1.0))


def setup_compositor_bloom(scene):
    """Bloom via the Glare node (EEVEE's old bloom checkbox is gone since 4.2)."""
    try:
        ng = bpy.data.node_groups.get("Comp_Bloom") or bpy.data.node_groups.new("Comp_Bloom", "CompositorNodeTree")
        ng.nodes.clear()
        if not any(s.in_out == "OUTPUT" for s in ng.interface.items_tree):
            ng.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        rl = ng.nodes.new("CompositorNodeRLayers")
        rl.location = (-400, 0)
        glare = ng.nodes.new("CompositorNodeGlare")
        glare.location = (0, 0)
        for ident in ("Bloom", "BLOOM"):
            try:
                glare.inputs["Type"].default_value = ident
                break
            except (TypeError, ValueError):
                continue
        glare.inputs["Threshold"].default_value = 1.2
        glare.inputs["Strength"].default_value = 0.35
        glare.inputs["Size"].default_value = 0.7
        out = ng.nodes.new("NodeGroupOutput")
        out.location = (300, 0)
        ng.links.new(rl.outputs["Image"], glare.inputs["Image"])
        ng.links.new(glare.outputs[0], out.inputs[0])
        scene.compositing_node_group = ng
        scene.render.use_compositing = True
        return True
    except Exception as exc:  # compositor API differs between versions; never block the build
        print(f"[03] Bloom compositor skipped: {exc}")
        return False


def setup_render():
    scene = bpy.context.scene
    r = scene.render
    r.engine = ENGINE
    r.resolution_x, r.resolution_y = RESOLUTION
    r.resolution_percentage = RESOLUTION_PERCENT
    r.fps = FPS
    scene.frame_start = 1
    scene.frame_end = sum(ACT_SECONDS) * FPS
    r.film_transparent = False
    r.filepath = OUTPUT_PATH
    r.image_settings.file_format = "PNG"
    r.image_settings.color_depth = "8"

    ee = scene.eevee
    ee.taa_render_samples = EEVEE_SAMPLES
    ee.use_raytracing = True
    ee.volumetric_tile_size = "4"
    ee.volumetric_samples = 96
    ee.volumetric_end = 120.0
    ee.use_shadows = True
    ee.shadow_pool_size = "1024"           # avoids "Shadow buffer full" with many lights

    if ENGINE == "CYCLES":
        cy = scene.cycles
        cy.samples = CYCLES_SAMPLES
        cy.use_adaptive_sampling = True
        cy.use_denoising = True
        cy.device = "CPU"
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for dev_type in ("OPTIX", "CUDA", "HIP", "ONEAPI"):
            try:
                prefs.compute_device_type = dev_type
                prefs.get_devices()
                gpus = [d for d in prefs.devices if d.type != "CPU"]
                if gpus:
                    for d in prefs.devices:
                        d.use = True
                    cy.device = "GPU"
                    break
            except (TypeError, ValueError):
                continue
        print(f"[03] Cycles device: {cy.device}")

    vs = scene.view_settings
    for transform, look in (("AgX", "AgX - Medium High Contrast"), ("Filmic", "Medium High Contrast")):
        try:
            vs.view_transform = transform
            try:
                vs.look = look
            except TypeError:
                pass
            break
        except TypeError:
            continue
    vs.exposure = 0.0
    return setup_compositor_bloom(scene)


# --------------------------------------------------------------------------- #
# Cameras
# --------------------------------------------------------------------------- #
def bezier_path(col, name, points):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.use_path = True
    sp = cu.splines.new("BEZIER")
    sp.bezier_points.add(len(points) - 1)
    for bp, p in zip(sp.bezier_points, points):
        bp.co = p
        bp.handle_left_type = bp.handle_right_type = "AUTO"   # smooth C1 path
    ob = bpy.data.objects.new(name, cu)
    ob.hide_render = True
    col.objects.link(ob)
    return ob


def build_shot(col, shot):
    name, act, t0, t1, points, tgt0, tgt1, lens, fstop = shot
    f0 = act_start_frame(act) + int(t0 * FPS)
    f1 = act_start_frame(act) + int(t1 * FPS) - 1

    path = bezier_path(col, f"{name}_path", points)

    target = bpy.data.objects.new(f"{name}_target", None)
    target.empty_display_type = "SPHERE"
    target.empty_display_size = 0.5
    col.objects.link(target)
    target.location = tgt0
    target.keyframe_insert("location", frame=f0)
    target.location = tgt1
    target.keyframe_insert("location", frame=f1)

    cam_data = bpy.data.cameras.new(name)
    cam_data.lens = lens
    cam_data.clip_start = 0.05
    cam_data.clip_end = 5000.0
    cam_data.dof.use_dof = True
    cam_data.dof.focus_object = target
    cam_data.dof.aperture_fstop = fstop
    cam = bpy.data.objects.new(name, cam_data)
    col.objects.link(cam)

    follow = cam.constraints.new("FOLLOW_PATH")
    follow.target = path
    follow.use_fixed_location = True
    follow.use_curve_follow = False
    follow.offset_factor = 0.0
    follow.keyframe_insert("offset_factor", frame=f0)      # Bezier keys = ease in/out
    follow.offset_factor = 1.0
    follow.keyframe_insert("offset_factor", frame=f1)

    track = cam.constraints.new("TRACK_TO")
    track.target = target
    track.track_axis = "TRACK_NEGATIVE_Z"
    track.up_axis = "UP_Y"

    marker = bpy.context.scene.timeline_markers.new(name, frame=f0)
    marker.camera = cam
    return cam, f0, f1


def main():
    col = reset_collection()
    build_world()
    build_lights(col)
    bloom = setup_render()
    shots = [build_shot(col, s) for s in SHOTS]
    scene = bpy.context.scene
    scene.camera = shots[0][0]
    scene.frame_set(1)
    print(f"[03] Engine {scene.render.engine}, {scene.render.resolution_x}x{scene.render.resolution_y} "
          f"@ {FPS} fps, frames 1-{scene.frame_end}, bloom={'on' if bloom else 'off'}, "
          f"view={scene.view_settings.view_transform}")
    for cam, f0, f1 in shots:
        print(f"[03]   {cam.name:18s} frames {f0:>5}-{f1:<5} ({(f1 - f0 + 1) / FPS:.0f} s)")


if __name__ == "__main__":
    main()
