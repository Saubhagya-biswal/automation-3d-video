"""
make_voiceover.py - Hindi narration for every scene, using Microsoft's free neural voices.

  python stage1/make_voiceover.py                      male voice (Madhur)
  python stage1/make_voiceover.py --voice hi-IN-SwaraNeural   female voice

Writes voiceover/<scene_id>.mp3 plus voiceover/timings.json (when each word is spoken).
Only scenes whose text or voice changed are recorded again. Needs internet.
To use your own voice instead, put your recordings in the folder with the same names
and do not run this script.
"""
import argparse
import asyncio
import hashlib
import json
import re
import sys
from pathlib import Path

import edge_tts

ROOT = Path(__file__).resolve().parent.parent
ATTEMPTS = 6


def speakable(text):
    """Dashes and quotes are read badly; commas give a natural pause."""
    text = re.sub(r"\s*[—–]\s*", ", ", text)
    return re.sub(r"[‘’“”'\"]", "", text).strip()


async def record(sc, args, out, index, gate):
    text = speakable(sc["narration_text"])
    tag = hashlib.md5(f"{args.voice}|{args.rate}|{args.pitch}|{text}".encode()).hexdigest()
    mp3 = out / f"{sc['scene_id']}.mp3"
    if index.get(sc["scene_id"], {}).get("tag") == tag and mp3.exists() and mp3.stat().st_size > 5000:
        return True
    async with gate:
        for attempt in range(1, ATTEMPTS + 1):
            audio, words = bytearray(), []
            try:
                com = edge_tts.Communicate(text, args.voice, rate=args.rate, pitch=args.pitch,
                                           boundary="WordBoundary")
                async for ch in com.stream():
                    if ch["type"] == "audio":
                        audio += ch["data"]
                    elif ch["type"] == "WordBoundary":
                        words.append([ch["text"], round(ch["offset"] / 1e7, 3),
                                      round(ch["duration"] / 1e7, 3)])
                if len(audio) < 5000 or not words:
                    raise RuntimeError("empty audio")
                mp3.write_bytes(audio)
                index[sc["scene_id"]] = {"tag": tag, "words": words,
                                         "end": round(words[-1][1] + words[-1][2], 3)}
                print(f"  {sc['scene_id']}  {index[sc['scene_id']]['end']:5.1f} s", flush=True)
                return True
            except Exception as exc:
                if attempt == ATTEMPTS:
                    print(f"  {sc['scene_id']}  FAILED: {type(exc).__name__}", flush=True)
                    return False
                await asyncio.sleep(4 * attempt)


async def run(args):
    data = json.loads(Path(args.script).read_text(encoding="utf-8"))
    scenes = [s for a in data["acts"] for s in a["scenes"]]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    idx_path = out / "timings.json"
    index = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.exists() else {}
    print(f"Voice-over: {len(scenes)} scenes, voice {args.voice}")
    gate = asyncio.Semaphore(3)
    ok = await asyncio.gather(*(record(s, args, out, index, gate) for s in scenes))
    idx_path.write_text(json.dumps(index, ensure_ascii=False, indent=0), encoding="utf-8")
    total = sum(index[s["scene_id"]]["end"] for s in scenes if s["scene_id"] in index)
    print(f"Voice-over ready: {sum(ok)}/{len(scenes)} scenes, {int(total // 60)} min {int(total % 60)} s")
    if not all(ok):
        sys.exit("Some scenes failed (usually a network problem). Run the same command again.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--script", default=str(ROOT / "stage1" / "documentary_script.json"))
    ap.add_argument("--out", default=str(ROOT / "voiceover"))
    ap.add_argument("--voice", default="hi-IN-MadhurNeural")
    ap.add_argument("--rate", default="+6%")
    ap.add_argument("--pitch", default="-3Hz")
    asyncio.run(run(ap.parse_args()))
