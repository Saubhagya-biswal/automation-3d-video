"""
07_assemble_video.py - STAGE 4: final assembly in Blender's Video Sequencer (bpy)

Builds the edit and exports an H.264 / AAC MP4 ready for YouTube:
  * picture: the PNG sequence from 06_render_batch.py (final, preview or
    animatic - an every-Nth-frame animatic plays back at the correct speed)
  * Hindi voice-over: every audio_file listed in Stage 3's cue_sheet.csv, at
    its scene's frame
  * optional music bed (--music), looped to length, automatically ducked under
    the narration, faded out at the end
  * 1 s fade in from black, 2 s fade out
Also saves <output>.blend so you can fine-tune the edit in Blender's Video Editing
workspace. Subtitles are NOT burned in: upload stage3_output\\subtitles_hi.srt
to YouTube as the Hindi caption track.

  blender -b --factory-startup -P 07_assemble_video.py -- --frames ..\\stage2\\renders\\final
          [--cue ..\\stage3\\stage3_output\\cue_sheet.csv] [--music bed.mp3] [--out film.mp4]
"""

import argparse
import csv
import sys
from math import gcd
from pathlib import Path

import bpy

HERE = Path(__file__).resolve().parent
FPS = 24
MUSIC_VOLUME = 0.35          # music level with no narration
MUSIC_DUCKED = 0.10          # music level under narration
DUCK_FADE_S = 0.5
FADE_IN_S, FADE_OUT_S = 1.0, 2.0


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="07_assemble_video.py")
    ap.add_argument("--frames", required=True, help="Folder with 00001.png ... from 06_render_batch.py")
    ap.add_argument("--cue", default=str(HERE.parent / "stage3" / "stage3_output" / "cue_sheet.csv"))
    ap.add_argument("--music", default=None, help="Optional background music file")
    ap.add_argument("--out", default=None, help="Default: <frames folder>/../<folder name>.mp4")
    ap.add_argument("--allow-missing", action="store_true",
                    help="Hold the previous frame where frames are missing instead of stopping")
    ap.add_argument("--no-render", action="store_true", help="Only build and save the edit .blend")
    return ap.parse_args(argv)


# --------------------------------------------------------------------------- #
# Frames
# --------------------------------------------------------------------------- #
def scan_frames(folder):
    nums = sorted(int(p.stem) for p in Path(folder).glob("*.png") if p.stem.isdigit())
    if not nums:
        sys.exit(f"No numbered PNG frames in {folder}")
    step = 0
    for a, b in zip(nums, nums[1:]):
        step = gcd(step, b - a)
    step = step or 1
    have = set(nums)
    expected = list(range(nums[0], nums[-1] + 1, step))
    missing = [f for f in expected if f not in have]
    return expected, have, step, missing


# --------------------------------------------------------------------------- #
# Edit
# --------------------------------------------------------------------------- #
def timeline_pos(frame, first, step):
    """Render frame number -> edit frame (an animatic has one image per `step` frames)."""
    return round((frame - first) / step) + 1


def key_volume(strip, frame, value):
    strip.volume = value
    strip.keyframe_insert("volume", frame=frame)


def build_edit(args):
    expected, have, step, missing = scan_frames(args.frames)
    if missing and not args.allow_missing:
        print(f"[07] {len(missing)} frames missing (first: {missing[:10]}). Finish rendering with "
              "06_render_batch.py, or pass --allow-missing to hold the previous frame.")
        sys.exit(1)
    first, last = expected[0], expected[-1]

    scene = bpy.context.scene
    scene.name = "EDIT"
    for ob in list(scene.objects):                       # factory cube/light/camera
        bpy.data.objects.remove(ob, do_unlink=True)
    se = scene.sequence_editor_create()
    for strip in list(se.strips):
        se.strips.remove(strip)

    # picture
    folder = Path(args.frames)
    names, prev = [], None
    for f in expected:
        if f in have:
            prev = f"{f:05d}.png"
        names.append(prev or f"{min(have):05d}.png")
    pic = se.strips.new_image("Picture", str(folder / names[0]), channel=2, frame_start=1)
    for n in names[1:]:
        pic.elements.append(n)
    length = len(names)
    img = bpy.data.images.load(str(folder / names[0]))
    w, h = img.size
    bpy.data.images.remove(img)

    edit_fps = FPS / step
    scene.render.fps, scene.render.fps_base = FPS, step  # animatic plays at real speed
    scene.render.resolution_x, scene.render.resolution_y = w, h
    scene.render.resolution_percentage = 100
    scene.frame_start, scene.frame_end = 1, length

    fade_in, fade_out = round(FADE_IN_S * edit_fps), round(FADE_OUT_S * edit_fps)
    for frame, alpha in ((1, 0.0), (1 + fade_in, 1.0), (length - fade_out, 1.0), (length, 0.0)):
        pic.blend_alpha = alpha
        pic.keyframe_insert("blend_alpha", frame=frame)

    # voice-over from the cue sheet
    vo_ranges, n_vo, skipped = [], 0, 0
    cue = Path(args.cue)
    if cue.exists():
        with cue.open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                audio, start = row.get("audio_file", ""), int(row["start_frame"])
                if not audio:
                    continue
                if not Path(audio).exists() or start < first or start > last:
                    skipped += 1
                    continue
                pos = timeline_pos(start, first, step)
                snd = se.strips.new_sound(f"VO_{row['scene_id']}", audio,
                                          channel=3 + n_vo % 2, frame_start=pos)
                vo_ranges.append((snd.frame_final_start, snd.frame_final_end))
                n_vo += 1
    else:
        print(f"[07] No cue sheet at {cue}: video will have no narration.")

    # music bed: loop, duck under VO, fade out
    n_music = 0
    if args.music:
        pos = 1
        while pos <= length:
            m = se.strips.new_sound(f"Music_{n_music}", args.music, channel=6, frame_start=pos)
            if m.frame_final_duration <= 0:
                break
            if m.frame_final_end > length + 1:
                m.frame_final_end = length + 1
            s0, s1 = m.frame_final_start, m.frame_final_end
            duck = max(1, round(DUCK_FADE_S * edit_fps))
            key_volume(m, s0, MUSIC_VOLUME)
            for a, b in vo_ranges:
                if b < s0 or a > s1:
                    continue
                key_volume(m, max(s0, a - duck), MUSIC_VOLUME)
                key_volume(m, max(s0, a), MUSIC_DUCKED)
                key_volume(m, min(s1, b), MUSIC_DUCKED)
                key_volume(m, min(s1, b + duck), MUSIC_VOLUME)
            if s1 >= length - fade_out:
                key_volume(m, max(s0, length - fade_out), MUSIC_VOLUME)
                key_volume(m, length, 0.0)
            pos = s1
            n_music += 1

    return scene, dict(first=first, last=last, step=step, length=length, w=w, h=h,
                       missing=len(missing), vo=n_vo, vo_skipped=skipped, music=n_music,
                       fps=edit_fps)


def setup_output(scene, out_path):
    r = scene.render
    r.use_sequencer = True
    r.use_compositing = False
    r.image_settings.media_type = "VIDEO"
    r.image_settings.file_format = "FFMPEG"
    ff = r.ffmpeg
    ff.format = "MPEG4"
    ff.codec = "H264"
    ff.constant_rate_factor = "HIGH"
    ff.ffmpeg_preset = "GOOD"
    ff.gopsize = 12
    ff.audio_codec = "AAC"
    ff.audio_bitrate = 192
    ff.audio_channels = "STEREO"
    ff.audio_mixrate = 48000
    r.filepath = str(out_path)
    r.use_file_extension = False


def main():
    args = parse_args()
    # Blender resolves relative paths against the .blend file, not the terminal's folder,
    # so turn every path the user typed into an absolute one first.
    args.frames = str(Path(args.frames).resolve())
    args.cue = str(Path(args.cue).resolve())
    if args.music:
        args.music = str(Path(args.music).resolve())
        if not Path(args.music).exists():
            sys.exit(f"[07] Music file not found: {args.music}")
    frames = Path(args.frames)
    if not frames.is_dir():
        sys.exit(f"[07] Frames folder not found: {frames}")
    out = Path(args.out).resolve() if args.out else frames.parent / f"{frames.name}.mp4"
    scene, info = build_edit(args)
    setup_output(scene, out)
    edit_blend = out.with_suffix(".blend")
    bpy.ops.wm.save_as_mainfile(filepath=str(edit_blend))
    secs = info["length"] / info["fps"]
    print(f"[07] Edit: render frames {info['first']}-{info['last']} step {info['step']} -> "
          f"{info['length']} images, {info['w']}x{info['h']} @ {info['fps']:g} fps, "
          f"{int(secs // 60)}:{secs % 60:04.1f}; {info['vo']} VO clips"
          f"{f' ({info['vo_skipped']} outside range/missing)' if info['vo_skipped'] else ''}, "
          f"{info['music']} music clips, {info['missing']} frames held. Saved {edit_blend}")
    if args.no_render:
        return
    bpy.ops.render.render(animation=True)
    size = out.stat().st_size / 1e6 if out.exists() else 0
    clip = bpy.data.movieclips.load(str(out)) if out.exists() else None
    got = f"{clip.frame_duration} frames" if clip else "unreadable"
    print(f"[07] Exported {out} ({size:.1f} MB, {got}, expected {info['length']}).")


main()
