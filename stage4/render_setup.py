"""
render_setup.py - runs INSIDE Blender, launched by 06_render_batch.py.
Applies a quality preset and crash-safe output settings before Blender's own
-s/-e/-j/-a flags render the frames. Not meant to be run by hand.

    blender -b file.blend -P render_setup.py -s 1 -e 500 -a -- --out DIR --quality final
"""

import argparse
import sys

import bpy

QUALITY = {
    #            resolution %  EEVEE samples  Cycles samples  fixed size (None = scene size)
    "film":     (100,          10,            64,             (1600, 800)),   # wide 2:1 picture, one night
    "film1080": (100,          16,            64,             (1920, 960)),   # sharper, about twice as long
    "final":    (100,          64,            256,            None),
    "fast":     (100,          16,            64,             None),          # 1080p, fewer samples
    "hd720":    (100,          32,            128,            (1280, 720)),   # 720p HD
    "preview":  (50,           16,            64,             None),
    "animatic": (30,           8,             16,             None),
}


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--quality", choices=QUALITY, default="final")
    args = ap.parse_args(argv)

    scene = bpy.context.scene
    r = scene.render
    pct, ee_samples, cy_samples, size = QUALITY[args.quality]
    if size:
        r.resolution_x, r.resolution_y = size
    r.resolution_percentage = pct
    scene.eevee.taa_render_samples = ee_samples
    if r.engine == "CYCLES":
        scene.cycles.samples = cy_samples

    r.use_sequencer = False            # render the 3D scene, not the VO strips in the VSE
    r.image_settings.media_type = "IMAGE"
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGB"
    r.image_settings.color_depth = "8"
    r.image_settings.compression = 15
    r.filepath = args.out.rstrip("/\\") + "/#####"
    r.use_file_extension = True
    r.use_overwrite = False            # resume: frames already on disk are skipped
    r.use_placeholder = True           # claim a frame before rendering it
    print(f"[render_setup] quality={args.quality} {r.resolution_x * pct // 100}x"
          f"{r.resolution_y * pct // 100} samples={ee_samples} engine={r.engine} -> {r.filepath}")


main()
