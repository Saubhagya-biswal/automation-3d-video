"""
run_all.py - runs the four Stage-2 modules in order and saves the scene.

Command line (no UI):
    blender -b -P run_all.py
    -> builds everything and saves tokamak_documentary.blend next to this file

Inside Blender: Scripting tab > Open run_all.py > Run Script
    (builds into the open file; save it yourself)
"""

import runpy
import sys
from pathlib import Path

import bpy

MODULES = [
    "01_build_tokamak.py",
    "02_materials_plasma.py",
    "03_camera_and_lighting.py",
    "04_animate_assembly.py",
]


def script_dir():
    candidates = []
    try:
        candidates.append(Path(__file__).resolve().parent)
    except NameError:
        pass
    for text in bpy.data.texts:                      # run from the Text Editor
        if text.filepath and Path(bpy.path.abspath(text.filepath)).name == "run_all.py":
            candidates.append(Path(bpy.path.abspath(text.filepath)).parent)
    for c in candidates:
        if (c / MODULES[0]).exists():
            return c
    sys.exit("run_all.py: cannot find the module scripts next to run_all.py")


def main():
    here = script_dir()
    for name in MODULES:
        print(f"=== {name} ===")
        runpy.run_path(str(here / name), run_name="__main__")
    if bpy.app.background:
        out = here / "tokamak_documentary.blend"
        bpy.ops.wm.save_as_mainfile(filepath=str(out))
        print(f"Saved {out}")


main()
