"""
05_build_shots_from_script.py  -  Blender 5.3 (bpy)        STAGE 3: shot assembly

Turns the Stage-1 Gemini JSON (Hindi narration) into a cut-ready Blender timeline:

  1. Timeline      every scene gets its own frame range. Length = narration
                   duration (or the real voice-over file length if you recorded
                   it) + a short breath; acts are separated by a pause.
  2. Voice-over    optional: A1_S01.wav / .mp3 ... from --audio are placed in the
                   Video Sequencer, so Blender plays and renders them in sync.
  3. Cameras       one camera per scene, generated from its `camera_angle`
                   preset (+ a deterministic variation so repeated presets differ),
                   aimed at the subject implied by `visible_components`.
                   Timeline markers switch cameras on every cut.
  4. Visibility    `visible_components` drive hide_render keyframes per scene.
  5. Particle FX   `particle_fx` = a D + T -> He-4 + n fusion-reaction rig on its
                   own dark stage (non-reactor shots), or glowing ions streaming
                   along the field lines (reactor shots).
  6. Mood          `visual_mood` keywords tint/scale the key light per scene.
  7. Act III       the exploded-view assembly from 04 is re-timed to the real
                   length of Act III.
  8. Exports       subtitles_hi.srt (Hindi, UTF-8, YouTube-ready) and
                   cue_sheet.csv (opens in Excel with Hindi intact) for VO
                   recording and the edit.

Text overlays (`text_overlay`) are NOT rendered in Blender: Blender's text
objects cannot shape Devanagari correctly (broken conjuncts/matras). They are
listed in the cue sheet for your video editor instead.

Run (after Stage 2 has produced tokamak_documentary.blend):
  blender -b ..\\stage2\\tokamak_documentary.blend -P 05_build_shots_from_script.py -- ^
          --script ..\\stage1\\documentary_script.json  [--audio D:\\vo_hindi]  [--out stage3_output]
Inside Blender: open the .blend, load this file in the Scripting tab, edit
DEFAULT_SCRIPT below if needed, Run Script.

Run this LAST: re-running 04 afterwards would wipe the per-scene visibility keys.
"""

import argparse
import csv
import importlib.util
import json
import math
import re
import sys
import zlib
from pathlib import Path

import bmesh
import bpy
from bpy_extras import anim_utils
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cinematic  # noqa: E402  (look + shot list)

# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #
FPS = 24
SCENE_TAIL_S = 0.55             # breath after each narration line
ACT_GAP_S = 4.5                 # act title card (also before Act I)
END_HOLD_S = 6.0                # end card after the last line
STRICT_VISIBILITY = False       # True: also hide vessel/coils/solenoid when a scene omits them
SUBTITLE_MAX_WORDS = 12
AUDIO_EXTS = (".wav", ".mp3", ".flac", ".ogg", ".m4a")

R0 = 6.2                                        # must match 01_build_tokamak.py
SUN = Vector((0.0, -1500.0, 200.0))
FX_STAGE = Vector((-2500.0, 2500.0, -2500.0))   # dark void no reactor camera looks at

REACTOR = {"central_solenoid", "vacuum_vessel", "toroidal_field_coils",
           "poloidal_field_coils", "plasma_core", "magnetic_field_lines"}
ALL_COMPONENTS = REACTOR | {"sun_sphere", "particle_fx", "text_overlay", "hall"}
CAMERA_PRESETS = {"wide_orbit", "slow_push_in", "cutaway_interior", "top_down", "low_hero",
                  "macro_closeup", "tracking_field_line", "exploded_view", "cosmic_wide"}

SHOT_COL = "SHOTS"
FX_COL = "particle_fx"
ION_COL = "particle_fx_ions"


# --------------------------------------------------------------------------- #
# Paths / arguments
# --------------------------------------------------------------------------- #
def here():
    try:
        return Path(__file__).resolve().parent
    except NameError:
        return Path(bpy.path.abspath("//"))


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    stage1 = here().parent / "stage1"
    default = stage1 / "documentary_script.json"
    if not default.exists():
        default = stage1 / "sample_act1.json"
    ap = argparse.ArgumentParser(prog="05_build_shots_from_script.py")
    ap.add_argument("--script", default=str(default), help="Stage-1 JSON (full script or one act)")
    ap.add_argument("--audio", default=None, help="Folder with per-scene VO files named <scene_id>.wav/.mp3")
    ap.add_argument("--out", default=str(here() / "stage3_output"), help="Folder for SRT / CSV exports")
    ap.add_argument("--no-save", action="store_true", help="Do not save the .blend (background mode)")
    return ap.parse_args(argv)


# --------------------------------------------------------------------------- #
# Script loading and timeline
# --------------------------------------------------------------------------- #
def load_acts(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    acts = data["acts"] if "acts" in data else [data]
    for act in acts:
        for sc in act["scenes"]:
            if sc["camera_angle"] not in CAMERA_PRESETS:
                print(f"[05] WARNING {sc['scene_id']}: unknown camera_angle "
                      f"'{sc['camera_angle']}', using wide_orbit")
                sc["camera_angle"] = "wide_orbit"
            unknown = set(sc["visible_components"]) - ALL_COMPONENTS
            if unknown:
                print(f"[05] WARNING {sc['scene_id']}: ignoring components {sorted(unknown)}")
            sc["visible_components"] = [c for c in sc["visible_components"] if c in ALL_COMPONENTS]
    return sorted(acts, key=lambda a: a["act_number"])


def find_audio(audio_dir, scene_id):
    if not audio_dir:
        return None
    for ext in AUDIO_EXTS:
        p = Path(audio_dir).resolve() / f"{scene_id}{ext}"   # absolute: Blender and 07 need it
        if p.exists():
            return p
    return None


def build_timeline(acts, audio_dir):
    scene = bpy.context.scene
    se = scene.sequence_editor_create()
    for strip in list(se.strips):
        if strip.name.startswith("VO_"):
            se.strips.remove(strip)

    shots, act_ranges = [], {}
    cur = 1
    timings = {}
    if audio_dir and (Path(audio_dir) / "timings.json").exists():
        timings = json.loads((Path(audio_dir) / "timings.json").read_text(encoding="utf-8"))
    for a_i, act in enumerate(acts):
        act_start = cur
        cur += round(ACT_GAP_S * FPS)
        for sc in act["scenes"]:
            speech_s = float(sc["duration_seconds"])
            audio = find_audio(audio_dir, sc["scene_id"])
            if audio:
                strip = se.strips.new_sound(f"VO_{sc['scene_id']}", str(audio),
                                            channel=1 + len(shots) % 2, frame_start=cur)
                speech_s = strip.frame_final_duration / FPS
                if sc["scene_id"] in timings:                    # ignore silence after the last word
                    speech_s = min(speech_s, timings[sc["scene_id"]]["end"] + 0.1)
                se.strips.remove(strip)                          # only measured; 07 places the sound
            n_frames = max(FPS, round((speech_s + SCENE_TAIL_S) * FPS))
            shots.append({**sc, "act": act["act_number"], "act_title": act.get("act_title", ""),
                          "f0": cur, "f1": cur + n_frames - 1,
                          "speech_frames": round(speech_s * FPS),
                          "words": timings.get(sc["scene_id"], {}).get("words", []) if audio else [],
                          "audio": str(audio) if audio else ""})
            cur += n_frames
        act_ranges[act["act_number"]] = (act_start, cur - 1)
    scene.render.fps = FPS
    return shots, act_ranges


def plan_renders(shots, act_ranges, wanted_fps=FPS):
    """Edit list + list of clips to render.
    Act III (the assembly) is unique and rendered in full. Elsewhere a camera move that is used
    several times is rendered once and reused mirrored / reframed, which halves the render time."""
    subs = [sub for sc in shots for sub in cinematic.plan_subshots(sc)]
    for a, (start, _) in act_ranges.items():                     # first shot runs under the title card
        next(s for s in subs if s["act"] == a)["f0"] = start
    subs[-1]["f1"] += round(END_HOLD_S * FPS)

    clips, cur, uses = [], 1, {}
    if 3 in act_ranges:
        for sub in (s for s in subs if s["act"] == 3):
            n = sub["f1"] - sub["f0"] + 1
            clips.append({**sub, "f0": cur, "f1": cur + n - 1})
            sub["src"] = cur
            cur += n
    first_master = cur
    for sub in (s for s in subs if s["act"] != 3):
        uses.setdefault(sub["move"], []).append(sub)
    for move, users in uses.items():
        n = max(u["f1"] - u["f0"] + 1 for u in users)
        comps = set().union(*(u["visible_components"] for u in users))
        clips.append({**users[0], "scene_id": f"M_{move}", "act": 0, "f0": cur, "f1": cur + n - 1,
                      "visible_components": sorted(comps)})
        for k, u in enumerate(users):
            u["src"], u["mirror"], u["zoom"] = cur, k % 2 == 1, 1.0 + 0.10 * (k // 2)
        cur += n
    edit = [{"scene": s["scene_id"], "act": s["act"], "move": s["move"], "f0": s["f0"], "f1": s["f1"],
             "src": s["src"], "mirror": s.get("mirror", False), "zoom": s.get("zoom", 1.0)} for s in subs]
    bpy.context.scene.frame_start = 1
    bpy.context.scene.frame_end = cur - 1
    return edit, clips, first_master


def bake_modifiers():
    """Freeze booleans/bevels to plain meshes: saves about 1 s on every rendered frame."""
    dg = bpy.context.evaluated_depsgraph_get()
    todo = [o for o in bpy.context.scene.objects if o.type == "MESH" and o.modifiers]
    new = [(o, bpy.data.meshes.new_from_object(o.evaluated_get(dg), depsgraph=dg)) for o in todo]
    for o, me in new:
        o.modifiers.clear()
        o.data = me
    return len(new)


# --------------------------------------------------------------------------- #
# Camera presets
# --------------------------------------------------------------------------- #
def polar(r, az_deg, z):
    a = math.radians(az_deg)
    return Vector((r * math.cos(a), r * math.sin(a), z))


def variation(scene_id):
    """Deterministic value in [-1, 1] so the same preset looks different per scene."""
    return (zlib.crc32(scene_id.encode()) % 2001) / 1000.0 - 1.0


def uses_fx_stage(comps):
    return not (comps & REACTOR) and "sun_sphere" not in comps


def camera_plan(sc):
    """Returns (path points, target start, target end, lens mm, f-stop[, subject object name]).
    A subject name means the shot is glued to that object (it may move in Act III)."""
    angle = sc["camera_angle"]
    comps = set(sc["visible_components"])
    v = variation(sc["scene_id"])
    reactor = comps & REACTOR

    if angle == "cosmic_wide" or (not reactor and "sun_sphere" in comps):
        az = 100 + 20 * v
        pts = [SUN + polar(350, az - 6, 60), SUN + polar(290, az, 35), SUN + polar(230, az + 6, 15)]
        return pts, SUN, SUN, 50, 16.0

    if uses_fx_stage(comps):
        az = -100 + 30 * v
        pts = [FX_STAGE + polar(9.0, az, 2.0), FX_STAGE + polar(8.0, az + 20, 1.5),
               FX_STAGE + polar(7.0, az + 40, 1.0)]
        return pts, FX_STAGE, FX_STAGE, 35, 2.8

    if angle == "wide_orbit":
        a = -120 + 20 * v
        return [polar(34, a + 12 * k, 10) for k in range(5)], Vector(), Vector(), 35, 11.0
    if angle == "slow_push_in":
        a = -90 + 15 * v
        return ([polar(42, a, 9), polar(31, a, 6.5), polar(22, a, 4)],
                Vector(), Vector((0, -3, 0)), 35, 8.0)
    if angle == "cutaway_interior":
        a = -126 + 10 * v
        return ([polar(29.5, a + 8, 6), polar(18.5, a + 4, 3), polar(11.8, a, 1.2)],
                Vector(), polar(R0, -70 + 10 * v, 0), 28, 4.0)
    if angle == "top_down":
        return ([Vector((3 * v, -8, 44)), Vector((1 + 2 * v, -4, 50)), Vector((0.5, -1.5, 54))],
                Vector(), Vector(), 35, 11.0)
    if angle == "low_hero":
        a = -100 + 15 * v
        return ([polar(20, a, -8), polar(19, a + 15, -7.5), polar(18, a + 30, -7)],
                Vector((0, 0, 4)), Vector((0, 0, 3)), 24, 8.0)
    if angle == "tracking_field_line":
        s = 228 + 10 * v
        return ([polar(12.5, s + 18 * k, 4) for k in range(5)],
                polar(R0, s + 32, 0), polar(R0, s + 102, 0), 24, 4.0)
    if angle == "exploded_view":
        rot = 10 * v
        base = [Vector((-38, -30, 20)), Vector((-10, -46, 16)), Vector((22, -38, 14))]
        pts = []
        for p in base:
            r, az = math.hypot(p.x, p.y), math.degrees(math.atan2(p.y, p.x)) + rot
            pts.append(polar(r, az, p.z))
        return pts, Vector((0, 0, 1)), Vector(), 28, 11.0

    # macro_closeup: pick the most important listed subject
    if "plasma_core" in comps or "magnetic_field_lines" in comps or not reactor:
        # grazing view along the glowing upper limb of the plasma, dark vessel behind
        return ([Vector((4.5 + v, -12.5, 5.0)), Vector((3.0 + v, -10.8, 3.8))],
                Vector((-1.0, -6.4, 1.2)), Vector((-2.5, -6.0, 1.0)), 35, 4.0)
    if "toroidal_field_coils" in comps:
        p = polar(9.1, 210, 0)
        return ([p + Vector((-4.5, -7.5, 3.5)), p + Vector((-3.0, -6.0, 2.2))],
                p + Vector((0, 0, 1.5)), p + Vector((0, 0, 0.8)), 35, 4.0, "TF_Coil_11")          # the coil at 210 deg
    if "central_solenoid" in comps:
        return ([Vector((1.5, -9.0, 3.6)), Vector((0.6, -6.5, 3.0))],
                Vector((0, -2.0, 3.0)), Vector((0, -2.0, 2.0)), 50, 2.8, "CS_Root")
    if "poloidal_field_coils" in comps:
        p = polar(10.0, -40, 1.8)
        return [polar(14.5, -55, 3.5), polar(13, -50, 2.6)], p, p, 50, 2.8, "PF3"
    p = polar(R0, -42, 0)                                    # vessel cut face
    return [polar(11, -70, 3), polar(9.5, -62, 2)], p, p, 40, 4.0


# --------------------------------------------------------------------------- #
# Cameras
# --------------------------------------------------------------------------- #
def reset_shots_collection():
    col = bpy.data.collections.get(SHOT_COL)
    if col:
        for ob in list(col.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
        bpy.data.collections.remove(col)
    col = bpy.data.collections.new(SHOT_COL)
    bpy.context.scene.collection.children.link(col)
    markers = bpy.context.scene.timeline_markers
    for m in list(markers):
        if m.name.startswith(("CAM_", "SHOT_")):        # replace the per-act cameras from 03
            markers.remove(m)
    return col


def home_matrix(ob):
    """World matrix of a component in its assembled position (04 may move it)."""
    if ob.name.startswith("TF_Coil"):
        return Matrix.Rotation(ob.rotation_euler.z, 4, "Z")
    if "home_z" in ob:
        return Matrix.Translation((0, 0, ob["home_z"]))
    if ob.name.startswith("PF"):
        return Matrix.Translation((0, 0, ob.location.z))
    return Matrix.Identity(4)


def attach(child, parent):
    """Parent so that `child`'s coordinates are world-space at the parent's home pose."""
    child.parent = parent
    child.matrix_parent_inverse = home_matrix(parent).inverted()


def build_camera(col, sc):
    plan = cinematic.MOVES[sc["move"]] if "move" in sc else camera_plan(sc)
    pts, tgt0, tgt1, lens, fstop = plan[:5]
    subject = bpy.data.objects.get(plan[5]) if len(plan) > 5 else None
    name = f"SHOT_{sc['scene_id']}"
    f0, f1 = sc["f0"], sc["f1"]

    cu = bpy.data.curves.new(f"{name}_path", "CURVE")
    cu.dimensions = "3D"
    cu.use_path = True
    sp = cu.splines.new("BEZIER")
    sp.bezier_points.add(len(pts) - 1)
    for bp, p in zip(sp.bezier_points, pts):
        bp.co = p
        bp.handle_left_type = bp.handle_right_type = "AUTO"
    path = bpy.data.objects.new(f"{name}_path", cu)
    path.hide_render = True
    col.objects.link(path)
    if subject:
        attach(path, subject)

    target = bpy.data.objects.new(f"{name}_target", None)
    target.empty_display_size = 0.4
    col.objects.link(target)
    if subject:
        attach(target, subject)
    for frame, loc in ((f0, tgt0), (f1, tgt1)):
        target.location = loc
        target.keyframe_insert("location", frame=frame)

    data = bpy.data.cameras.new(name)
    data.lens, data.clip_start, data.clip_end = lens, 0.05, 5000.0
    data.dof.use_dof = True
    data.dof.focus_object = target
    data.dof.aperture_fstop = fstop
    cam = bpy.data.objects.new(name, data)
    col.objects.link(cam)

    follow = cam.constraints.new("FOLLOW_PATH")
    follow.target = path
    follow.use_fixed_location = True
    for frame, val in ((f0, 0.0), (f1, 1.0)):
        follow.offset_factor = val
        follow.keyframe_insert("offset_factor", frame=frame)
    track = cam.constraints.new("TRACK_TO")
    track.target = target
    track.track_axis, track.up_axis = "TRACK_NEGATIVE_Z", "UP_Y"

    for ob in (cam, target):                             # steady glide, no stop-start between cuts
        for fc in anim_utils.action_get_channelbag_for_slot(ob.animation_data.action,
                                                            ob.animation_data.action_slot).fcurves:
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"

    marker = bpy.context.scene.timeline_markers.new(name, frame=f0)
    marker.camera = cam
    sc["camera_object"] = name
    return cam


# --------------------------------------------------------------------------- #
# Particle FX: fusion-reaction stage + ion swarm
# --------------------------------------------------------------------------- #
def emissive_material(name, color, strength, base=None):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (*(base or color), 1.0)
    bsdf.inputs["Roughness"].default_value = 0.25
    bsdf.inputs["Coat Weight"].default_value = 1.0
    bsdf.inputs["Emission Color"].default_value = (*color, 1.0)
    bsdf.inputs["Emission Strength"].default_value = strength
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    mat.diffuse_color = (*color, 1.0)
    return mat


def sphere_mesh(name, radius, subdiv=3):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=radius)
    bm.to_mesh(me)
    bm.free()
    me.shade_smooth()
    return me


NUCLEON_LAYOUT = {
    1: [(0, 0, 0)],
    2: [(-0.3, 0, 0), (0.3, 0, 0)],
    3: [(-0.3, -0.18, 0), (0.3, -0.18, 0), (0, 0.34, 0)],
    4: [(0.3, 0.3, 0.3), (-0.3, -0.3, 0.3), (-0.3, 0.3, -0.3), (0.3, -0.3, -0.3)],
}


def nucleus(col, name, n_protons, n_neutrons, meshes):
    root = bpy.data.objects.new(name, None)
    root.empty_display_size = 0.6
    col.objects.link(root)
    kinds = ["p"] * n_protons + ["n"] * n_neutrons
    for k, (kind, off) in enumerate(zip(kinds, NUCLEON_LAYOUT[len(kinds)])):
        ob = bpy.data.objects.new(f"{name}_{kind}{k}", meshes[kind])
        ob.location = off
        ob.parent = root
        col.objects.link(ob)
    return root


def get_child_collection(name, parent_name):
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        bpy.data.collections[parent_name].children.link(col)
    for ob in list(col.all_objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    return col


def build_fx_rig():
    if "TOKAMAK" not in bpy.data.collections:
        raise RuntimeError("Run Stage 2 (run_all.py) first - TOKAMAK collection missing.")
    col = get_child_collection(FX_COL, "TOKAMAK")
    meshes = {"p": sphere_mesh("Proton", 0.35), "n": sphere_mesh("Neutron", 0.35)}
    meshes["p"].materials.append(emissive_material("MAT_Proton", (1.0, 0.10, 0.03), 0.5))
    meshes["n"].materials.append(emissive_material("MAT_Neutron", (0.10, 0.40, 1.0), 0.35,
                                                   base=(0.12, 0.30, 0.75)))
    rig = {
        "D": nucleus(col, "FX_Deuterium", 1, 1, meshes),
        "T": nucleus(col, "FX_Tritium", 1, 2, meshes),
        "He": nucleus(col, "FX_Helium4", 2, 2, meshes),
        "n": nucleus(col, "FX_Neutron", 0, 1, meshes),
    }
    flash_me = sphere_mesh("FusionFlash", 1.0, 4)
    flash_me.materials.append(emissive_material("MAT_FusionFlash", (1.0, 0.55, 0.22), 5.0))
    flash = bpy.data.objects.new("FX_Flash", flash_me)
    flash.visible_shadow = False
    col.objects.link(flash)
    rig["flash"] = flash
    for ob in rig.values():
        ob.location = FX_STAGE
    for name, off, energy, color in (("FX_Key", (-6, -9, 7), 900, (1.0, 0.75, 0.55)),
                                     ("FX_Rim", (5, 9, 5), 1800, (0.35, 0.6, 1.0))):
        data = bpy.data.lights.new(name, "AREA")
        data.energy, data.size, data.color = energy, 4.0, color
        lamp = bpy.data.objects.new(name, data)
        lamp.location = FX_STAGE + Vector(off)
        lamp.rotation_euler = (-Vector(off)).to_track_quat("-Z", "Y").to_euler()
        col.objects.link(lamp)

    ion_col = get_child_collection(ION_COL, FX_COL)
    ion_me = sphere_mesh("Ion", 0.07, 2)
    ion_me.materials.append(emissive_material("MAT_Ion", (1.0, 0.55, 0.25), 9.0))
    lines = sorted(bpy.data.collections["magnetic_field_lines"].objects, key=lambda o: o.name)
    ions = []
    for k in range(36):
        line = lines[k % len(lines)]
        line.data.use_path = True
        ion = bpy.data.objects.new(f"FX_Ion_{k:02d}", ion_me)
        ion.visible_shadow = False
        ion_col.objects.link(ion)
        con = ion.constraints.new("FOLLOW_PATH")
        con.target = line
        con.use_fixed_location = True
        fc = con.driver_add("offset_factor")
        fc.driver.type = "SCRIPTED"
        fc.driver.expression = f"fmod(frame*0.0015 + {(k * 0.618) % 1:.4f}, 1.0)"   # looping flow
        ions.append(ion)
    return col, ion_col, rig


def key(ob, prop, frame, value):
    setattr(ob, prop, value)
    ob.keyframe_insert(prop, frame=frame)


def animate_reaction(rig, f0, f1):
    """D + T collide at 45% of the shot -> flash -> He-4 drifts, neutron streaks away."""
    tc = f0 + int((f1 - f0) * 0.45)
    S = FX_STAGE
    one, zero = Vector((1, 1, 1)), Vector((0, 0, 0))
    for name, start, spin in (("D", Vector((-7, 0, 0.5)), 5.0), ("T", Vector((7, 0, -0.5)), -4.0)):
        ob = rig[name]
        key(ob, "location", f0, S + start)
        key(ob, "location", tc, S + start * 0.05)
        key(ob, "scale", f0, one)
        key(ob, "scale", tc, one)
        key(ob, "scale", tc + 1, zero)
        key(ob, "rotation_euler", f0, (0, 0, 0))
        key(ob, "rotation_euler", tc, (spin * 0.3, 0, spin))
    he, n, flash = rig["He"], rig["n"], rig["flash"]
    for ob in (he, n):
        key(ob, "scale", f0, zero)
        key(ob, "scale", tc, zero)
        key(ob, "scale", tc + 1, one)
        key(ob, "location", tc, S)
    key(he, "location", f1, S + Vector((-3, 1.5, 0.5)))           # 3.5 MeV: slow
    key(he, "rotation_euler", tc, (0, 0, 0))
    key(he, "rotation_euler", f1, (1.0, 0, 3.0))
    key(n, "location", tc + 6, S + Vector((5, -1.3, 0)))         # 14.1 MeV: fast
    key(n, "location", tc + 36, S + Vector((30, -8, 0)))
    key(flash, "scale", f0, zero)
    key(flash, "scale", tc - 1, zero)
    key(flash, "scale", tc + 3, Vector((0.9, 0.9, 0.9)))
    key(flash, "scale", tc + 18, zero)


# --------------------------------------------------------------------------- #
# Visibility and mood
# --------------------------------------------------------------------------- #
def visibility_groups(fx_col, ion_col):
    def objs(name):
        c = bpy.data.collections.get(name)
        return list(c.all_objects) if c else []
    stage = [o for o in fx_col.objects]                          # not the ion child collection
    groups = {c: objs(c) for c in REACTOR | {"sun_sphere"}}
    groups["plasma_core"] += [o for o in bpy.data.objects if o.name.startswith("PlasmaLight_")]
    groups["_fx_stage"] = stage + [c for o in stage for c in o.children]
    groups["_ions"] = list(ion_col.objects)
    groups["hall"] = objs(cinematic.HALL)
    # lights that belong to the reactor are off in space and particle shots
    groups["vacuum_vessel"] += [bpy.data.objects[n] for n in ("Key", "Fill", "Rim", "Top") if n in bpy.data.objects]
    return groups


def scene_wants(group, comps):
    if group == "_fx_stage":
        return "particle_fx" in comps and uses_fx_stage(comps)
    if group == "_ions":
        return "particle_fx" in comps and bool(comps & REACTOR)
    if not STRICT_VISIBILITY and "hall" not in comps and comps & REACTOR and group in REACTOR - {"plasma_core", "magnetic_field_lines"}:
        return True
    return group in comps


def remove_fcurve(ob, data_path):
    """Delete one animated property, keeping the object's other keys (e.g. 04's moves)."""
    ad = ob.animation_data
    if not (ad and ad.action and ad.action_slot):
        return
    cb = anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)
    if cb is None:
        return
    fc = cb.fcurves.find(data_path)
    if fc is not None:
        cb.fcurves.remove(fc)


def key_visibility(shots, groups):
    for objs in groups.values():                                 # re-run safe
        for ob in objs:
            remove_fcurve(ob, "hide_render")
    for sc in shots:
        comps = set(sc["visible_components"])
        for group, objs in groups.items():
            hidden = not scene_wants(group, comps)
            for ob in objs:
                ob.hide_render = hidden
                ob.keyframe_insert("hide_render", frame=sc["f0"])
    for objs in groups.values():                                 # viewport stays usable
        for ob in objs:
            ob.hide_viewport = False


MOODS = [
    (("warm", "amber", "orange", "gold", "fire", "sun", "hot"), (1.0, 0.80, 0.58), None),
    (("cold", "cool", "blue", "cyan", "ice", "steel", "clinical"), (0.70, 0.82, 1.0), None),
    (("tension", "mysterious", "dark", "ominous", "danger", "unstable"), None, 0.55),
    (("awe", "hope", "triumph", "bright", "reveal", "monumental"), None, 1.25),
]


def key_mood(shots):
    key_light = bpy.data.objects.get("Key")
    if key_light is None:
        return 0
    light = key_light.data
    if light.animation_data:
        light.animation_data.action = None
    base_energy = light.get("base_energy", light.energy)
    light["base_energy"] = base_energy
    for sc in shots:
        mood = sc["visual_mood"].lower()
        color, gain = (1.0, 0.92, 0.82), 1.0
        for words, col, g in MOODS:
            if any(re.search(rf"\b{w}", mood) for w in words):
                color = col or color
                gain = g or gain
        for frame in (sc["f0"], sc["f1"]):                       # hold, then cut
            light.color = color
            light.energy = base_energy * gain
            light.keyframe_insert("color", frame=frame)
            light.keyframe_insert("energy", frame=frame)
    return len(shots)


# --------------------------------------------------------------------------- #
# Act III retime (reuses 04's functions)
# --------------------------------------------------------------------------- #
def retime_assembly(clips):
    """Each part flies in while the narrator is talking about it."""
    act3_clips = [c for c in clips if c["act"] == 3]
    if not act3_clips:
        print("[05] Act III not in this script - assembly keeps its Stage-2 timing.")
        return False
    path = here().parent / "stage2" / "04_animate_assembly.py"
    spec = importlib.util.spec_from_file_location("anim04", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)                                 # main() not run
    start, end = act3_clips[0]["f0"], act3_clips[-1]["f1"]
    by_scene = {}
    for c in act3_clips:
        f = by_scene.setdefault(c["scene_id"].rsplit("_", 1)[0], {"f0": c["f0"], "f1": c["f1"]})
        f["f1"] = c["f1"]
    act3 = list(by_scene.values())
    mod.ACT3_START = start
    if len(act3) == 7:
        at = [(s["f0"] - 1) / FPS for s in act3]                 # absolute seconds
        length = [(s["f1"] - s["f0"] + 1) / FPS for s in act3]
        mod.F = lambda s: 1 + round(s * FPS)
        mod.TF_FIRST_S, mod.TF_MOVE_S = at[2] + 2.0, 4.0
        mod.TF_STAGGER_S = (length[2] - 8.0) / 18
        mod.CS_IN_S, mod.CS_MOVE_S = at[4] + 1.5, 13.0
        mod.PF_PAIR_START_S, mod.PF_MOVE_S = [at[5] + 2, at[5] + 9, at[5] + 16], 8.0
        mod.PLASMA_IN_S, mod.PLASMA_MOVE_S = at[6] + 2.0, 7.0
        mod.LINES_IN_S, mod.LINES_MOVE_S = at[6] + 5.0, 9.0
        floor_back = act3[6]["f0"]
    else:
        scale = (end - start + 1) / (210 * FPS)
        mod.F = lambda s: start + round(s * scale * FPS)
        floor_back = end
    mod.animate_tf_coils()
    mod.animate_solenoid()
    mod.animate_pf_coils()
    mod.animate_plasma()
    mod.animate_field_lines()
    # make room under the machine while the lower rings are apart
    root = bpy.data.objects.new("Hall_Root", None)
    bpy.data.collections[cinematic.HALL].objects.link(root)
    for ob in bpy.data.collections[cinematic.HALL].objects:
        if ob is not root:
            ob.parent = root
    for frame, z in ((start, -13.5), (floor_back, 0.0)):
        root.location.z = z
        root.keyframe_insert("location", index=2, frame=frame)
    for fc in anim_utils.action_get_channelbag_for_slot(root.animation_data.action,
                                                        root.animation_data.action_slot).fcurves:
        for kp in fc.keyframe_points:
            kp.interpolation = "CONSTANT"
    print(f"[05] Act III assembly timed to the narration, frames {start}-{end}.")
    return True


# --------------------------------------------------------------------------- #
# Exports
# --------------------------------------------------------------------------- #
def tc(frame, sep=","):
    t = max(0.0, (frame - 1) / FPS)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d}{sep}{int(round((s % 1) * 1000)) % 1000:03d}"


def subtitle_chunks(text):
    sentences = [s.strip() for s in re.split(r"(?<=[।?!])\s+", text.strip()) if s.strip()]
    chunks = []
    for s in sentences:
        words = s.split()
        while words:
            n = len(words)
            if n > SUBTITLE_MAX_WORDS:                           # split evenly, not 12 + 1
                n = math.ceil(n / math.ceil(n / SUBTITLE_MAX_WORDS))
            chunks.append(" ".join(words[:n]))
            words = words[n:]
    return chunks


def export_srt(shots, path):
    lines, idx = [], 1
    for sc in shots:
        chunks = subtitle_chunks(sc["narration_text"])
        if sc["words"]:                                          # exact: times of the spoken words
            spoken = [w for w in sc["words"] if w[0].strip()]
            n_all = sum(len(w[0]) for w in spoken)
            chars = [len(re.sub(r"[^\w\u0900-\u097F]", "", c)) for c in chunks]
            times, done, k, acc = [], 0, 0, 0
            for ch in chars:
                goal = done / max(1, sum(chars)) * n_all
                while k < len(spoken) - 1 and acc + len(spoken[k][0]) / 2 < goal:
                    acc += len(spoken[k][0])
                    k += 1
                times.append(spoken[k][1])
                done += ch
            times.append(sc["speech_frames"] / FPS)
            for c, t0, t1 in zip(chunks, times, times[1:]):
                lines += [str(idx), f"{tc(sc['f0'] + t0 * FPS)} --> {tc(sc['f0'] + max(t1, t0 + 0.5) * FPS)}", c, ""]
                idx += 1
            continue
        total = sum(len(c.split()) for c in chunks) or 1
        f = sc["f0"]
        span = sc["speech_frames"]
        for c in chunks:
            n = max(1, round(span * len(c.split()) / total))
            lines += [str(idx), f"{tc(f)} --> {tc(f + n)}", c, ""]
            idx += 1
            f += n
    path.write_text("\n".join(lines), encoding="utf-8")
    return idx - 1


def export_cue_sheet(shots, path):
    with path.open("w", newline="", encoding="utf-8-sig") as fh:  # BOM: Excel shows Hindi
        w = csv.writer(fh)
        w.writerow(["scene_id", "act", "act_title", "start_tc", "end_tc", "start_frame", "end_frame",
                    "duration_s", "camera_angle", "camera_object", "visible_components",
                    "text_overlay", "visual_mood", "audio_file", "narration_text"])
        for sc in shots:
            w.writerow([sc["scene_id"], sc["act"], sc["act_title"], tc(sc["f0"], "."), tc(sc["f1"] + 1, "."),
                        sc["f0"], sc["f1"], round((sc["f1"] - sc["f0"] + 1) / FPS, 2),
                        sc["camera_angle"], sc.get("camera_object", ""),
                        " ".join(sc["visible_components"]),
                        "YES" if "text_overlay" in sc["visible_components"] else "",
                        sc["visual_mood"], sc["audio"], sc["narration_text"]])


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main():
    args = parse_args()
    acts = load_acts(args.script)
    shots, act_ranges = build_timeline(acts, args.audio)

    edit, clips, _ = plan_renders(shots, act_ranges)
    cinematic.apply_look()
    retime_assembly(clips)                          # first: 04 clears object actions
    fx_col, ion_col, rig = build_fx_rig()
    col = reset_shots_collection()
    stage_shots = 0
    for sc in clips:
        build_camera(col, sc)
        comps = set(sc["visible_components"])
        if "particle_fx" in comps and uses_fx_stage(comps):
            animate_reaction(rig, sc["f0"], sc["f1"])
            stage_shots += 1
    key_visibility(clips, visibility_groups(fx_col, ion_col))
    baked = bake_modifiers()

    scene = bpy.context.scene
    scene.camera = bpy.data.objects[clips[0]["camera_object"]]
    scene.frame_set(1)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for sc in shots:
        sc["camera_object"] = f"SHOT_{sc['scene_id']}_1"
    n_subs = export_srt(shots, out / "subtitles_hi.srt")
    export_cue_sheet(shots, out / "cue_sheet.csv")
    (out / "edit_list.json").write_text(json.dumps(
        {"fps": FPS, "frames": edit[-1]["f1"], "render_frames": scene.frame_end,
         "acts": {str(a): {"start": r[0], "title": next(s["act_title"] for s in shots if s["act"] == a)}
                  for a, r in act_ranges.items()},
         "scenes": [{"id": s["scene_id"], "act": s["act"], "f0": s["f0"], "speech_end": s["f0"] + s["speech_frames"],
                     "audio": s["audio"], "words": s["words"]} for s in shots],
         "shots": edit}, ensure_ascii=False, indent=1), encoding="utf-8")

    n_audio = sum(1 for s in shots if s["audio"])
    total_s = edit[-1]["f1"] / FPS
    print(f"[05] Film {int(total_s // 60)}:{total_s % 60:04.1f}, {len(shots)} scenes, {len(edit)} shots, "
          f"{n_audio} voice files, {n_subs} subtitles.")
    print(f"[05] To render: {len(clips)} clips, {scene.frame_end} frames (instead of {edit[-1]['f1']}); "
          f"{baked} objects baked.")
    print(f"[05] Exports -> {out}")

    if bpy.app.background and not args.no_save and bpy.data.filepath:
        bpy.ops.wm.save_mainfile()
        print(f"[05] Saved {bpy.data.filepath}")


if __name__ == "__main__":
    main()
