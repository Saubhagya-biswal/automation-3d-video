"""
02_materials_plasma.py  -  Blender 5.3 (bpy)

Rebuilds the materials created by 01_build_tokamak.py as full node shaders
(works in both EEVEE and Cycles):

  MAT_BrushedSteel   circumferential brushed-metal streaks + anisotropy (vessel, CS bore)
  MAT_Copper         copper with winding-turn bands (CS modules)
  MAT_CoilGlow       pulsing cyan emissive bands (CS)
  MAT_Nb3Sn_Blue     superconducting niobium-tin blue, clear-coat + edge sheen (TF coils)
  MAT_PF_Coil        dark navy superconducting casing (PF coils)
  MAT_Plasma         semi-transparent edge-glow surface + volumetric emission, colour
                     cycling violet -> cyan -> white-hot, turbulent 4D noise
  MAT_FieldLine      emissive lines with light pulses travelling around the torus
  MAT_Sun            boiling solar surface

Animation is driven by simple driver expressions on `frame` (no Python
auto-run needed). The plasma exposes a Value node named "PlasmaIntensity"
(0 = invisible, 1 = full) that 04_animate_assembly.py keyframes.

Run after 01: blender -b -P 01_build_tokamak.py -P 02_materials_plasma.py
"""

import bpy

# Brightness controls (AgX + bloom compress highlights; raise for more glow)
PLASMA_SURFACE_EMISSION = 1.6
PLASMA_VOLUME_EMISSION = 0.5

# --------------------------------------------------------------------------- #
# Node helpers
# --------------------------------------------------------------------------- #
def fresh_tree(name):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    nt = mat.node_tree
    nt.nodes.clear()
    if nt.animation_data:                     # drop old drivers/keys on rebuild
        nt.animation_data_clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (900, 0)
    return mat, nt, out


def node(nt, kind, loc, label=None, **inputs):
    n = nt.nodes.new(kind)
    n.location = loc
    if label:
        n.name = n.label = label
    for key, val in inputs.items():
        n.inputs[key.replace("_", " ")].default_value = val
    return n


def math_node(nt, op, loc, a=None, b=None, clamp=False):
    n = nt.nodes.new("ShaderNodeMath")
    n.operation = op
    n.location = loc
    n.use_clamp = clamp
    if a is not None:
        n.inputs[0].default_value = a
    if b is not None:
        n.inputs[1].default_value = b
    return n


def drive_value(nt, loc, expression, label):
    """Value node whose output is driven by a simple expression of `frame`."""
    v = nt.nodes.new("ShaderNodeValue")
    v.location = loc
    v.name = v.label = label
    fc = v.outputs[0].driver_add("default_value")
    fc.driver.type = "SCRIPTED"
    fc.driver.expression = expression
    return v


def ramp(nt, loc, stops):
    r = nt.nodes.new("ShaderNodeValToRGB")
    r.location = loc
    els = r.color_ramp.elements
    while len(els) > 2:
        els.remove(els[-1])
    for i, (pos, col) in enumerate(stops):
        e = els[i] if i < 2 else els.new(pos)
        e.position = pos
        e.color = (*col, 1.0)
    return r


def L(nt, a, b):
    nt.links.new(a, b)


def mix_color(nt, loc, color_a, color_b):
    """Mix node in RGBA mode. Returns (node, factor_in, colour_out).
    The 5.x Mix node has one A/B/Result socket per data type, so pick the RGBA ones."""
    n = nt.nodes.new("ShaderNodeMix")
    n.data_type = "RGBA"
    n.location = loc
    a = next(s for s in n.inputs if s.name == "A" and s.type == "RGBA")
    b = next(s for s in n.inputs if s.name == "B" and s.type == "RGBA")
    a.default_value = (*color_a, 1.0)
    b.default_value = (*color_b, 1.0)
    result = next(s for s in n.outputs if s.type == "RGBA")
    return n, n.inputs["Factor"], result


# --------------------------------------------------------------------------- #
# Materials
# --------------------------------------------------------------------------- #
def brushed_steel():
    mat, nt, out = fresh_tree("MAT_BrushedSteel")
    tc = node(nt, "ShaderNodeTexCoord", (-1400, 0))
    sep = node(nt, "ShaderNodeSeparateXYZ", (-1200, 0))
    L(nt, tc.outputs["Object"], sep.inputs[0])
    # radius in XY plane -> streaks run around the Z axis (toroidal brushing)
    rad_vec = node(nt, "ShaderNodeCombineXYZ", (-1000, 100))
    L(nt, sep.outputs["X"], rad_vec.inputs["X"])
    L(nt, sep.outputs["Y"], rad_vec.inputs["Y"])
    length = nt.nodes.new("ShaderNodeVectorMath")
    length.operation = "LENGTH"
    length.location = (-800, 100)
    L(nt, rad_vec.outputs[0], length.inputs[0])
    coords = node(nt, "ShaderNodeCombineXYZ", (-600, 0))
    L(nt, length.outputs["Value"], coords.inputs["X"])
    L(nt, sep.outputs["Z"], coords.inputs["Y"])
    noise = node(nt, "ShaderNodeTexNoise", (-400, 0), Scale=180.0, Detail=4.0, Roughness=0.6)
    L(nt, coords.outputs[0], noise.inputs["Vector"])
    rough = node(nt, "ShaderNodeMapRange", (-150, 100), To_Min=0.16, To_Max=0.34)
    L(nt, noise.outputs["Fac"], rough.inputs["Value"])
    bump = node(nt, "ShaderNodeBump", (-150, -200), Strength=0.04, Distance=0.002)
    L(nt, noise.outputs["Fac"], bump.inputs["Height"])
    bsdf = node(nt, "ShaderNodeBsdfPrincipled", (300, 0),
                Base_Color=(0.62, 0.62, 0.64, 1.0), Metallic=1.0, Anisotropic=0.6)
    L(nt, rough.outputs["Result"], bsdf.inputs["Roughness"])
    L(nt, bump.outputs["Normal"], bsdf.inputs["Normal"])
    L(nt, bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def copper():
    mat, nt, out = fresh_tree("MAT_Copper")
    tc = node(nt, "ShaderNodeTexCoord", (-1000, 0))
    wave = node(nt, "ShaderNodeTexWave", (-750, 0), Scale=6.0, Distortion=0.0, Detail=0.0)
    wave.wave_type, wave.bands_direction = "BANDS", "Z"
    L(nt, tc.outputs["Object"], wave.inputs["Vector"])
    sharp = node(nt, "ShaderNodeMapRange", (-500, 0), From_Min=0.75, From_Max=1.0)
    L(nt, wave.outputs["Fac"], sharp.inputs["Value"])
    _, col_fac, col_out = mix_color(nt, (-250, 150), (0.955, 0.637, 0.538),
                                    (0.35, 0.16, 0.10))            # gaps between turns
    L(nt, sharp.outputs["Result"], col_fac)
    rough = node(nt, "ShaderNodeMapRange", (-250, -150), To_Min=0.22, To_Max=0.55)
    L(nt, sharp.outputs["Result"], rough.inputs["Value"])
    bsdf = node(nt, "ShaderNodeBsdfPrincipled", (300, 0), Metallic=1.0)
    L(nt, col_out, bsdf.inputs["Base Color"])
    L(nt, rough.outputs["Result"], bsdf.inputs["Roughness"])
    L(nt, bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def coil_glow():
    mat, nt, out = fresh_tree("MAT_CoilGlow")
    pulse = drive_value(nt, (-600, -100), "4 + 1.5*sin(frame*0.08)", "GlowPulse")
    em = node(nt, "ShaderNodeEmission", (300, 0), Color=(0.2, 0.8, 1.0, 1.0))
    L(nt, pulse.outputs[0], em.inputs["Strength"])
    L(nt, em.outputs[0], out.inputs["Surface"])
    return mat


def superconducting(name, base, edge, metallic, rough):
    mat, nt, out = fresh_tree(name)
    lw = node(nt, "ShaderNodeLayerWeight", (-600, 150), Blend=0.35)
    _, col_fac, col_out = mix_color(nt, (-300, 150), base, edge)
    L(nt, lw.outputs["Facing"], col_fac)
    noise = node(nt, "ShaderNodeTexNoise", (-600, -150), Scale=25.0, Detail=6.0)
    rmap = node(nt, "ShaderNodeMapRange", (-300, -150), To_Min=rough * 0.8, To_Max=rough * 1.3)
    L(nt, noise.outputs["Fac"], rmap.inputs["Value"])
    bsdf = node(nt, "ShaderNodeBsdfPrincipled", (300, 0), Metallic=metallic,
                Coat_Weight=1.0, Coat_Roughness=0.06)
    L(nt, col_out, bsdf.inputs["Base Color"])
    L(nt, rmap.outputs["Result"], bsdf.inputs["Roughness"])
    L(nt, bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def plasma():
    mat, nt, out = fresh_tree("MAT_Plasma")
    intensity = node(nt, "ShaderNodeValue", (-1400, -600), label="PlasmaIntensity")
    intensity.outputs[0].default_value = 1.0
    # Global colour cycle (period ~13 s at 24 fps) + turbulent 4D noise
    cycle = drive_value(nt, (-1400, 300), "(sin(frame*0.02)+1)*0.5", "PlasmaCycle")
    wtime = drive_value(nt, (-1400, 100), "frame/150", "PlasmaTime")
    noise = node(nt, "ShaderNodeTexNoise", (-1150, 100), Scale=0.9, Detail=8.0, Roughness=0.62)
    noise.noise_dimensions = "4D"
    L(nt, wtime.outputs[0], noise.inputs["W"])
    mix_fac = math_node(nt, "MULTIPLY_ADD", (-900, 250), b=0.75)   # cycle*0.75 + noise*0.45
    L(nt, cycle.outputs[0], mix_fac.inputs[0])
    nscale = math_node(nt, "MULTIPLY", (-900, 50), b=0.45)
    L(nt, noise.outputs["Fac"], nscale.inputs[0])
    L(nt, nscale.outputs[0], mix_fac.inputs[2])
    col = ramp(nt, (-650, 250), [
        (0.10, (0.42, 0.08, 1.00)),     # violet
        (0.55, (0.05, 0.85, 1.00)),     # cyan
        (0.95, (1.00, 0.96, 0.90)),     # white-hot
    ])
    L(nt, mix_fac.outputs[0], col.inputs["Fac"])

    # Surface: transparent centre, glowing limb (looks like a hot gas shell)
    lw = node(nt, "ShaderNodeLayerWeight", (-650, -50), Blend=0.25)
    edge = math_node(nt, "POWER", (-400, -50), b=1.6)
    L(nt, lw.outputs["Facing"], edge.inputs[0])
    edge_i = math_node(nt, "MULTIPLY", (-200, -50), clamp=True)
    L(nt, edge.outputs[0], edge_i.inputs[0])
    L(nt, intensity.outputs[0], edge_i.inputs[1])
    em_strength = math_node(nt, "MULTIPLY", (-200, -250), b=PLASMA_SURFACE_EMISSION)
    L(nt, intensity.outputs[0], em_strength.inputs[0])
    emission = node(nt, "ShaderNodeEmission", (100, 50))
    L(nt, col.outputs["Color"], emission.inputs["Color"])
    L(nt, em_strength.outputs[0], emission.inputs["Strength"])
    transparent = node(nt, "ShaderNodeBsdfTransparent", (100, 200))
    surf = node(nt, "ShaderNodeMixShader", (450, 100))
    L(nt, edge_i.outputs[0], surf.inputs["Fac"])
    L(nt, transparent.outputs[0], surf.inputs[1])
    L(nt, emission.outputs[0], surf.inputs[2])
    L(nt, surf.outputs[0], out.inputs["Surface"])

    # Volume: emissive, density modulated by the same turbulence
    dens = math_node(nt, "MULTIPLY", (-650, -450), b=0.12)
    L(nt, noise.outputs["Fac"], dens.inputs[0])
    dens_i = math_node(nt, "MULTIPLY", (-400, -450))
    L(nt, dens.outputs[0], dens_i.inputs[0])
    L(nt, intensity.outputs[0], dens_i.inputs[1])
    vol_em = math_node(nt, "MULTIPLY", (-400, -650), b=PLASMA_VOLUME_EMISSION)
    L(nt, intensity.outputs[0], vol_em.inputs[0])
    vol = node(nt, "ShaderNodeVolumePrincipled", (450, -400))
    L(nt, col.outputs["Color"], vol.inputs["Color"])
    L(nt, col.outputs["Color"], vol.inputs["Emission Color"])
    L(nt, dens_i.outputs[0], vol.inputs["Density"])
    L(nt, vol_em.outputs[0], vol.inputs["Emission Strength"])
    L(nt, vol.outputs[0], out.inputs["Volume"])

    mat.surface_render_method = "BLENDED"
    mat.use_transparency_overlap = True
    mat.volume_intersection_method = "ACCURATE"
    mat.diffuse_color = (0.4, 0.3, 1.0, 0.5)
    return mat


def field_line():
    mat, nt, out = fresh_tree("MAT_FieldLine")
    tc = node(nt, "ShaderNodeTexCoord", (-1300, 0))
    sep = node(nt, "ShaderNodeSeparateXYZ", (-1100, 0))
    L(nt, tc.outputs["Object"], sep.inputs[0])
    ang = math_node(nt, "ARCTAN2", (-900, 0))                  # toroidal angle
    L(nt, sep.outputs["Y"], ang.inputs[0])
    L(nt, sep.outputs["X"], ang.inputs[1])
    phase = drive_value(nt, (-900, -200), "frame*0.12", "FlowPhase")
    wave = math_node(nt, "MULTIPLY_ADD", (-700, 0), b=12.0)   # angle*12 - phase
    L(nt, ang.outputs[0], wave.inputs[0])
    neg = math_node(nt, "MULTIPLY", (-700, -200), b=-1.0)
    L(nt, phase.outputs[0], neg.inputs[0])
    L(nt, neg.outputs[0], wave.inputs[2])
    sin = math_node(nt, "SINE", (-500, 0))
    L(nt, wave.outputs[0], sin.inputs[0])
    norm = math_node(nt, "MULTIPLY_ADD", (-300, 0), b=0.5)    # sin*0.5 + 0.5
    norm.inputs[2].default_value = 0.5
    L(nt, sin.outputs[0], norm.inputs[0])
    sharp = math_node(nt, "POWER", (-100, 0), b=6.0)
    L(nt, norm.outputs[0], sharp.inputs[0])
    strength = math_node(nt, "MULTIPLY_ADD", (100, 0), b=8.0)   # 1.5 + 8*pulse
    strength.inputs[2].default_value = 1.5
    L(nt, sharp.outputs[0], strength.inputs[0])
    em = node(nt, "ShaderNodeEmission", (400, 0), Color=(0.45, 0.9, 1.0, 1.0))
    L(nt, strength.outputs[0], em.inputs["Strength"])
    L(nt, em.outputs[0], out.inputs["Surface"])
    return mat


def sun():
    mat, nt, out = fresh_tree("MAT_Sun")
    t = drive_value(nt, (-900, -150), "frame/200", "SunTime")
    # granulation cells (Voronoi) broken up by turbulent 4D noise
    noise = node(nt, "ShaderNodeTexNoise", (-900, 100), Scale=0.05, Detail=10.0, Roughness=0.7)
    noise.noise_dimensions = "4D"
    L(nt, t.outputs[0], noise.inputs["W"])
    vor = node(nt, "ShaderNodeTexVoronoi", (-650, 100), Scale=0.45)
    vor.voronoi_dimensions = "4D"
    vor.feature = "F1"
    L(nt, t.outputs[0], vor.inputs["W"])
    tc = node(nt, "ShaderNodeTexCoord", (-1150, 100))           # metres on the sphere
    L(nt, tc.outputs["Object"], noise.inputs["Vector"])
    L(nt, tc.outputs["Object"], vor.inputs["Vector"])
    gran = math_node(nt, "MULTIPLY_ADD", (-450, 100), b=0.6)    # dist*0.6 + noise*0.5
    L(nt, vor.outputs["Distance"], gran.inputs[0])
    nmix = math_node(nt, "MULTIPLY", (-450, -50), b=0.5)
    L(nt, noise.outputs["Fac"], nmix.inputs[0])
    L(nt, nmix.outputs[0], gran.inputs[2])
    col = ramp(nt, (-250, 100), [
        (0.30, (1.00, 0.85, 0.45)),     # bright cell centres
        (0.55, (1.00, 0.45, 0.06)),
        (0.80, (0.55, 0.10, 0.01)),     # dark intergranular lanes
    ])
    L(nt, gran.outputs[0], col.inputs["Fac"])
    # limb darkening: dimmer toward the edge of the disc
    lw = node(nt, "ShaderNodeLayerWeight", (-250, -200), Blend=0.5)
    limb = math_node(nt, "MULTIPLY_ADD", (0, -200), b=-0.9)     # 1.3 - 0.9*facing
    limb.inputs[2].default_value = 1.3
    L(nt, lw.outputs["Facing"], limb.inputs[0])
    em = node(nt, "ShaderNodeEmission", (300, 0))
    L(nt, col.outputs["Color"], em.inputs["Color"])
    L(nt, limb.outputs[0], em.inputs["Strength"])
    L(nt, em.outputs[0], out.inputs["Surface"])
    return mat


def main():
    mats = [
        brushed_steel(),
        copper(),
        coil_glow(),
        superconducting("MAT_Nb3Sn_Blue", base=(0.02, 0.09, 0.35), edge=(0.15, 0.45, 1.0),
                        metallic=0.85, rough=0.22),
        superconducting("MAT_PF_Coil", base=(0.025, 0.04, 0.10), edge=(0.12, 0.2, 0.45),
                        metallic=0.75, rough=0.30),
        plasma(),
        field_line(),
        sun(),
    ]
    print(f"[02] Built {len(mats)} node materials: " + ", ".join(m.name for m in mats))


if __name__ == "__main__":
    main()
