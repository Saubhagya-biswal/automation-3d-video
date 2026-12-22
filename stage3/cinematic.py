"""
cinematic.py - the "look" and the shot list, used by 05_build_shots_from_script.py.

  apply_look()          reactor hall (glossy floor, light rings, pillars), studio
                        reflections, magenta plasma with filaments, solar corona, grade
  plan_subshots(sc)     cuts every narration scene into ~7 s shots with different angles
"""
import math

import bmesh
import bpy
from mathutils import Vector

R0 = 6.2
SUN = Vector((0.0, -1500.0, 200.0))
FX = Vector((-2500.0, 2500.0, -2500.0))
HALL = "HALL"
FLOOR_Z = -9.3
SHOT_SECONDS = 7.5


# --------------------------------------------------------------------------- #
# Node helper
# --------------------------------------------------------------------------- #
class Tree:
    def __init__(self, nt, keep=()):
        self.nt = nt
        for n in list(nt.nodes):
            if n.name not in keep:
                nt.nodes.remove(n)

    def n(self, kind, attrs=None, **inputs):
        node = self.nt.nodes.new(kind)
        for k, v in (attrs or {}).items():
            setattr(node, k, v)
        for k, v in inputs.items():
            sock = node.inputs[int(k[1:])] if k[0] == "i" and k[1:].isdigit() else node.inputs[k.replace("_", " ")]
            if isinstance(v, bpy.types.NodeSocket):
                self.nt.links.new(v, sock)
            else:
                sock.default_value = v
        return node

    def m(self, op, a, b=0.0, c=None, clamp=False):
        kw = {"i0": a, "i1": b}
        if c is not None:
            kw["i2"] = c
        return self.n("ShaderNodeMath", {"operation": op, "use_clamp": clamp}, **kw).outputs[0]

    def drive(self, expr):
        node = self.nt.nodes.new("ShaderNodeValue")
        d = node.outputs[0].driver_add("default_value").driver
        d.type, d.expression = "SCRIPTED", expr
        return node.outputs[0]

    def ramp(self, fac, stops):
        r = self.n("ShaderNodeValToRGB", i0=fac)
        els = r.color_ramp.elements
        for i, (pos, col) in enumerate(stops):
            e = els[i] if i < 2 else els.new(pos)
            e.position, e.color = pos, (*col, 1.0)
        return r.outputs[0]


def clear_drivers(nt):
    if nt.animation_data:
        for d in list(nt.animation_data.drivers):
            nt.animation_data.drivers.remove(d)


def material(name):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    clear_drivers(mat.node_tree)
    return mat


# --------------------------------------------------------------------------- #
# Materials
# --------------------------------------------------------------------------- #
def glow_material(name, color, strength):
    mat = material(name)
    t = Tree(mat.node_tree)
    em = t.n("ShaderNodeEmission", Color=(*color, 1), Strength=strength)
    t.n("ShaderNodeOutputMaterial", Surface=em.outputs[0])
    return mat


def plasma_material():
    """Additive glow: rim + filaments streaming around the torus. Never a flat white blob."""
    mat = material("MAT_Plasma")
    nt = mat.node_tree
    t = Tree(nt, keep=("PlasmaIntensity",))
    inten = nt.nodes["PlasmaIntensity"].outputs[0]
    pos = t.n("ShaderNodeSeparateXYZ", i0=t.n("ShaderNodeTexCoord").outputs["Object"])
    x, y, z = pos.outputs
    ang = t.m("ARCTAN2", y, x)
    rho = t.m("SUBTRACT", t.m("SQRT", t.m("ADD", t.m("MULTIPLY", x, x), t.m("MULTIPLY", y, y))), R0)
    pol = t.m("ARCTAN2", z, rho)
    # coordinates that follow the helical field: fine across it, long along it
    twist = t.m("SUBTRACT", pol, t.m("MULTIPLY", ang, 1.0 / 3.0))
    flow = t.m("SUBTRACT", ang, t.drive("frame*0.018"))
    vec = t.n("ShaderNodeCombineXYZ", X=t.m("MULTIPLY", t.m("COSINE", twist), 4.0),
              Y=t.m("MULTIPLY", t.m("SINE", twist), 4.0), Z=t.m("MULTIPLY", t.m("SINE", flow), 1.1))
    time = t.drive("frame/70")
    fine = t.n("ShaderNodeTexNoise", {"noise_dimensions": "4D"}, Vector=vec.outputs[0], W=time,
               Scale=1.7, Detail=5.0, Roughness=0.6, Distortion=0.5).outputs[0]
    fil = t.m("POWER", t.m("SUBTRACT", 1.0, t.m("MULTIPLY", t.m("ABSOLUTE", t.m("SUBTRACT", fine, 0.5)), 5.5),
                           clamp=True), 3.0)
    facing = t.n("ShaderNodeLayerWeight", Blend=0.5).outputs["Facing"]
    rim = t.m("POWER", facing, 2.2)
    heat = t.m("ADD", t.m("MULTIPLY", rim, 0.45), t.m("MULTIPLY", fil, 0.65), clamp=True)
    col = t.ramp(heat, [(0.0, (0.16, 0.01, 0.55)), (0.35, (0.62, 0.03, 0.85)),
                        (0.70, (1.0, 0.07, 0.42)), (1.0, (1.0, 0.42, 0.40))])
    pulse = t.drive("1 + 0.10*sin(frame*0.09) + 0.05*sin(frame*0.23)")
    glow = t.m("ADD", t.m("ADD", t.m("MULTIPLY", rim, 0.30), t.m("MULTIPLY", fil, 0.42)), 0.018)
    em = t.n("ShaderNodeEmission", Color=col, Strength=t.m("MULTIPLY", t.m("MULTIPLY", glow, inten), pulse))
    add = t.n("ShaderNodeAddShader", i0=t.n("ShaderNodeBsdfTransparent").outputs[0], i1=em.outputs[0])
    t.n("ShaderNodeOutputMaterial", Surface=add.outputs[0])
    mat.surface_render_method = "BLENDED"
    mat.use_transparency_overlap = True


def field_line_material():
    mat = material("MAT_FieldLine")
    t = Tree(mat.node_tree)
    pos = t.n("ShaderNodeSeparateXYZ", i0=t.n("ShaderNodeTexCoord").outputs["Object"])
    ang = t.m("ARCTAN2", pos.outputs[1], pos.outputs[0])
    wave = t.m("SINE", t.m("SUBTRACT", t.m("MULTIPLY", ang, 9.0), t.drive("frame*0.11")))
    pulse = t.m("POWER", t.m("MULTIPLY_ADD", wave, 0.5, 0.5), 7.0)
    em = t.n("ShaderNodeEmission", Color=(0.05, 0.45, 1.0, 1), Strength=t.m("MULTIPLY_ADD", pulse, 5.0, 0.22))
    t.n("ShaderNodeOutputMaterial", Surface=em.outputs[0])


def sun_material():
    mat = material("MAT_Sun")
    t = Tree(mat.node_tree)
    obj = t.n("ShaderNodeTexCoord").outputs["Object"]
    time = t.drive("frame/160")
    warp = t.n("ShaderNodeTexNoise", {"noise_dimensions": "4D"}, Vector=obj, W=time, Scale=0.035, Detail=4.0)
    wv = t.n("ShaderNodeVectorMath", {"operation": "MULTIPLY_ADD"}, i0=warp.outputs[1], i1=(26, 26, 26), i2=obj)
    big = t.n("ShaderNodeTexNoise", {"noise_dimensions": "4D"}, Vector=wv.outputs[0], W=time, Scale=0.045,
              Detail=9.0, Roughness=0.62).outputs[0]
    cells = t.n("ShaderNodeTexNoise", {"noise_dimensions": "4D"}, Vector=wv.outputs[0], W=time, Scale=0.42,
                Detail=5.0, Roughness=0.7).outputs[0]
    v = t.m("ADD", t.m("MULTIPLY", big, 0.68), t.m("MULTIPLY", cells, 0.36))
    col = t.ramp(v, [(0.38, (0.10, 0.004, 0.0)), (0.49, (0.75, 0.06, 0.002)),
                     (0.59, (1.0, 0.22, 0.012)), (0.72, (1.0, 0.62, 0.20))])
    facing = t.n("ShaderNodeLayerWeight", Blend=0.5).outputs["Facing"]
    strength = t.m("ADD", t.m("MULTIPLY_ADD", t.m("POWER", v, 3.0), 3.4, 0.15), t.m("MULTIPLY", t.m("POWER", facing, 5.0), 0.8))
    em = t.n("ShaderNodeEmission", Color=col, Strength=strength)
    t.n("ShaderNodeOutputMaterial", Surface=em.outputs[0])


def corona(sun_ob):
    """Soft atmosphere: a bigger shell that is brightest at the sun's edge and fades outwards."""
    old = bpy.data.objects.get("SunCorona")
    if old:
        bpy.data.objects.remove(old, do_unlink=True)
    r_sun = max(sun_ob.dimensions) / 2
    me = bpy.data.meshes.new("SunCorona")
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=96, v_segments=48, radius=r_sun * 1.45)
    bm.to_mesh(me)
    bm.free()
    me.shade_smooth()
    mat = material("MAT_Corona")
    t = Tree(mat.node_tree)
    geo = t.n("ShaderNodeNewGeometry")
    cos = t.m("ABSOLUTE", t.n("ShaderNodeVectorMath", {"operation": "DOT_PRODUCT"},
                              i0=geo.outputs["Incoming"], i1=geo.outputs["Normal"]).outputs["Value"])
    noise = t.n("ShaderNodeTexNoise", {"noise_dimensions": "4D"}, Vector=t.n("ShaderNodeTexCoord").outputs["Object"],
                W=t.drive("frame/200"), Scale=0.03, Detail=5.0).outputs[0]
    fall = t.m("MULTIPLY", t.m("POWER", cos, 7.0), t.m("MULTIPLY_ADD", noise, 1.6, 0.1))
    # only the ring outside the disc: cos at the sun's edge is ~0.72, the centre is 1
    fall = t.m("MULTIPLY", fall, t.m("SUBTRACT", 1.0, t.m("MULTIPLY", t.m("SUBTRACT", cos, 0.74, clamp=True), 5.0), clamp=True))
    em = t.n("ShaderNodeEmission", Color=(1.0, 0.24, 0.03, 1), Strength=t.m("MULTIPLY", fall, 4.0))
    add = t.n("ShaderNodeAddShader", i0=t.n("ShaderNodeBsdfTransparent").outputs[0], i1=em.outputs[0])
    t.n("ShaderNodeOutputMaterial", Surface=add.outputs[0])
    mat.surface_render_method = "BLENDED"
    mat.use_transparency_overlap = False
    mat.use_backface_culling = True
    me.materials.append(mat)
    ob = bpy.data.objects.new("SunCorona", me)
    ob.location = SUN
    ob.visible_shadow = False
    bpy.data.collections["sun_sphere"].objects.link(ob)


# --------------------------------------------------------------------------- #
# World, hall, lights
# --------------------------------------------------------------------------- #
def world():
    """Camera sees deep space; metal reflects big invisible softboxes (cheap, and looks expensive)."""
    w = bpy.context.scene.world
    clear_drivers(w.node_tree)
    t = Tree(w.node_tree)
    gen = t.n("ShaderNodeTexCoord").outputs["Generated"]
    vor = t.n("ShaderNodeTexVoronoi", Vector=gen, Scale=260.0)
    dot = t.m("POWER", t.m("SUBTRACT", 1.0, t.m("MULTIPLY", vor.outputs["Distance"], 16.0), clamp=True), 2.0)
    pick = t.m("POWER", t.n("ShaderNodeSeparateColor", i0=vor.outputs["Color"]).outputs[0], 9.0)
    neb = t.n("ShaderNodeTexNoise", Vector=gen, Scale=2.2, Detail=6.0, Distortion=0.8).outputs[0]
    ncol = t.ramp(neb, [(0.42, (0.0015, 0.003, 0.010)), (0.62, (0.010, 0.012, 0.040)), (0.80, (0.045, 0.014, 0.07))])
    space = t.n("ShaderNodeAddShader", i0=t.n("ShaderNodeBackground", Color=ncol, Strength=1.0).outputs[0],
                i1=t.n("ShaderNodeBackground", Color=(0.85, 0.9, 1, 1), Strength=t.m("MULTIPLY", t.m("MULTIPLY", dot, pick), 5.0)).outputs[0])
    sep = t.n("ShaderNodeSeparateXYZ", i0=gen)
    az = t.m("ARCTAN2", sep.outputs[1], sep.outputs[0])
    strips = t.m("POWER", t.m("MULTIPLY_ADD", t.m("SINE", t.m("MULTIPLY", az, 5.0)), 0.5, 0.5), 14.0)
    band = t.m("SUBTRACT", 1.0, t.m("MULTIPLY", t.m("ABSOLUTE", t.m("SUBTRACT", sep.outputs[2], 0.25)), 2.2), clamp=True)
    box = t.m("ADD", t.m("MULTIPLY", t.m("MULTIPLY", strips, band), 1.5), 0.03)
    warm = t.m("MULTIPLY_ADD", t.m("SINE", az), 0.5, 0.5)
    scol = t.ramp(warm, [(0.25, (1.0, 0.62, 0.38)), (0.75, (0.30, 0.58, 1.0))])
    studio = t.n("ShaderNodeBackground", Color=scol, Strength=box)
    mix = t.n("ShaderNodeMixShader", i0=t.n("ShaderNodeLightPath").outputs["Is Camera Ray"],
              i1=studio.outputs[0], i2=space.outputs[0])
    t.n("ShaderNodeOutputWorld", Surface=mix.outputs[0])


def ring_mesh(name, r, width, z, seg=160):
    me = bpy.data.meshes.new(name)
    vs, fs = [], []
    for k in range(seg):
        a = 2 * math.pi * k / seg
        for rr in (r - width / 2, r + width / 2):
            vs.append((rr * math.cos(a), rr * math.sin(a), z))
    for k in range(seg):
        a, b = 2 * k, 2 * ((k + 1) % seg)
        fs.append((a, a + 1, b + 1, b))
    me.from_pydata(vs, [], fs)
    return me


def box_mesh(name, sx, sy, sz):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(sx, sy, sz), verts=bm.verts)
    bm.to_mesh(me)
    bm.free()
    return me


def hall():
    col = bpy.data.collections.get(HALL)
    if col:
        for ob in list(col.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
    else:
        col = bpy.data.collections.new(HALL)
        bpy.context.scene.collection.children.link(col)

    def add(name, me, mat, loc=(0, 0, 0), rot=0.0):
        if not me.materials:
            me.materials.append(mat)
        ob = bpy.data.objects.new(name, me)
        ob.location, ob.rotation_euler = loc, (0, 0, rot)
        col.objects.link(ob)
        return ob

    floor = material("MAT_Floor")
    t = Tree(floor.node_tree)
    obj = t.n("ShaderNodeTexCoord").outputs["Object"]
    pos = t.n("ShaderNodeSeparateXYZ", i0=obj)
    rad = t.m("SQRT", t.m("ADD", t.m("MULTIPLY", pos.outputs[0], pos.outputs[0]), t.m("MULTIPLY", pos.outputs[1], pos.outputs[1])))
    seam_r = t.m("GREATER_THAN", t.m("FRACT", t.m("DIVIDE", rad, 4.0)), 0.985)
    ang = t.m("ARCTAN2", pos.outputs[1], pos.outputs[0])
    seam_a = t.m("GREATER_THAN", t.m("FRACT", t.m("MULTIPLY", ang, 36 / (2 * math.pi))), 0.988)
    seam = t.m("MAXIMUM", seam_r, seam_a)
    grime = t.n("ShaderNodeTexNoise", Vector=obj, Scale=0.35, Detail=6.0).outputs[0]
    bsdf = t.n("ShaderNodeBsdfPrincipled", Base_Color=(0.018, 0.021, 0.030, 1), Metallic=0.55,
               Roughness=t.m("ADD", t.m("MULTIPLY_ADD", grime, 0.30, 0.12), t.m("MULTIPLY", seam, 0.4)))
    t.n("ShaderNodeOutputMaterial", Surface=bsdf.outputs[0])

    me = bpy.data.meshes.new("Floor")
    bm = bmesh.new()
    bmesh.ops.create_circle(bm, cap_ends=True, segments=128, radius=78)
    bm.to_mesh(me)
    bm.free()
    add("Hall_Floor", me, floor, (0, 0, FLOOR_Z))

    cyan = glow_material("MAT_HallCyan", (0.08, 0.50, 1.0), 5.0)
    amber = glow_material("MAT_HallAmber", (1.0, 0.33, 0.06), 6.0)
    for k, (r, w, m) in enumerate(((12.5, 0.10, cyan), (17.0, 0.05, cyan), (26.0, 0.14, amber), (44.0, 0.10, cyan))):
        add(f"Hall_Ring_{k}", ring_mesh(f"HallRing{k}", r, w, FLOOR_Z + 0.02), m)

    dark = material("MAT_Pillar")
    t = Tree(dark.node_tree)
    t.n("ShaderNodeOutputMaterial", Surface=t.n("ShaderNodeBsdfPrincipled", Base_Color=(0.03, 0.035, 0.05, 1),
                                                Metallic=0.8, Roughness=0.38).outputs[0])
    pillar, strip_c, strip_a = box_mesh("Pillar", 2.6, 3.4, 60), box_mesh("StripC", 0.12, 0.22, 44), box_mesh("StripA", 0.12, 0.22, 10)
    beam = ring_mesh("Beam", 66, 3.0, 0)
    for k in range(28):
        a = 2 * math.pi * k / 28
        c, s = math.cos(a), math.sin(a)
        add(f"Hall_Pillar_{k}", pillar, dark, (66 * c, 66 * s, FLOOR_Z + 30), a)
        add(f"Hall_Strip_{k}", strip_a if k % 4 == 0 else strip_c, amber if k % 4 == 0 else cyan,
            (64.6 * c, 64.6 * s, FLOOR_Z + (8 if k % 4 == 0 else 24)), a)
    for k, z in enumerate((14, 30)):
        add(f"Hall_Beam_{k}", beam, dark, (0, 0, FLOOR_Z + z))
        add(f"Hall_BeamGlow_{k}", ring_mesh(f"BeamGlow{k}", 64.4, 0.12, FLOOR_Z + z - 0.05), amber if k else cyan)
    return col


def lights():
    def setl(name, energy, color):
        ob = bpy.data.objects.get(name)
        if ob:
            ob.data.energy, ob.data.color = energy, color
            ob.data["base_energy"] = energy
    setl("Key", 17000, (1.0, 0.80, 0.60))
    setl("Fill", 4500, (0.35, 0.55, 1.0))
    setl("Rim", 25000, (0.42, 0.65, 1.0))
    setl("Top", 1300, (0.8, 0.9, 1.0))
    for name in ("Fill", "Rim", "Top"):                  # one shadow light is enough, and much faster
        if name in bpy.data.objects:
            bpy.data.objects[name].data.use_shadow = False
    for ob in bpy.data.objects:
        if ob.name.startswith("PlasmaLight_"):
            if ob.data.animation_data:
                ob.data.animation_data.action = None
            ob.data.energy, ob.data.color = 420, (1.0, 0.12, 0.60)
            ob.data["base_energy"] = 420.0
            ob.data.specular_factor = 0.3


def render_settings():
    sc = bpy.context.scene
    ee = sc.eevee
    ee.use_raytracing = True
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - High Contrast"
    sc.view_settings.exposure = 0.0
    ng = sc.compositing_node_group
    if ng:
        for n in ng.nodes:
            if n.bl_idname == "CompositorNodeGlare":
                n.inputs["Threshold"].default_value = 1.0
                n.inputs["Strength"].default_value = 0.35
                n.inputs["Size"].default_value = 0.65


def apply_look():
    plasma_material()
    field_line_material()
    sun_material()
    corona(next(o for o in bpy.data.collections["sun_sphere"].objects if o.name != "SunCorona"))
    world()
    hall()
    lights()
    render_settings()


# --------------------------------------------------------------------------- #
# Camera moves: name -> (path points, target start, target end, lens, f-stop[, subject])
# --------------------------------------------------------------------------- #
def P(r, az, z):
    a = math.radians(az)
    return Vector((r * math.cos(a), r * math.sin(a), z))


def arc(r, a0, a1, z0, z1, n=5):
    return [P(r, a0 + (a1 - a0) * k / (n - 1), z0 + (z1 - z0) * k / (n - 1)) for k in range(n)]


O = Vector((0, 0, 0))
MOVES = {
    # whole machine
    "orbit_l": (arc(27, -128, -104, 7, 5), O, O, 32, 8),
    "orbit_r": (arc(26, -48, -72, 3, 6), O, O, 32, 8),
    "orbit_back": (arc(27, 60, 88, 9, 7), O, O, 32, 8),
    "push": ([P(38, -96, 5), P(29, -92, 4), P(21, -90, 3)], O, Vector((0, -2, 0)), 34, 8),
    "pull": ([P(16, -80, 2), P(25, -84, 6), P(36, -90, 11)], Vector((0, -3, 0)), O, 32, 8),
    "crane": ([P(24, -112, -7.8), P(25, -104, 2), P(27, -96, 15)], Vector((0, 0, 1)), O, 28, 8),
    "hero": ([P(18, -108, -8.4), P(17, -96, -8.0), P(16.5, -86, -7.6)], Vector((0, 0, 3)), Vector((0, 0, 4)), 22, 8),
    "hero_r": ([P(19, -40, -8.3), P(18, -54, -8.0), P(17.5, -66, -7.4)], Vector((0, 0, 3)), Vector((0, 0, 3)), 22, 8),
    "top": ([Vector((4, -10, 40)), Vector((0, -7, 36)), Vector((-4, -5, 32))], O, O, 32, 8),
    "dive": ([Vector((3, -16, 34)), Vector((2, -15, 20)), Vector((1, -13, 7))], O, Vector((0, -4, 0)), 30, 5.6),
    "hall": ([P(52, -118, -4), P(50, -108, -1), P(48, -98, 3)], Vector((0, 0, 3)), Vector((0, 0, 2)), 28, 11),
    # plasma and interior
    "enter": ([P(19, -112, 4), P(14.5, -104, 2.4), P(10.8, -98, 1.0)], O, P(R0, -60, 0), 26, 4),
    "enter_r": ([P(18, -66, 3), P(14, -74, 1.6), P(10.8, -82, 0.6)], O, P(R0, -122, 0), 26, 4),
    "limb": ([Vector((5.2, -12.6, 4.6)), Vector((2.6, -11.6, 3.4))], Vector((-1, -6.4, 0.8)), Vector((-2.6, -6.0, 0.6)), 35, 4),
    "limb_r": ([Vector((-5.6, -12.2, 3.6)), Vector((-3.0, -11.4, 2.6))], Vector((1.2, -6.4, 0.4)), Vector((3.0, -5.8, 0.4)), 35, 4),
    "skim": ([P(11.0, -128, 2.6), P(10.4, -104, 2.2), P(10.6, -80, 2.4)], P(R0, -98, 0.6), P(R0, -44, 0.4), 28, 4),
    "fly": (arc(R0, -40, 28, 0.15, -0.15, 7), P(R0, -12, 0.05), P(R0, 56, -0.05), 18, 8),
    "fly_b": (arc(R0, 110, 178, -0.2, 0.2, 7), P(R0, 138, 0), P(R0, 206, 0), 18, 8),
    "core_low": ([Vector((-2.5, -13.5, -5.2)), Vector((0.5, -12.6, -3.6))], Vector((0, -5.6, 0)), Vector((0.6, -5.6, 0.4)), 28, 4),
    # parts
    "cs_rise": ([Vector((2.6, -10.5, -5.0)), Vector((2.0, -10.0, 0.5)), Vector((1.4, -9.5, 5.5))],
                Vector((0, -1.5, -3.5)), Vector((0, -1.5, 5.0)), 40, 4, "CS_Root"),
    "cs_macro": ([Vector((-2.4, -7.2, 4.8)), Vector((-1.0, -6.6, 3.8))], Vector((0, -2, 3.6)), Vector((0.2, -2, 2.6)), 50, 2.8, "CS_Root"),
    "tf_macro": ([P(9.1, 210, 0) + Vector((-4.5, -7.5, 3.5)), P(9.1, 210, 0) + Vector((-2.8, -6.2, 2.0))],
                 P(9.1, 210, 1.5), P(9.1, 210, 0.6), 35, 4, "TF_Coil_11"),
    "tf_row": (arc(15.5, 150, 186, -2, 1), P(8, 176, 1), P(8, 212, 0), 30, 4),
    "tf_under": (arc(13.5, 20, 48, -6.5, -4.5), P(6, 44, 2), P(6, 72, 2), 24, 5.6),
    "pf_macro": ([P(15.0, -58, 4.6), P(13.4, -50, 3.0)], P(10, -40, 1.8), P(10, -38, 1.8), 40, 4, "PF3"),
    "pf_sweep": (arc(16.5, 200, 232, 6.5, 4.0), P(9, 214, 2), P(9, 246, 1), 30, 5.6),
    "ex_wide": ([P(50, -138, 14), P(47, -122, 11), P(45, -106, 9)], Vector((0, 0, 7)), Vector((0, 0, 6)), 26, 11),
    "ex_low": ([P(40, -62, -7.5), P(38, -74, -6.5), P(36, -86, -5)], Vector((0, 0, 8)), Vector((0, 0, 6)), 24, 11),
    "ex_top": ([Vector((10, -30, 46)), Vector((0, -28, 42)), Vector((-10, -24, 38))], Vector((0, 0, 2)), O, 28, 11),
    "vessel": ([P(20, -124, 6), P(16, -110, 4), P(13, -98, 2.4)], O, P(R0, -70, 0), 30, 5.6),
}
S = lambda x, y, z: SUN + Vector((x, y, z))
MOVES.update({
    "sun_wide": ([S(-110, 330, 40), S(-60, 300, 25), S(0, 280, 15)], S(0, 0, 0), S(0, 0, 0), 40, 16),
    "sun_limb": ([S(40, 78, 74), S(12, 80, 72), S(-16, 80, 70)], S(-30, -10, 48), S(-62, -10, 44), 28, 16),
    "sun_close": ([S(-90, 150, -20), S(-60, 128, -8)], S(26, 0, 18), S(34, 0, 14), 35, 16),
    "sun_rise": ([S(20, 420, -30), S(10, 380, 10), S(0, 340, 40)], S(70, 0, 40), S(40, 0, 10), 35, 16),
    "fx_a": ([FX + P(7.2, -112, 1.8), FX + P(6.2, -96, 1.1), FX + P(5.4, -84, 0.7)], FX, FX, 32, 4),
    "fx_b": ([FX + P(6.6, -52, -1.8), FX + P(6.0, -66, -1.1), FX + P(5.4, -78, -0.5)], FX, FX, 30, 4),
    "fx_c": ([FX + P(9.0, -90, 5), FX + P(7.4, -94, 3.6), FX + P(6.0, -100, 2.2)], FX, FX, 32, 4),
})

# Four or five shots per narration scene, chosen to match what is being said.
SHOTLIST = {
    "A1_S01": "sun_rise sun_limb sun_close sun_wide",
    "A1_S02": "sun_wide sun_limb fx_a push",
    "A1_S03": "hall fx_b orbit_r limb",
    "A1_S04": "hero crane tf_row top",
    "A1_S05": "enter fly limb_r pull",
    "A2_S01": "fx_a fx_b fx_c fx_a",
    "A2_S02": "fx_c fx_b sun_close enter_r",
    "A2_S03": "limb fly_b core_low skim",
    "A2_S04": "enter_r orbit_l limb hero_r",
    "A2_S05": "push limb_r skim fly",
    "A2_S06": "top tf_under fly_b orbit_back",
    "A3_S01": "ex_wide ex_low ex_top ex_wide",
    "A3_S02": "vessel ex_top enter ex_low",
    "A3_S03": "ex_wide tf_macro ex_top hero",
    "A3_S04": "tf_macro tf_row tf_under orbit_l",
    "A3_S05": "ex_low cs_rise cs_macro push",
    "A3_S06": "ex_wide pf_macro pf_sweep top",
    "A3_S07": "hall enter crane limb",
    "A4_S01": "skim fly limb top",
    "A4_S02": "enter_r dive core_low orbit_r",
    "A4_S03": "cs_rise skim fly_b limb_r",
    "A4_S04": "limb fly core_low enter",
    "A4_S05": "pf_macro orbit_l skim pf_sweep",
    "A4_S06": "hall dive limb_r pull",
    "A5_S01": "cs_macro cs_rise enter fly",
    "A5_S02": "hero skim limb core_low",
    "A5_S03": "fly_b limb_r tf_under skim",
    "A5_S04": "push enter_r fly orbit_back",
    "A5_S05": "hall crane tf_row limb",
    "A5_S06": "fx_c limb fly pull",
    "A6_S01": "fx_b core_low vessel orbit_r",
    "A6_S02": "enter fx_a skim dive",
    "A6_S03": "top tf_under vessel pf_sweep",
    "A6_S04": "hall orbit_l hero_r top",
    "A6_S05": "crane fly_b limb hero",
    "A6_S06": "sun_rise enter hall sun_wide",
}
DEFAULT = {"cosmic_wide": "sun_rise sun_limb sun_close sun_wide", "macro_closeup": "limb skim cs_macro limb_r",
           "exploded_view": "ex_wide ex_low ex_top", "top_down": "top dive orbit_back", "low_hero": "hero crane hero_r",
           "tracking_field_line": "skim fly limb", "cutaway_interior": "enter limb fly_b"}


def plan_subshots(sc):
    names = SHOTLIST.get(sc["scene_id"], DEFAULT.get(sc["camera_angle"], "push orbit_l enter pull")).split()
    total = sc["f1"] - sc["f0"] + 1
    names = names[:max(1, min(len(names), round(total / 24 / 5)))]
    subs = []
    for k, name in enumerate(names):
        f0 = sc["f0"] + round(total * k / len(names))
        f1 = sc["f0"] + round(total * (k + 1) / len(names)) - 1
        if name.startswith("sun_"):
            comps = {"sun_sphere"}
        elif name.startswith("fx_"):
            comps = {"particle_fx"}
        else:
            comps = {"central_solenoid", "vacuum_vessel", "toroidal_field_coils", "poloidal_field_coils",
                     "plasma_core", "magnetic_field_lines", "hall"}
            if sc["act"] != 3 and (name.startswith(("limb", "skim", "enter", "core")) or "particle_fx" in sc["visible_components"]):
                comps.add("particle_fx")
        subs.append({**sc, "scene_id": f"{sc['scene_id']}_{k + 1}", "f0": f0, "f1": f1, "move": name,
                     "visible_components": sorted(comps)})
    return subs
