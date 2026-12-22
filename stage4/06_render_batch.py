"""
06_render_batch.py - STAGE 4: resumable batch renderer (plain Python 3, no extra packages)

Drives Blender in the background to render the documentary as a PNG sequence.
Safe to stop at any time (Ctrl+C, crash, power cut): run the same command again
and it continues where it left off. Half-written frames are detected and redone.

Examples (PowerShell, from the stage4 folder):
  python 06_render_batch.py --benchmark                  # time real frames, estimate the full render
  python 06_render_batch.py --quality animatic           # fast low-res every-6th-frame pass, check timing
  python 06_render_batch.py --act 1                      # final quality, Act I only
  python 06_render_batch.py --scene A3_S02 A3_S03        # just these scenes
  python 06_render_batch.py --range 7164 7400            # explicit frames
  python 06_render_batch.py                              # everything, final quality

Output: <blend folder>/renders/<quality>/00001.png ... and render_log.txt there.
Then run 07_assemble_video.py to make the MP4.
"""

import argparse
import json
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_BLENDER = r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"
DEFAULT_BLEND = HERE.parent / "stage2" / "tokamak_documentary.blend"
DEFAULT_STEP = {"film": 1, "film1080": 1, "final": 1, "fast": 1, "hd720": 1, "preview": 1, "animatic": 6}
SIZES = {"film": "1600x800, 10 samples", "film1080": "1920x960, 16 samples", "final": "1920x1080, 64 samples", "fast": "1920x1080, 16 samples",
         "hd720": "1280x720, 32 samples", "preview": "960x540, 16 samples",
         "animatic": "576x324, 8 samples"}

TIMELINE_EXPR = (
    "import bpy, json; s = bpy.context.scene; "
    "print('TIMELINE_JSON:' + json.dumps({'start': s.frame_start, 'end': s.frame_end, 'fps': s.render.fps, "
    "'engine': s.render.engine, 'res': [s.render.resolution_x, s.render.resolution_y], "
    "'markers': sorted([(m.frame, m.name) for m in s.timeline_markers])}))"
)


# --------------------------------------------------------------------------- #
# Timeline
# --------------------------------------------------------------------------- #
def query_timeline(blender, blend):
    out = subprocess.run([blender, "-b", str(blend), "--python-expr", TIMELINE_EXPR],
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in out.stdout.splitlines():
        if line.startswith("TIMELINE_JSON:"):
            return json.loads(line[len("TIMELINE_JSON:"):])
    sys.exit("Could not read the timeline from the .blend:\n" + out.stdout[-2000:] + out.stderr[-2000:])


def shot_table(tl):
    """[(name, act, f0, f1)] from SHOT_ markers (Stage 3) or CAM_ markers (Stage 2)."""
    marks = [(f, n) for f, n in tl["markers"] if n.startswith("SHOT_")] or \
            [(f, n) for f, n in tl["markers"] if n.startswith("CAM_")]
    shots = []
    for i, (f, name) in enumerate(marks):
        f1 = marks[i + 1][0] - 1 if i + 1 < len(marks) else tl["end"]
        m = re.search(r"A(\d+)_", name)
        shots.append((name.replace("SHOT_", ""), int(m.group(1)) if m else 0, f, f1))
    return shots


def merge(ranges):
    out = []
    for a, b in sorted(ranges):
        if out and a <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def select_ranges(args, tl):
    shots = shot_table(tl)
    if args.range:
        return [tuple(args.range)]
    if args.scene:
        wanted = set(args.scene)
        sel = [(f0, f1) for n, _, f0, f1 in shots if n in wanted or n.rsplit("_", 1)[0] in wanted]
        missing = wanted - {n for n, *_ in shots} - {n.rsplit("_", 1)[0] for n, *_ in shots}
        if missing:
            sys.exit(f"Unknown scene ids: {sorted(missing)}")
        return merge(sel)
    if args.act:
        sel = [(f0, f1) for _, a, f0, f1 in shots if a in args.act]
        if not sel:
            sys.exit(f"No shots found for act(s) {args.act}")
        return merge(sel)
    return [(tl["start"], tl["end"])]


# --------------------------------------------------------------------------- #
# Output folder hygiene
# --------------------------------------------------------------------------- #
def frame_path(out, f):
    return out / f"{f:05d}.png"


def is_complete_png(p):
    """A finished PNG ends with the IEND chunk; placeholders are 0 bytes."""
    try:
        size = p.stat().st_size
        if size < 64:
            return False
        with p.open("rb") as fh:
            fh.seek(-12, 2)
            return fh.read(12)[4:8] == b"IEND"
    except OSError:
        return False


def clean_and_count(out, ranges, step):
    todo, removed = 0, 0
    for a, b in ranges:
        for f in range(a, b + 1, step):
            p = frame_path(out, f)
            if p.exists() and not is_complete_png(p):
                p.unlink()                                   # crashed mid-write: redo
                removed += 1
            if not p.exists():
                todo += 1
    return todo, removed


# --------------------------------------------------------------------------- #
# Blender process
# --------------------------------------------------------------------------- #
SAVED = re.compile(r"Saved: '(.+?)'")
TIME = re.compile(r"Time: (\d+):(\d+(?:\.\d+)?)")


FRAME = re.compile(r"Rendering frame (\d+)")
GPU_LOST = "DEVICE_LOST"
CHUNK = 600                    # a fresh Blender this often: long sessions crash the graphics driver
FROZEN = 6                     # this many identical pictures in a row = the driver stopped drawing
MAX_GPU_RETRIES = 5            # restarts in a row without a single new good frame


class GpuLost(Exception):
    """The graphics driver reset: every later frame of this process would be black."""
    def __init__(self, frame):
        super().__init__(frame)
        self.frame = frame


def run_blender(cmd, log, on_saved=None):
    current = None
    same, last, same_from = 0, None, None
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace") as proc:
        try:
            for line in proc.stdout:
                log.write(line)
                if GPU_LOST in line:
                    proc.kill()
                    proc.wait()
                    raise GpuLost(current)
                f = FRAME.search(line)
                if f:
                    current = int(f.group(1))
                m = SAVED.search(line)
                if m:
                    try:
                        size = Path(m.group(1)).stat().st_size
                    except OSError:
                        size = None
                    if size is not None and size == last:
                        same += 1
                        if same >= FROZEN:                       # black or frozen pictures
                            proc.kill()
                            proc.wait()
                            raise GpuLost(same_from)
                    else:
                        same, last, same_from = 0, size, current
                if m and on_saved:
                    on_saved(m.group(1))
                elif "Error" in line and "Shadow buffer" not in line:
                    print("\n  " + line.rstrip())
        except KeyboardInterrupt:
            proc.terminate()
            print("\nStopped. Run the same command again to resume.")
            sys.exit(130)
        return proc.wait()


def fmt_dur(seconds):
    seconds = int(seconds)
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    return (f"{d}d " if d else "") + f"{h:02d}:{m:02d}:{s:02d}"


def render(args, tl, ranges):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    todo, removed = clean_and_count(out, ranges, args.step)
    total = sum(len(range(a, b + 1, args.step)) for a, b in ranges)
    print(f"Frames: {total} selected, {total - todo} already done, {todo} to render"
          + (f" ({removed} broken frames removed)" if removed else ""))
    if todo == 0 or args.dry_run:
        return
    state = {"done": 0, "t0": time.time(), "last": time.time(), "times": []}

    def saved(_path):
        now = time.time()
        state["times"].append(now - state["last"])
        state["last"] = now
        state["done"] += 1
        recent = state["times"][-30:]
        eta = statistics.mean(recent) * (todo - state["done"])
        print(f"\r  {state['done']}/{todo} frames  {recent[-1]:5.1f} s/frame  "
              f"elapsed {fmt_dur(now - state['t0'])}  ETA {fmt_dur(eta)}   ", end="", flush=True)

    with (out / "render_log.txt").open("a", encoding="utf-8") as log:
        log.write(f"\n===== {time.ctime()} quality={args.quality} ranges={ranges} step={args.step}\n")
        span = CHUNK * args.step
        for a, b in [(x, min(x + span - 1, b)) for a, b in ranges for x in range(a, b + 1, span)]:
            if not any(not frame_path(out, f).exists() for f in range(a, b + 1, args.step)):
                continue
            cmd = [args.blender, "-b", str(args.blend), "-P", str(HERE / "render_setup.py"),
                   "-s", str(a), "-e", str(b), "-j", str(args.step), "-a",
                   "--", "--out", str(out), "--quality", args.quality]
            failures = 0
            while True:
                done_before, started = state["done"], time.time()
                state["last"] = started
                try:
                    code = run_blender(cmd, log, saved)
                    break
                except GpuLost as e:
                    # Discard frames this run wrote from the crash onwards (black/garbled).
                    first_bad = e.frame if e.frame is not None else a
                    for f in range(first_bad, b + 1, args.step):
                        p = frame_path(out, f)
                        if p.exists() and p.stat().st_mtime >= started:
                            p.unlink()
                    failures = 1 if state["done"] > done_before else failures + 1
                    if failures > MAX_GPU_RETRIES:
                        sys.exit("\nThe graphics driver keeps crashing. Restart the PC, update the "
                                 "graphics driver, then run the same command to resume.")
                    print(f"\n  Graphics driver crashed at frame {first_bad}; restarting Blender in 15 s "
                          "(good frames are kept)")
                    time.sleep(15)
                    clean_and_count(out, [(a, b)], args.step)
            if code != 0:
                print(f"\nBlender exited with code {code}; see {out / 'render_log.txt'}. "
                      "Re-run to resume.")
                sys.exit(code)
    left, _ = clean_and_count(out, ranges, args.step)
    print(f"\nDone in {fmt_dur(time.time() - state['t0'])}. Missing frames: {left}. Output: {out}")


def benchmark(args, tl, ranges):
    """Render a few frames spread over the selection and extrapolate."""
    out = Path(args.out).parent / f"_benchmark_{args.quality}"
    out.mkdir(parents=True, exist_ok=True)
    frames_all = [f for a, b in ranges for f in range(a, b + 1, args.step)]
    n = max(2, args.benchmark)
    picks = [frames_all[round(i * (len(frames_all) - 1) / (n - 1))] for i in range(n)]
    warm = picks[0] + 1 if picks[0] + 1 not in picks else picks[0] - 1
    picks = [warm] + picks                                  # 1st render pays shader compile
    for f in picks:
        frame_path(out, f).unlink(missing_ok=True)
    # One Blender process renders all sample frames (-f ... -f ...), like a real batch run.
    cmd = [args.blender, "-b", str(args.blend), "-P", str(HERE / "render_setup.py")]
    for f in picks:
        cmd += ["-f", str(f)]
    cmd += ["--", "--out", str(out), "--quality", args.quality]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (out / "benchmark_log.txt").write_text(proc.stdout, encoding="utf-8")
    found = TIME.findall(proc.stdout)
    if len(found) < len(picks):
        sys.exit("Benchmark render failed; see " + str(out / "benchmark_log.txt"))
    times = []
    for i, (f, (mins, secs)) in enumerate(zip(picks, found)):
        t = int(mins) * 60 + float(secs)
        label = "warm-up (shader compile)" if i == 0 else f"frame {f}"
        print(f"  {label:26s} {t:6.1f} s")
        if i:
            times.append(t)
    per = statistics.median(times)
    count = len(frames_all)
    print(f"\n{args.quality} ({SIZES[args.quality]}), {tl['engine']}: median {per:.1f} s/frame")
    print(f"{count} frames to render -> about {fmt_dur(per * count)} of continuous rendering "
          f"(+ ~10 s Blender start-up per run). Sample frames: {out}")


def main():
    ap = argparse.ArgumentParser(description="Resumable batch renderer for the tokamak documentary.")
    ap.add_argument("--blend", default=str(DEFAULT_BLEND))
    ap.add_argument("--blender", default=DEFAULT_BLENDER)
    ap.add_argument("--quality", choices=tuple(DEFAULT_STEP), default="final",
                    help="final (best), fast, hd720, preview, animatic (quick test)")
    ap.add_argument("--step", type=int, default=None, help="Render every Nth frame (animatic default 6)")
    ap.add_argument("--act", type=int, nargs="+")
    ap.add_argument("--scene", nargs="+")
    ap.add_argument("--range", type=int, nargs=2, metavar=("START", "END"))
    ap.add_argument("--out", default=None, help="Default: <blend folder>/renders/<quality>")
    ap.add_argument("--benchmark", type=int, nargs="?", const=4, default=None,
                    help="Render N sample frames (default 4) and estimate total time")
    ap.add_argument("--dry-run", action="store_true", help="Only report what would be rendered")
    args = ap.parse_args()

    if not Path(args.blender).exists():
        sys.exit(f"Blender not found at {args.blender} (use --blender)")
    if not Path(args.blend).exists():
        sys.exit(f".blend not found: {args.blend} (run Stage 2/3 first or use --blend)")
    args.step = args.step or DEFAULT_STEP[args.quality]
    args.out = args.out or str(Path(args.blend).parent / "renders" / args.quality)

    tl = query_timeline(args.blender, args.blend)
    ranges = select_ranges(args, tl)
    n_frames = sum(len(range(a, b + 1, args.step)) for a, b in ranges)
    print(f"Timeline 1-{tl['end']} @ {tl['fps']} fps | selection {ranges} | step {args.step} | "
          f"{n_frames} frames ({n_frames * args.step / tl['fps'] / 60:.1f} min of film)")
    if args.benchmark:
        benchmark(args, tl, ranges)
    else:
        render(args, tl, ranges)


if __name__ == "__main__":
    main()
