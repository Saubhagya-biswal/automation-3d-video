"""
08_edit_film.py - runs inside Blender. Puts the finished film together:
rendered clips (reused, mirrored or reframed as planned) + cinema bars + Hindi titles + soundtrack -> 1080p MP4.

  blender -b --factory-startup -P 08_edit_film.py -- --edit edit_list.json --frames DIR --titles titles.json
          --sound soundtrack.wav --out film.mp4 [--range A B]
"""
import argparse
import json
import sys
from pathlib import Path

import bpy

W, H, PICTURE_H = 1920, 1080, 960


def fade(strip, f0, f1, a, b):
    for f, v in ((f0, a), (f1, b)):
        strip.blend_alpha = v
        strip.keyframe_insert("blend_alpha", frame=f)


def main():
    ap = argparse.ArgumentParser()
    for name in ("edit", "frames", "titles", "sound", "out"):
        ap.add_argument(f"--{name}", required=True)
    ap.add_argument("--range", nargs=2, type=int, default=None)
    ap.add_argument("--percent", type=int, default=100)
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    ed = json.loads(Path(a.edit).read_text(encoding="utf-8"))
    ti = json.loads(Path(a.titles).read_text(encoding="utf-8"))
    frames = Path(a.frames).resolve()
    first, last = a.range or (1, ed["frames"])

    sc = bpy.context.scene
    for ob in list(sc.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    r = sc.render
    r.resolution_x, r.resolution_y, r.resolution_percentage = W, H, a.percent
    r.fps, r.fps_base = ed["fps"], 1
    sc.view_settings.view_transform = "Standard"                 # frames are already graded
    se = sc.sequence_editor_create()

    missing = 0
    for i, sh in enumerate(ed["shots"]):
        if sh["f1"] < first or sh["f0"] > last:
            continue
        names = [f"{sh['src'] + k:05d}.png" for k in range(sh["f1"] - sh["f0"] + 1)]
        missing += sum(first <= sh["f0"] + k <= last and not (frames / n).exists() for k, n in enumerate(names))
        st = se.strips.new_image(f"{sh['scene']}_{sh['move']}", str(frames / names[0]), channel=2 + i % 2, frame_start=sh["f0"])
        for n in names[1:]:
            st.elements.append(n)
        el = st.elements[0]
        img = bpy.data.images.load(str(next(frames.glob("*.png"))))
        w = img.size[0]
        bpy.data.images.remove(img)
        s = W / w * sh["zoom"]
        st.transform.scale_x = st.transform.scale_y = s
        st.transform.filter = "BILINEAR"
        st.use_flip_x = sh["mirror"]
        if sh["zoom"] > 1:
            st.transform.offset_x = (-1 if i % 3 else 1) * W * (sh["zoom"] - 1) * 0.35
    if missing:
        sys.exit(f"[edit] {missing} rendered frames are missing in {frames}. Run make_film.py again to finish them.")

    # chapters breathe: fade from/to black
    black = se.strips.new_effect("Black", "COLOR", channel=5, frame_start=1, length=ed["frames"])
    black.color = (0, 0, 0)
    black.blend_type = "ALPHA_OVER"
    starts = sorted(v["start"] for v in ed["acts"].values())
    black.blend_alpha = 1.0
    for k, s0 in enumerate(starts):
        if k:
            fade(black, s0 - 12, s0 - 1, 0.0, 1.0)
        fade(black, s0, s0 + (26 if k == 0 else 16), 1.0, 0.0)
    fade(black, ed["frames"] - 36, ed["frames"], 0.0, 1.0)

    fr = se.strips.new_image("Frame", ti["frame"], channel=6, frame_start=1)
    fr.frame_final_duration = ed["frames"]
    fr.blend_type = "ALPHA_OVER"

    n_titles = 0
    for k, it in enumerate(ti["items"]):
        f0, f1 = it["start"], it["start"] + it["dur"]
        if f1 < first or f0 > last:
            continue
        st = se.strips.new_image(f"Title_{k:02d}", it["png"], channel=7, frame_start=f0)
        st.frame_final_duration = it["dur"]
        st.blend_type = "ALPHA_OVER"
        fade(st, f0, f0 + 12, 0.0, 1.0)
        fade(st, f1 - 12, f1 - 1, 1.0, 0.0)
        if it["kind"] == "card":                                 # slow drift towards the viewer
            for f, v in ((f0, 1.0), (f1, 1.05)):
                st.transform.scale_x = st.transform.scale_y = v
                st.transform.keyframe_insert("scale_x", frame=f)
                st.transform.keyframe_insert("scale_y", frame=f)
        else:                                                    # slide in from the left
            for f, v in ((f0, -70), (f0 + 14, 0)):
                st.transform.offset_x = v
                st.transform.keyframe_insert("offset_x", frame=f)
        n_titles += 1
    se.strips.new_sound("Soundtrack", str(Path(a.sound).resolve()), channel=9, frame_start=1)

    sc.frame_start, sc.frame_end = first, last
    r.use_sequencer, r.use_compositing = True, False
    r.image_settings.media_type = "VIDEO"
    r.image_settings.file_format = "FFMPEG"
    ff = r.ffmpeg
    ff.format, ff.codec, ff.constant_rate_factor, ff.ffmpeg_preset = "MPEG4", "H264", "HIGH", "GOOD"
    ff.gopsize = 24
    ff.audio_codec, ff.audio_bitrate, ff.audio_channels, ff.audio_mixrate = "AAC", 256, "STEREO", 48000
    r.use_file_extension = False
    out = Path(a.out).resolve()
    r.filepath = str(out)
    print(f"[edit] {len(ed['shots'])} shots, {n_titles} titles, frames {first}-{last}")
    bpy.ops.render.render(animation=True)
    got = bpy.data.movieclips.load(str(out)).frame_duration if out.exists() else 0
    want = last - first + 1
    print(f"[edit] {'OK' if abs(got - want) <= 1 else 'PROBLEM'}: {out} has {got} of {want} frames, {out.stat().st_size / 1e6:.0f} MB")
    if abs(got - want) > 1:
        sys.exit(1)


main()
