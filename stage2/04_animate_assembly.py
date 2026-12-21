"""
04_animate_assembly.py  -  Blender 5.3 (bpy)

Act III exploded-view assembly (frames 7921-12960, 210 s). Acts I-II show the
finished reactor; on the first frame of Act III (a camera cut) everything
jumps to the exploded layout, then slides home in narration order:

  Act III time   event
  0  - 35 s      vacuum vessel alone at the centre, coils parked far out
  35 - 93 s      18 TF coils slide in radially, one after another around the ring
  100 - 124 s    central solenoid descends into the bore
  130 - 162 s    PF coils close in pairs (+/-1.8 m, then +/-4.6 m, then +/-7.0 m)
  175 - 190 s    plasma fades in (PlasmaIntensity 0 -> 1, plasma lights ramp up)
  182 - 198 s    magnetic field lines draw themselves around the torus
  198 - 210 s    hold on the completed machine

Keys use Bezier interpolation (Blender's default), giving ease-in/ease-out
moves. Re-runnable: clears earlier keyframes on the objects it animates and
leaves the shader drivers from 02 untouched.

Run after 01-03.
"""

import math

import bpy

FPS = 24
ACT_SECONDS = [150, 180, 210, 180, 180, 180]
ACT3_START = 1 + sum(ACT_SECONDS[:2]) * FPS          # frame 7921

TF_EXPLODE_RADIAL = 14.0       # metres outward
TF_EXPLODE_UP = 3.0
TF_FIRST_S, TF_STAGGER_S, TF_MOVE_S = 35.0, 3.0, 4.0
CS_EXPLODE_UP = 22.0
CS_IN_S, CS_MOVE_S = 100.0, 24.0
PF_EXPLODE = 14.0              # extra metres away from the midplane
PF_PAIR_START_S = [130.0, 141.0, 152.0]
PF_MOVE_S = 10.0
PLASMA_IN_S, PLASMA_MOVE_S = 175.0, 15.0
LINES_IN_S, LINES_MOVE_S = 182.0, 16.0


def F(seconds):
    """Frame number for a time (seconds) inside Act III."""
    return ACT3_START + round(seconds * FPS)


def objects_in(col_name):
    col = bpy.data.collections.get(col_name)
    if col is None:
        raise RuntimeError(f"Collection '{col_name}' not found - run 01_build_tokamak.py first.")
    return sorted(col.all_objects, key=lambda o: o.name)


def key_loc(ob, frame, loc):
    ob.location = loc
    ob.keyframe_insert("location", frame=frame)


def clear_object_keys(ob):
    if ob.animation_data:
        ob.animation_data.action = None


def animate_tf_coils():
    coils = [o for o in objects_in("toroidal_field_coils") if o.name.startswith("TF_Coil")]
    for i, ob in enumerate(coils):
        clear_object_keys(ob)
        a = ob.rotation_euler.z
        home = (0.0, 0.0, 0.0)
        out = (TF_EXPLODE_RADIAL * math.cos(a), TF_EXPLODE_RADIAL * math.sin(a), TF_EXPLODE_UP)
        start = TF_FIRST_S + i * TF_STAGGER_S
        key_loc(ob, ACT3_START - 1, home)          # assembled through Acts I-II
        key_loc(ob, ACT3_START, out)               # exploded at the cut
        key_loc(ob, F(start), out)
        key_loc(ob, F(start + TF_MOVE_S), home)
    return len(coils)


def animate_solenoid():
    root = bpy.data.objects.get("CS_Root")
    if root is None:
        raise RuntimeError("CS_Root not found - run 01_build_tokamak.py first.")
    clear_object_keys(root)
    key_loc(root, ACT3_START - 1, (0, 0, 0))
    key_loc(root, ACT3_START, (0, 0, CS_EXPLODE_UP))
    key_loc(root, F(CS_IN_S), (0, 0, CS_EXPLODE_UP))
    key_loc(root, F(CS_IN_S + CS_MOVE_S), (0, 0, 0))


def animate_pf_coils():
    rings = objects_in("poloidal_field_coils")
    # pair rings by |z|, innermost pair first
    rings.sort(key=lambda o: abs(o.location.z))
    for idx, ob in enumerate(rings):
        clear_object_keys(ob)
        z = ob.get("home_z", ob.location.z)
        ob["home_z"] = z                            # survives re-runs
        out_z = z + math.copysign(PF_EXPLODE, z)
        start = PF_PAIR_START_S[min(idx // 2, len(PF_PAIR_START_S) - 1)]
        key_loc(ob, ACT3_START - 1, (0, 0, z))
        key_loc(ob, ACT3_START, (0, 0, out_z))
        key_loc(ob, F(start), (0, 0, out_z))
        key_loc(ob, F(start + PF_MOVE_S), (0, 0, z))
    return len(rings)


def animate_plasma():
    mat = bpy.data.materials.get("MAT_Plasma")
    node = mat.node_tree.nodes.get("PlasmaIntensity") if mat else None
    keys = [(ACT3_START - 1, 1.0), (ACT3_START, 0.0), (F(PLASMA_IN_S), 0.0),
            (F(PLASMA_IN_S + PLASMA_MOVE_S), 1.0)]
    if node is not None:
        ad = mat.node_tree.animation_data
        if ad and ad.action:
            ad.action = None                        # keys only; drivers live elsewhere
        sock = node.outputs[0]
        for frame, val in keys:
            sock.default_value = val
            sock.keyframe_insert("default_value", frame=frame)
    else:  # 02 not run: fall back to hiding the object
        ob = bpy.data.objects["PlasmaCore"]
        clear_object_keys(ob)
        for frame, val in keys:
            ob.hide_render = ob.hide_viewport = val < 0.5
            ob.keyframe_insert("hide_render", frame=frame)
            ob.keyframe_insert("hide_viewport", frame=frame)

    lights = [o for o in bpy.data.objects if o.name.startswith("PlasmaLight_")]
    for ob in lights:
        light = ob.data
        if light.animation_data:
            light.animation_data.action = None
        base = light.get("base_energy", light.energy)
        light["base_energy"] = base
        for frame, val in keys:
            light.energy = base * val
            light.keyframe_insert("energy", frame=frame)
        light.energy = base
    return node is not None, len(lights)


def animate_field_lines():
    lines = objects_in("magnetic_field_lines")
    for ob in lines:
        cu = ob.data
        if cu.animation_data:
            cu.animation_data.action = None
        for frame, val in ((ACT3_START - 1, 1.0), (ACT3_START, 0.0),
                           (F(LINES_IN_S), 0.0), (F(LINES_IN_S + LINES_MOVE_S), 1.0)):
            cu.bevel_factor_end = val
            cu.keyframe_insert("bevel_factor_end", frame=frame)
    return len(lines)


def main():
    n_tf = animate_tf_coils()
    animate_solenoid()
    n_pf = animate_pf_coils()
    shader_keys, n_lights = animate_plasma()
    n_lines = animate_field_lines()
    bpy.context.scene.frame_set(1)
    print(f"[04] Act III assembly keyed from frame {ACT3_START} to {F(210) - 1}: "
          f"{n_tf} TF coils, central solenoid, {n_pf} PF coils, plasma "
          f"({'shader intensity' if shader_keys else 'visibility'} + {n_lights} lights), "
          f"{n_lines} field lines.")


if __name__ == "__main__":
    main()
