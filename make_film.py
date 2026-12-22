"""
make_film.py - makes the whole documentary with one command.

    python make_film.py              the full film (stop with Ctrl+C, run again to continue)
    python make_film.py --test       a 20-second sample, to check that everything works
    python make_film.py --status     how far the render is

Steps: Hindi voice-over -> 3D scenes -> titles -> music -> render -> FINAL_VIDEO.mp4
Finished steps and finished frames are never done twice.
"""
import argparse
import ctypes
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BLENDER = Path(r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe")
SCRIPT = ROOT / "stage1" / "documentary_script.json"
VOICE = ROOT / "voiceover"
OUT3 = ROOT / "stage3" / "stage3_output"
BASE = ROOT / "stage2" / "tokamak_documentary.blend"
FILM = ROOT / "stage3" / "film.blend"
RENDERS = ROOT / "stage2" / "renders"


def run(title, cmd, show):
    """Run a step; print only the lines a person needs."""
    print(f"\n== {title}", flush=True)
    log = ROOT / "stage3" / "make_film.log"
    keep = []
    with log.open("a", encoding="utf-8") as fh, subprocess.Popen(
            [str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace", cwd=ROOT) as proc:
        for line in proc.stdout:
            fh.write(line)
            keep = (keep + [line.rstrip()])[-25:]
            if line.startswith(show):
                print("  " + line.rstrip(), flush=True)
        code = proc.wait()
    if code or any(k.startswith("Traceback") for k in keep):
        print("\n".join(keep))
        sys.exit(f"\nThis step failed: {title}. Nothing is lost. Send the lines above to Claude.")


def blender(script, *args, blend=None):
    head = [BLENDER, "-b"] + ([blend] if blend else ["--factory-startup"])
    return head + ["--python-exit-code", "1", "-P", ROOT / script, "--", *args]


def fingerprint(quality):
    h = hashlib.md5(quality.encode())
    for p in (ROOT / "stage3" / "cinematic.py", ROOT / "stage3" / "05_build_shots_from_script.py",
              SCRIPT, VOICE / "timings.json", ROOT / "stage4" / "render_setup.py"):
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:8]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--quality", choices=("film", "film1080"), default="film")
    args = ap.parse_args()
    if not BLENDER.exists():
        sys.exit(f"Blender 5.3 not found at {BLENDER}")
    if not SCRIPT.exists():
        sys.exit("No script yet. Run: python stage1/generate_script.py")
    if args.status:
        edit = OUT3 / "edit_list.json"
        if not edit.exists() or not (VOICE / "timings.json").exists():
            sys.exit("Nothing has been started yet.")
        need = json.loads(edit.read_text(encoding="utf-8"))["render_frames"]
        have = sum(1 for p in (RENDERS / f"{args.quality}_{fingerprint(args.quality)}").glob("*.png") if p.stat().st_size)
        print(f"{have} of {need} frames rendered ({100 * have // need}%)")
        return

    # keep Windows awake while this runs (the screen may still turn off)
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
    t0 = time.time()
    py = [sys.executable, "-X", "utf8"]
    run("1/6 Hindi voice-over", py + [ROOT / "stage1" / "make_voiceover.py"], ("Voice-over", "  A", "Some"))

    tag = fingerprint(args.quality)
    frames = RENDERS / f"{args.quality}_{tag}"
    stamp = ROOT / "stage3" / "film.stamp"
    edit = OUT3 / "edit_list.json"
    if FILM.exists() and edit.exists() and stamp.exists() and stamp.read_text() == tag:
        print("\n== 2/6 3D scenes\n  already built")
    else:
        if not BASE.exists():
            run("2/6 3D reactor", [BLENDER, "-b", "-P", ROOT / "stage2" / "run_all.py"], ("Saved",))
        shutil.copy2(BASE, FILM)
        run("2/6 3D scenes", blender("stage3/05_build_shots_from_script.py", "--script", SCRIPT, "--audio", VOICE,
                                     blend=FILM), ("[05] Film", "[05] To render"))
        stamp.write_text(tag)
    info = json.loads(edit.read_text(encoding="utf-8"))
    titles = RENDERS / "titles"
    run("3/6 Hindi titles", py + [ROOT / "stage4" / "make_titles.py", "--edit", edit, "--out", titles], ("[titles]",))
    sound = RENDERS / "soundtrack.wav"
    newest = max(edit.stat().st_mtime, (ROOT / "stage4" / "make_soundtrack.py").stat().st_mtime)
    if sound.exists() and sound.stat().st_mtime > newest:
        print("\n== 4/6 Music and sound mix\n  already done")
    else:
        part = sound.with_name("soundtrack_part.wav")
        run("4/6 Music and sound mix (a few minutes)",
            blender("stage4/make_soundtrack.py", "--edit", edit, "--out", part), ("[sound]",))
        part.replace(sound)

    render = py + [ROOT / "stage4" / "06_render_batch.py", "--blend", FILM, "--quality", args.quality, "--out", frames]
    film_args = ["--edit", edit, "--frames", frames, "--titles", titles / "titles.json", "--sound", sound]
    if args.test:
        # the plasma ignition: from 2 s before scene A3_S07, for 20 s
        a = next(s["f0"] for s in info["scenes"] if s["id"] == "A3_S07") - 48
        b = a + 20 * info["fps"] - 1
        need = [(sh["src"] + max(a, sh["f0"]) - sh["f0"], sh["src"] + min(b, sh["f1"]) - sh["f0"])
                for sh in info["shots"] if sh["f1"] >= a and sh["f0"] <= b]
        whole = [(sh["src"], sh["src"] + sh["f1"] - sh["f0"]) for sh in info["shots"] if sh["f1"] >= a and sh["f0"] <= b]
        print("\n== 5/6 Rendering the 20-second sample", flush=True)
        for r in ([(min(n[0] for n in need), max(n[1] for n in need))] if whole else []):
            if subprocess.call([str(c) for c in render + ["--range", r[0], r[1]]], cwd=ROOT):
                sys.exit("The render stopped. Run the same command again to continue.")
        out, extra = ROOT / "TEST_VIDEO.mp4", ["--range", str(a), str(b)]
    else:
        print(f"\n== 5/6 Rendering {info['render_frames']} frames. Stop with Ctrl+C; run again to continue.", flush=True)
        if shutil.disk_usage(ROOT).free < 30e9:
            sys.exit("Less than 30 GB free on this drive. Please free some space first.")
        if subprocess.call([str(c) for c in render], cwd=ROOT):
            sys.exit("The render stopped. Run the same command again to continue.")
        out, extra = ROOT / "FINAL_VIDEO.mp4", []
    run("6/6 Editing the video" + ("" if args.test else " (this takes a while, up to an hour)"),
        blender("stage4/08_edit_film.py", *film_args, "--out", out, *extra), ("[edit]",))
    if not args.test:
        shutil.copy2(OUT3 / "subtitles_hi.srt", ROOT / "FINAL_SUBTITLES_HINDI.srt")
    print(f"\nDONE in {(time.time() - t0) / 3600:.1f} hours: {out}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped. Run the same command again to continue.")
