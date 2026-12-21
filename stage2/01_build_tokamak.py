"""
01_build_tokamak.py  -  Blender 5.3 (bpy)
"Building a Star on Earth: Inside the Tokamak Fusion Reactor"

Builds the reactor as clean procedural geometry (no sculpting, no add-ons):
  central_solenoid      6-module stack, steel bore, emissive coil bands
  vacuum_vessel         hollow torus R=6.2 m / r=2.0 m, 0.15 m wall, 90-degree cutaway
  toroidal_field_coils  18 D-shaped coils every 20 degrees (5 inside the cutaway wedge
                        go to a child collection that is hidden from render)
  poloidal_field_coils  6 horizontal square-section rings outside the TF coils (cut too)
  plasma_core           torus R=6.2 m / r=1.6 m
  magnetic_field_lines  helical curves on nested flux surfaces (q=3 outer, q=2 inner)
  sun_sphere            emissive sphere far behind the camera side, for cosmic shots

Units: 1 Blender unit = 1 metre. Re-runnable: deletes and rebuilds only the
"TOKAMAK" collection. Collections are named exactly like the Stage-1 JSON
`visible_components` values. Basic PBR materials are assigned here;
02_materials_plasma.py upgrades the same materials to full node shaders.

Run: Scripting tab > Open > Run Script, or
     blender -b -P 01_build_tokamak.py
"""

import math

import bmesh
import bpy
from mathutils import Matrix, Vector

# --------------------------------------------------------------------------- #
# Reactor specification (metres / degrees)
# --------------------------------------------------------------------------- #
R0 = 6.2                    # major radius (vessel and plasma)
VV_MINOR = 2.0              # vacuum vessel minor radius (outer surface)
VV_WALL = 0.15              # vessel wall thickness
PLASMA_MINOR = 1.6

CS_RADIUS = 2.05            # central solenoid (ITER CS ~4.1 m diameter, ~13 m tall)
CS_HEIGHT = 13.0
CS_MODULES = 6
CS_GAP = 0.10
CS_BORE_RADIUS = 1.0

TF_COUNT = 18
TF_STEP_DEG = 360.0 / TF_COUNT      # 20 degrees
TF_ANGLE_OFFSET_DEG = 10.0          # coils sit between, not on, the cutaway edges
TF_INNER_R = 3.3                    # straight inner leg radius
TF_OUTER_R = 9.1                    # outer extent of the D
TF_HALF_HEIGHT = 6.0
TF_RADIAL_THICK = 0.55              # winding-pack thickness in the D plane
TF_TOROIDAL_WIDTH = 0.80            # width along the toroidal direction

PF_SECTION = 0.60                   # square cross-section side
PF_RINGS = [                        # (name, radius R, height z) - ITER-like layout
    ("PF1", 4.6, 7.0),
    ("PF2", 8.3, 4.6),
    ("PF3", 10.0, 1.8),
    ("PF4", 10.0, -1.8),
    ("PF5", 8.3, -4.6),
    ("PF6", 4.6, -7.0),
]

CUTAWAY_FROM_DEG = -135.0           # 90-degree wedge centred on -Y (camera side)
CUTAWAY_TO_DEG = -45.0
HIDE_TF_IN_CUTAWAY = True

FIELD_LINE_SETS = [                 # (label, flux-surface radius, safety factor q, count)
    ("outer", 1.75, 3, 8),
    ("inner", 1.10, 2, 4),
]
FIELD_LINE_THICKNESS = 0.025
FIELD_LINE_SAMPLES_PER_TURN = 240

SUN_LOCATION = Vector((0.0, -1500.0, 200.0))
SUN_RADIUS = 60.0

REMOVE_STARTUP_OBJECTS = True      # delete Blender's default Cube / Light / Camera

ROOT = "TOKAMAK"
HELPERS = "_helpers"

# --------------------------------------------------------------------------- #
# Scene / collection utilities
# --------------------------------------------------------------------------- #
def remove_collection_tree(name):
    col = bpy.data.collections.get(name)
    if col is None:
        return
    for child in list(col.children_recursive):
        for ob in list(child.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
    for ob in list(col.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for child in list(col.children_recursive):
        bpy.data.collections.remove(child)
    bpy.data.collections.remove(col)


def new_collection(name, parent):
    col = bpy.data.collections.new(name)
    parent.children.link(col)
    return col


def link(ob, col):
    col.objects.link(ob)
    return ob


def mesh_object(name, mesh, col, smooth=True, sharp_angle_deg=None):
    if smooth:
        mesh.shade_smooth()
        if sharp_angle_deg is not None and hasattr(mesh, "set_sharp_from_angle"):
            mesh.set_sharp_from_angle(angle=math.radians(sharp_angle_deg))
    ob = bpy.data.objects.new(name, mesh)
    return link(ob, col)


# --------------------------------------------------------------------------- #
# Materials (basic PBR; upgraded by 02_materials_plasma.py)
# --------------------------------------------------------------------------- #
def basic_material(name, color, metallic=0.0, roughness=0.5, emission=None,
                   emission_strength=0.0, alpha=1.0):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (-300, 0)
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Alpha"].default_value = alpha
    if emission is not None:
        bsdf.inputs["Emission Color"].default_value = (*emission, 1.0)
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    mat.diffuse_color = (*color, 1.0)            # viewport solid colour
    if alpha < 1.0:
        mat.surface_render_method = "BLENDED"
    return mat


def make_materials():
    return {
        "steel": basic_material("MAT_BrushedSteel", (0.62, 0.62, 0.64), 1.0, 0.28),
        "copper": basic_material("MAT_Copper", (0.955, 0.637, 0.538), 1.0, 0.30),
        "glow": basic_material("MAT_CoilGlow", (0.1, 0.6, 1.0), 0.0, 0.4,
                               emission=(0.2, 0.8, 1.0), emission_strength=10.0),
        "nb3sn": basic_material("MAT_Nb3Sn_Blue", (0.02, 0.09, 0.35), 0.85, 0.22),
        "pf": basic_material("MAT_PF_Coil", (0.03, 0.05, 0.12), 0.7, 0.30),
        "plasma": basic_material("MAT_Plasma", (0.4, 0.2, 1.0), 0.0, 0.5,
                                 emission=(0.5, 0.3, 1.0), emission_strength=5.0, alpha=0.35),
        "field": basic_material("MAT_FieldLine", (0.3, 0.9, 1.0), 0.0, 0.5,
                                emission=(0.4, 0.9, 1.0), emission_strength=12.0),
        "sun": basic_material("MAT_Sun", (1.0, 0.5, 0.1), 0.0, 1.0,
                              emission=(1.0, 0.55, 0.15), emission_strength=25.0),
    }


# --------------------------------------------------------------------------- #
# Geometry builders
# --------------------------------------------------------------------------- #
def torus_mesh(name, major, minor, seg_major=192, seg_minor=64, phase=0.0):
    """Exact parametric torus around the Z axis, outward-facing quads."""
    verts, faces = [], []
    for i in range(seg_major):
        u = 2.0 * math.pi * i / seg_major
        cu, su = math.cos(u), math.sin(u)
        for j in range(seg_minor):
            v = 2.0 * math.pi * j / seg_minor + phase
            rr = major + minor * math.cos(v)
            verts.append((rr * cu, rr * su, minor * math.sin(v)))
    for i in range(seg_major):
        i2 = (i + 1) % seg_major
        for j in range(seg_minor):
            j2 = (j + 1) % seg_minor
            faces.append((i * seg_minor + j, i2 * seg_minor + j,
                          i2 * seg_minor + j2, i * seg_minor + j2))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    return me


def cylinder_mesh(name, radius, depth, z_center=0.0, segments=128):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segments,
                          radius1=radius, radius2=radius, depth=depth,
                          matrix=Matrix.Translation((0.0, 0.0, z_center)))
    bm.to_mesh(me)
    bm.free()
    return me


def d_shape_outline(samples=96):
    """Closed D outline in the (R, z) plane: straight inner leg + elliptical outer arc."""
    a = TF_OUTER_R - TF_INNER_R
    b = TF_HALF_HEIGHT
    pts = []
    for k in range(samples + 1):                       # top (90 deg) -> bottom (-90 deg)
        t = math.radians(90.0 - 180.0 * k / samples)
        pts.append(Vector((TF_INNER_R + a * math.cos(t), b * math.sin(t))))
    leg_steps = 12                                     # inner leg, bottom -> top
    for k in range(1, leg_steps):
        pts.append(Vector((TF_INNER_R, -b + 2.0 * b * k / leg_steps)))
    return pts


def sweep_rect_closed(name, outline, half_n, half_y):
    """Sweep a rectangle along a closed 2D outline in the XZ plane (mitred corners)."""
    n = len(outline)
    verts, faces = [], []
    for i in range(n):
        p_prev, p, p_next = outline[i - 1], outline[i], outline[(i + 1) % n]
        t1 = (p - p_prev).normalized()
        t2 = (p_next - p).normalized()
        n1 = Vector((t1.y, -t1.x))
        n2 = Vector((t2.y, -t2.x))
        nm = (n1 + n2)
        nm = n1 if nm.length < 1e-6 else nm.normalized()
        scale = half_n / max(0.25, nm.dot(n1))         # keep wall thickness constant
        off = nm * scale
        for s_n, s_y in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            q = p + off * s_n
            verts.append((q.x, s_y * half_y, q.y))
    for i in range(n):
        i2 = (i + 1) % n
        for c in range(4):
            c2 = (c + 1) % 4
            faces.append((i * 4 + c, i2 * 4 + c, i2 * 4 + c2, i * 4 + c2))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    me.update()
    return me


def wedge_cutter(col):
    """Convex prism covering the 90-degree cutaway sector (used by Boolean modifiers)."""
    reach, half_h = 40.0, 40.0
    angles = [math.radians(a) for a in (CUTAWAY_FROM_DEG,
                                        (CUTAWAY_FROM_DEG + CUTAWAY_TO_DEG) / 2,
                                        CUTAWAY_TO_DEG)]
    ring = [(0.0, 0.0)] + [(reach * math.cos(a), reach * math.sin(a)) for a in angles]
    verts = [(x, y, -half_h) for x, y in ring] + [(x, y, half_h) for x, y in ring]
    m = len(ring)
    faces = [tuple(reversed(range(m))), tuple(range(m, 2 * m))]
    for i in range(m):
        j = (i + 1) % m
        faces.append((i, j, j + m, i + m))
    me = bpy.data.meshes.new("CutawayWedge")
    me.from_pydata(verts, [], faces)
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    ob = link(bpy.data.objects.new("CutawayWedge", me), col)
    ob.display_type = "WIRE"
    ob.hide_render = True
    ob.visible_camera = False
    return ob


def add_cutaway(ob, cutter):
    mod = ob.modifiers.new("Cutaway", "BOOLEAN")
    mod.operation = "DIFFERENCE"
    mod.object = cutter
    mod.solver = "EXACT"
    return mod


def angle_in_cutaway(deg):
    d = (deg + 180.0) % 360.0 - 180.0               # wrap to [-180, 180)
    return CUTAWAY_FROM_DEG < d < CUTAWAY_TO_DEG


# --------------------------------------------------------------------------- #
# Components
# --------------------------------------------------------------------------- #
def build_central_solenoid(col, mats):
    root = link(bpy.data.objects.new("CS_Root", None), col)
    root.empty_display_type = "PLAIN_AXES"
    root.empty_display_size = 2.0

    bore = mesh_object("CS_Bore", cylinder_mesh("CS_Bore", CS_BORE_RADIUS, CS_HEIGHT + 0.8),
                       col, sharp_angle_deg=30)
    bore.data.materials.append(mats["steel"])
    bore.parent = root

    module_h = (CS_HEIGHT - (CS_MODULES - 1) * CS_GAP) / CS_MODULES
    for k in range(CS_MODULES):
        zc = -CS_HEIGHT / 2 + module_h / 2 + k * (module_h + CS_GAP)
        mod_ob = mesh_object(f"CS_Module_{k + 1}",
                             cylinder_mesh(f"CS_Module_{k + 1}", CS_RADIUS, module_h, zc),
                             col, sharp_angle_deg=30)
        mod_ob.data.materials.append(mats["copper"])
        bev = mod_ob.modifiers.new("Bevel", "BEVEL")
        bev.width, bev.segments, bev.limit_method = 0.03, 2, "ANGLE"
        mod_ob.parent = root
        for side in (-1, 1):                         # two glowing bands per module
            band = mesh_object(f"CS_Band_{k + 1}_{'ab'[side > 0]}",
                               cylinder_mesh("CS_Band", CS_RADIUS + 0.025, 0.10,
                                             zc + side * module_h * 0.28),
                               col, sharp_angle_deg=30)
            band.data.materials.append(mats["glow"])
            band.parent = root
    return root


def build_vacuum_vessel(col, mats, cutter):
    ob = mesh_object("VacuumVessel", torus_mesh("VacuumVessel", R0, VV_MINOR), col)
    ob.data.materials.append(mats["steel"])
    sol = ob.modifiers.new("Wall", "SOLIDIFY")
    sol.thickness = VV_WALL
    sol.offset = -1.0                                # grow inward: outer radius stays 2.0 m
    sol.use_even_offset = True
    add_cutaway(ob, cutter)
    return ob


def build_tf_coils(col, col_cut, mats):
    me = sweep_rect_closed("TF_Coil", d_shape_outline(), TF_RADIAL_THICK / 2, TF_TOROIDAL_WIDTH / 2)
    me.shade_smooth()
    if hasattr(me, "set_sharp_from_angle"):
        me.set_sharp_from_angle(angle=math.radians(40))
    me.materials.append(mats["nb3sn"])
    coils = []
    for i in range(TF_COUNT):
        deg = TF_ANGLE_OFFSET_DEG + i * TF_STEP_DEG
        target = col_cut if (HIDE_TF_IN_CUTAWAY and angle_in_cutaway(deg)) else col
        ob = link(bpy.data.objects.new(f"TF_Coil_{i + 1:02d}", me), target)   # shared mesh
        ob.rotation_euler = (0.0, 0.0, math.radians(deg))
        ob["polar_angle_deg"] = deg
        bev = ob.modifiers.new("Bevel", "BEVEL")
        bev.width, bev.segments, bev.limit_method = 0.04, 2, "ANGLE"
        coils.append(ob)
    return coils


def build_pf_coils(col, mats, cutter):
    rings = []
    minor = PF_SECTION / math.sqrt(2.0)              # 4-sided torus rotated 45 deg = square section
    for name, radius, z in PF_RINGS:
        me = torus_mesh(name, radius, minor, seg_major=256, seg_minor=4, phase=math.pi / 4)
        ob = mesh_object(name, me, col, sharp_angle_deg=30)
        ob.location.z = z
        ob.data.materials.append(mats["pf"])
        bev = ob.modifiers.new("Bevel", "BEVEL")
        bev.width, bev.segments, bev.limit_method = 0.04, 2, "ANGLE"
        add_cutaway(ob, cutter)
        rings.append(ob)
    return rings


def build_plasma(col, mats):
    ob = mesh_object("PlasmaCore", torus_mesh("PlasmaCore", R0, PLASMA_MINOR, 192, 64), col)
    ob.data.materials.append(mats["plasma"])
    ob.visible_shadow = False                        # glowing gas should not cast shadows
    return ob


def build_field_lines(col, mats):
    lines = []
    for label, radius, q, count in FIELD_LINE_SETS:
        turns = q                                    # toroidal transits to close the line
        n_pts = turns * FIELD_LINE_SAMPLES_PER_TURN
        for k in range(count):
            theta0 = 2.0 * math.pi * k / count
            cu = bpy.data.curves.new(f"FieldLine_{label}_{k:02d}", "CURVE")
            cu.dimensions = "3D"
            cu.bevel_depth = FIELD_LINE_THICKNESS
            cu.bevel_resolution = 2
            cu.use_fill_caps = True
            sp = cu.splines.new("POLY")
            sp.points.add(n_pts)                     # n_pts + 1 points: last repeats first
            for p_i in range(n_pts + 1):
                phi = 2.0 * math.pi * turns * p_i / n_pts       # toroidal angle
                theta = theta0 + phi / q                         # poloidal angle (pitch 1/q)
                rr = R0 + radius * math.cos(theta)
                sp.points[p_i].co = (rr * math.cos(phi), rr * math.sin(phi),
                                     radius * math.sin(theta), 1.0)
            cu.materials.append(mats["field"])
            ob = link(bpy.data.objects.new(cu.name, cu), col)
            ob.visible_shadow = False
            lines.append(ob)
    return lines


def build_sun(col, mats):
    me = bpy.data.meshes.new("Sun")
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=96, v_segments=48, radius=SUN_RADIUS)
    bm.to_mesh(me)
    bm.free()
    ob = mesh_object("Sun", me, col)
    ob.location = SUN_LOCATION
    ob.data.materials.append(mats["sun"])
    ob.visible_shadow = False
    return ob


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main():
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0

    if REMOVE_STARTUP_OBJECTS:
        for name, kind in (("Cube", "MESH"), ("Light", "LIGHT"), ("Camera", "CAMERA")):
            ob = bpy.data.objects.get(name)
            if ob is not None and ob.type == kind:
                bpy.data.objects.remove(ob, do_unlink=True)
    remove_collection_tree(ROOT)
    bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=False, do_recursive=True)

    root = new_collection(ROOT, scene.collection)
    cols = {name: new_collection(name, root) for name in (
        "central_solenoid", "vacuum_vessel", "toroidal_field_coils",
        "poloidal_field_coils", "plasma_core", "magnetic_field_lines", "sun_sphere", HELPERS)}
    tf_cut = new_collection("toroidal_field_coils_cutaway", cols["toroidal_field_coils"])

    mats = make_materials()
    cutter = wedge_cutter(cols[HELPERS])

    build_central_solenoid(cols["central_solenoid"], mats)
    build_vacuum_vessel(cols["vacuum_vessel"], mats, cutter)
    coils = build_tf_coils(cols["toroidal_field_coils"], tf_cut, mats)
    build_pf_coils(cols["poloidal_field_coils"], mats, cutter)
    build_plasma(cols["plasma_core"], mats)
    lines = build_field_lines(cols["magnetic_field_lines"], mats)
    build_sun(cols["sun_sphere"], mats)

    # Hide helpers everywhere and the cutaway TF coils in renders.
    view_layer = bpy.context.view_layer
    def layer_col(name, lc=view_layer.layer_collection):
        if lc.name == name:
            return lc
        for child in lc.children:
            found = layer_col(name, child)
            if found:
                return found
    layer_col(HELPERS).hide_viewport = True
    cols[HELPERS].hide_render = True
    if HIDE_TF_IN_CUTAWAY:
        tf_cut.hide_render = True
        layer_col(tf_cut.name).hide_viewport = True

    hidden = len(tf_cut.objects)
    print(f"[01] Tokamak built: CS {CS_MODULES} modules, vessel R={R0} r={VV_MINOR}, "
          f"{len(coils)} TF coils ({hidden} hidden in cutaway), {len(PF_RINGS)} PF coils, "
          f"plasma r={PLASMA_MINOR}, {len(lines)} field lines, sun.")


if __name__ == "__main__":
    main()
