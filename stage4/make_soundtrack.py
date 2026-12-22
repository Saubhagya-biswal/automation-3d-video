"""
make_soundtrack.py - runs inside Blender. Mixes narration + original music + effects.

The music is generated here from scratch (no samples, no copyright claims): a slow D-minor
score with warm pads, sub bass, bell notes and a pulse that grows through the film. It drops
under the voice automatically. Whooshes mark new scenes, deep hits mark new chapters.

  blender -b --factory-startup -P make_soundtrack.py -- --edit edit_list.json --out soundtrack.wav [--seconds N]
"""
import argparse
import json
import shutil
import sys
import tempfile
import wave
from pathlib import Path

import aud
import numpy as np

SR = 48000
rng = np.random.default_rng(7)
TMP = Path(tempfile.mkdtemp(prefix="film_sound_"))


def track(n, name):
    """A long audio track kept on disk, so a 20-minute film needs little memory."""
    return np.memmap(TMP / name, np.float32, "w+", shape=(n, 2))
CHORDS = [(38, [50, 57, 62, 65]), (34, [46, 53, 58, 65]), (41, [48, 53, 57, 65]), (36, [48, 55, 60, 64]),
          (38, [50, 57, 62, 69]), (43, [50, 55, 58, 65]), (34, [46, 53, 62, 65]), (33, [49, 52, 57, 64])]
CHORD_S = 8.0
INTENSITY = {0: 0.6, 1: 0.55, 2: 0.65, 3: 0.95, 4: 0.8, 5: 1.0, 6: 0.85}


def hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def shape(x, lo, hi):
    """Band-pass with soft edges (FFT)."""
    n = len(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    g = 1 / (1 + (f / hi) ** 4) * (1 - 1 / (1 + (f / max(lo, 1e-3)) ** 4))
    return np.fft.irfft(np.fft.rfft(x) * g, n).astype(np.float32)


def env(n, attack, release):
    e = np.ones(n, np.float32)
    a, r = min(n, int(attack * SR)), min(n, int(release * SR))
    e[:a] *= np.sin(np.linspace(0, np.pi / 2, a)) ** 2
    e[n - r:] *= np.cos(np.linspace(0, np.pi / 2, r)) ** 2
    return e


def pad(notes, secs, bright):
    n = int(secs * SR)
    t = np.arange(n) / SR
    out = np.zeros((n, 2), np.float32)
    for note in notes:
        for det, pan in ((-0.06, 0.2), (0.0, 0.5), (0.07, 0.8)):
            f = hz(note + det)
            ph = rng.random() * 6.28
            v = sum(np.sin(2 * np.pi * f * k * t + ph * k) / k ** (2.3 - bright) for k in range(1, 7))
            v *= 1 + 0.15 * np.sin(2 * np.pi * (0.11 + 0.05 * rng.random()) * t + ph)
            out[:, 0] += v * (1 - pan)
            out[:, 1] += v * pan
    return out * env(n, 2.4, 2.8)[:, None] * 0.05


def bell(note, vel):
    n = int(3.2 * SR)
    t = np.arange(n) / SR
    f = hz(note)
    return (np.sin(2 * np.pi * f * t + 1.4 * np.exp(-3 * t) * np.sin(2 * np.pi * 3.01 * f * t))
            * np.exp(-1.7 * t) * vel * np.minimum(1, t * 200)).astype(np.float32)


def add(buf, start, x, gain=1.0):
    i = int(start * SR)
    if i >= len(buf) or i < 0:
        return
    m = min(len(x), len(buf) - i)
    buf[i:i + m] += (x[:m] if x.ndim == 2 else np.repeat(x[:m, None], 2, 1)) * gain


def reverb(wet, fx, secs=2.6):
    n = int(secs * SR)
    t = np.arange(n) / SR
    out = track(len(wet), "reverb")
    block = 1 << 20
    size = 1 << int(np.ceil(np.log2(block + n)))
    for c in range(2):
        ir = shape(rng.standard_normal(n).astype(np.float32), 150, 4500) * np.exp(-2.4 * t)
        ir /= np.sqrt((ir ** 2).sum())
        I = np.fft.rfft(ir, size)
        for a in range(0, len(wet), block):
            y = np.fft.irfft(np.fft.rfft(wet[a:a + block, c] + 0.25 * fx[a:a + block, c], size) * I, size)
            m = min(len(wet) - a, block + n)
            out[a:a + m, c] += y[:m]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--edit", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seconds", type=float, default=0)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    ed = json.load(open(args.edit, encoding="utf-8"))
    fps = ed["fps"]
    total = ed["frames"] / fps
    if args.seconds:
        total = min(total, args.seconds)
    N = int(total * SR)
    acts = sorted((v["start"] / fps, int(k)) for k, v in ed["acts"].items())

    def act_at(t):
        return max((a for a in acts if a[0] <= t + 0.05), default=(0, 1))[1]

    # --- narration: even loudness from scene to scene
    voice = track(N, "voice")
    RATE = 100                                                   # ducking curve, 100 points per second
    talking = np.zeros(int(total * RATE) + 2, np.float32)
    n_voice = 0
    for sc in ed["scenes"]:
        t0 = (sc["f0"] - 1) / fps
        if not sc["audio"] or t0 >= total:
            continue
        x = aud.Sound.file(sc["audio"]).resample(SR, aud.RESAMPLE_QUALITY_MEDIUM if hasattr(aud, "RESAMPLE_QUALITY_MEDIUM") else 2).data()
        x = np.asarray(x, np.float32).mean(axis=1)
        x = shape(x, 70, 11500)
        loud = np.abs(x) > 0.02
        x *= 0.13 / max(1e-4, np.sqrt((x[loud] ** 2).mean()))
        x = np.tanh(x * 1.25) / 1.25
        add(voice, t0, x)
        talking[int(t0 * RATE):int((sc["speech_end"] - 1) / fps * RATE)] = 1
        n_voice += 1

    # --- music
    dry, wet = track(N, "dry"), track(N, "wet")
    beat = 60 / 84
    k = 0
    while k * CHORD_S < total:
        t0 = k * CHORD_S
        level = INTENSITY.get(act_at(t0), 0.7)
        bass, notes = CHORDS[k % len(CHORDS)]
        p = pad(notes, CHORD_S + 2.6, 0.25 + 0.35 * level)
        add(dry, t0, p, 0.7)
        add(wet, t0, p, 0.6)
        n = int((CHORD_S + 0.8) * SR)
        t = np.arange(n) / SR
        add(dry, t0, (np.sin(2 * np.pi * hz(bass) * t) + 0.35 * np.sin(4 * np.pi * hz(bass) * t)).astype(np.float32)
            * env(n, 0.8, 1.2) * 0.16)
        for j in range(3 if level < 0.7 else 5):
            note = notes[rng.integers(len(notes))] + 12 * int(rng.integers(1, 3))
            b = bell(note, 0.05 + 0.03 * rng.random())
            add(wet, t0 + rng.integers(0, 11) * beat, b, 1.2)
            add(dry, t0 + rng.integers(0, 11) * beat, b, 0.35)
        if level >= 0.8:                                          # driving pulse in the engineering acts
            m = int(0.30 * SR)
            tt = np.arange(m) / SR
            for j in range(int(CHORD_S / (beat / 2))):
                f = hz(bass + (12 if j % 4 else 24))
                v = np.sin(2 * np.pi * f * tt + 2.0 * np.exp(-14 * tt) * np.sin(4 * np.pi * f * tt)) * np.exp(-11 * tt) * np.minimum(1, tt * 400)
                add(dry, t0 + j * beat / 2, v.astype(np.float32), 0.10 * level * (1.0 if j % 2 == 0 else 0.6))
        k += 1

    # --- effects
    fx = track(N, "fx")
    n = int(1.5 * SR)
    whoosh = shape(rng.standard_normal(n).astype(np.float32), 250, 1700) * np.sin(np.linspace(0, np.pi, n)) ** 3
    whoosh /= np.abs(whoosh).max()
    n = int(3.5 * SR)
    t = np.arange(n) / SR
    hit = (np.sin(2 * np.pi * (34 * t + 9 * (1 - np.exp(-7 * t)))) * np.exp(-1.5 * t)).astype(np.float32)
    hit += shape(rng.standard_normal(n).astype(np.float32), 40, 700) * np.exp(-7 * t) * 0.8
    n = int(2.2 * SR)
    rise = shape(rng.standard_normal(n).astype(np.float32), 500, 5000) * np.linspace(0, 1, n) ** 3
    rise /= np.abs(rise).max()
    for sc in ed["scenes"]:
        add(fx, (sc["f0"] - 1) / fps - 0.8, whoosh, 0.05)
    for t0, act in acts:
        add(fx, t0 + 0.35, hit, 0.42)
        add(fx, t0 - 1.9, rise, 0.07)

    # --- mix, ten seconds at a time
    room = reverb(wet, fx)
    peak = np.percentile(np.abs(dry[::400] + 0.55 * room[::400]), 99.5) + 1e-6
    k = np.hanning(int(0.9 * RATE) | 1)
    duck = 1 - 0.66 * np.clip(np.convolve(np.pad(talking, len(k) // 2, "edge"), k / k.sum(), "valid"), 0, 1)
    f_in, f_out = 0.8, 4.0
    stats = {"voice": [], "under": [], "alone": []}
    top = 0.0
    with wave.open(args.out, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        for a in range(0, N, 10 * SR):
            b = min(N, a + 10 * SR)
            t = np.arange(a, b) / SR
            d = np.interp(t * RATE, np.arange(len(duck)), duck)[:, None]
            music = (dry[a:b] + 0.55 * room[a:b]) / peak * 0.30 * d
            v = voice[a:b] * 1.75
            mix = v + music + fx[a:b] * (0.4 + 0.6 * d)
            mix *= (np.clip(t / f_in, 0, 1) * np.clip((total - t) / f_out, 0, 1) ** 1.5)[:, None]
            mix = np.tanh(mix * 1.05) * 0.93
            top = max(top, float(np.abs(mix).max()))
            on = talking[np.minimum((t * RATE).astype(int), len(talking) - 1)] > 0
            stats["voice"].append((v[on] ** 2).sum(axis=0).sum() / 2)
            stats["under"].append((music[on] ** 2).sum() / 2)
            stats["alone"].append((music[~on] ** 2).sum() / 2)
            w.writeframes((mix * 32767).astype("<i2").tobytes())
    n_on = talking.sum() / RATE * SR
    n_off = max(1, N - n_on)
    db = lambda key, n: 10 * np.log10(sum(stats[key]) / n + 1e-12)
    print(f"[sound] {n_voice} voice files, {total:.1f} s, peak {top:.2f}, voice {db('voice', n_on):.1f} dB, "
          f"music under voice {db('under', n_on):.1f} dB, music alone {db('alone', n_off):.1f} dB")


try:
    main()
finally:
    shutil.rmtree(TMP, ignore_errors=True)
