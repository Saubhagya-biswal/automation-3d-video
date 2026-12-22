"""
make_titles.py - Hindi titles, labels and big numbers as transparent PNGs, timed to the spoken words.
Uses Microsoft Edge (already part of Windows) because it draws Hindi letters correctly.

  python stage4/make_titles.py --edit stage3/stage3_output/edit_list.json --out stage2/renders/titles
"""
import argparse
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

EDGE = [Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")]
ROOT = Path(__file__).resolve().parent.parent

# scene: [(phrase in the narration, kind, big text, small text)]
CARDS = {
    "A1_S01": [("डेढ़ करोड़", "stat", "1.5 करोड़ °C", "सूरज के केंद्र का तापमान"),
               ("साठ करोड़", "stat", "60 करोड़ टन", "हाइड्रोजन, हर एक सेकंड")],
    "A1_S03": [("ड्यूटेरियम", "stat", "D + T", "ड्यूटेरियम + ट्रिटियम: फ़्यूज़न का ईंधन")],
    "A1_S04": [("टोकामैक", "label", "टोकामैक", "TOKAMAK")],
    "A1_S05": [("पंद्रह करोड़", "stat", "15 करोड़ °C", "सूरज के केंद्र से 10 गुना गर्म")],
    "A2_S01": [("हीलियम नाभिक", "stat", "D + T → He + n", "दो हल्के नाभिक जुड़ते हैं"),
               ("ई बराबर", "stat", "E = mc²", "खोया हुआ द्रव्यमान बनता है ऊर्जा"),
               ("सत्रह दशमलव", "stat", "17.6 MeV", "हर एक फ़्यूज़न से निकली ऊर्जा")],
    "A2_S02": [("कूलॉम", "label", "कूलॉम अवरोध", "COULOMB BARRIER")],
    "A2_S03": [("चौथी अवस्था", "label", "प्लाज़्मा: पदार्थ की चौथी अवस्था", "PLASMA")],
    "A2_S04": [("ट्रिपल प्रोडक्ट", "stat", "n × T × τ", "घनत्व × तापमान × समय")],
    "A2_S06": [("टोरस", "label", "टोरस", "TORUS")],
    "A3_S02": [("वैक्यूम वेसल", "label", "वैक्यूम वेसल", "VACUUM VESSEL"),
               ("छह दशमलव", "stat", "6.2 मीटर", "प्लाज़्मा की दीर्घ त्रिज्या")],
    "A3_S03": [("टोरोइडल", "label", "टोरोइडल फ़ील्ड कॉइल्स", "18 TOROIDAL FIELD COILS")],
    "A3_S04": [("चार केल्विन", "stat", "−269 °C", "सुपरकंडक्टिंग चुंबकों का तापमान")],
    "A3_S05": [("सेंट्रल सोलेनॉइड", "label", "सेंट्रल सोलेनॉइड", "CENTRAL SOLENOID"),
               ("डेढ़ करोड़", "stat", "1.5 करोड़ A", "प्लाज़्मा में बहती विद्युत धारा")],
    "A3_S06": [("पोलोइडल", "label", "पोलोइडल फ़ील्ड कॉइल्स", "6 POLOIDAL FIELD COILS")],
    "A3_S07": [("पंद्रह करोड़", "stat", "−269 °C | 15 करोड़ °C", "फ़ासला सिर्फ़ कुछ मीटर")],
    "A4_S03": [("पेचदार", "label", "हेलिकल चुंबकीय क्षेत्र", "HELICAL MAGNETIC FIELD")],
    "A4_S04": [("डिसरप्शन", "label", "डिसरप्शन", "PLASMA DISRUPTION")],
    "A4_S06": [("डीप", "label", "एआई से प्लाज़्मा नियंत्रण", "DEEP LEARNING CONTROL")],
    "A5_S01": [("ओमिक", "label", "1. ओमिक हीटिंग", "OHMIC HEATING")],
    "A5_S02": [("न्यूट्रल बीम", "label", "2. न्यूट्रल बीम इंजेक्शन", "NEUTRAL BEAM INJECTION")],
    "A5_S03": [("रेडियो", "label", "3. रेडियो तरंगें", "RADIO-FREQUENCY HEATING")],
    "A5_S04": [("उनहत्तर", "stat", "69 MJ", "JET का विश्व रिकॉर्ड, 2023")],
    "A5_S05": [("क्यू बराबर दस", "stat", "Q = 10", "50 MW अंदर, 500 MW बाहर")],
    "A5_S06": [("बर्निंग", "label", "बर्निंग प्लाज़्मा", "BURNING PLASMA")],
    "A6_S01": [("अस्सी", "stat", "80%", "ऊर्जा न्यूट्रॉन के पास")],
    "A6_S02": [("ट्रिटियम ब्रीडिंग", "label", "ट्रिटियम ब्रीडिंग", "TRITIUM BREEDING")],
    "A6_S04": [("पैंतीस", "stat", "35 देश", "ईटर परियोजना, फ्रांस")],
}

CSS = """*{margin:0;box-sizing:border-box}html,body{width:1920px;height:1080px;overflow:hidden;background:transparent;
font-family:'Nirmala UI','Segoe UI',sans-serif;color:#fff}
.t{text-shadow:0 0 34px rgba(0,8,30,.95),0 3px 12px rgba(0,0,0,.85)}
.stat{position:absolute;left:120px;bottom:190px;padding-left:34px;border-left:5px solid #ff7a2f}
.stat b{display:block;font-size:104px;line-height:1.22;font-weight:700;letter-spacing:-1px}
.stat i{display:block;font-style:normal;font-size:40px;line-height:1.5;color:#d9e6ff}
.label{position:absolute;left:120px;bottom:200px}
.shade{position:absolute;left:0;bottom:0;width:1500px;height:640px;background:radial-gradient(ellipse 72% 78% at 22% 72%,rgba(1,4,14,.80),rgba(1,4,14,.45) 45%,rgba(1,4,14,0) 72%)}
.label b{display:block;font-size:60px;line-height:1.45;font-weight:600}
.label i{display:block;font-style:normal;font-size:25px;letter-spacing:7px;color:#5cc3ff;padding-top:8px;margin-top:4px;
border-top:3px solid #5cc3ff;width:max-content}
.card{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;
background:radial-gradient(ellipse at center,rgba(2,5,16,.62),rgba(2,5,16,.25) 75%)}
.card i{font-style:normal;font-size:34px;letter-spacing:4px;color:#ff9a57;margin-bottom:14px}
.card b{font-size:92px;line-height:1.4;font-weight:700;max-width:1600px}
.card u{text-decoration:none;font-size:42px;line-height:1.5;color:#cfe0ff;margin-top:12px}"""


def finished(png):
    """True once Edge has completely written the picture and let go of it."""
    try:
        return png.read_bytes()[-8:-4] == b"IEND"
    except OSError:
        return False


def shot(edge, folder, item):
    kind, big, small, top = item["kind"], item["big"], item["small"], item.get("top", "")
    e = html.escape
    if kind == "card":
        body = f"<div class='card t'>{f'<i>{e(top)}</i>' if top else ''}<b>{e(big)}</b>{f'<u>{e(small)}</u>' if small else ''}</div>"
    else:
        body = f"<div class=shade></div><div class='{kind} t'><b>{e(big)}</b><i>{e(small)}</i></div>"
    page = f"<!doctype html><meta charset=utf-8><style>{CSS}</style>{body}"
    png = folder / f"{kind}_{hashlib.md5(page.encode()).hexdigest()[:10]}.png"
    item["png"] = str(png)
    if finished(png):
        return
    tmp = tempfile.mkdtemp(prefix="titles_")
    try:
        src = Path(tmp) / "p.html"
        src.write_text(page, encoding="utf-8")
        subprocess.run([str(edge), "--headless=new", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
                        f"--user-data-dir={tmp}\\u", "--default-background-color=00000000", "--window-size=1920,1080",
                        "--force-device-scale-factor=1", f"--screenshot={png}", src.as_uri()],
                       capture_output=True, timeout=90)
        for _ in range(300):                                     # Edge finishes in the background
            if finished(png):
                break
            time.sleep(0.1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)                   # Edge may still hold a cache file
    if not finished(png):
        sys.exit(f"Edge could not draw the title: {big}")
    im = Image.open(png).convert("RGBA")
    if im.size != (1920, 1080):
        im.crop((0, 0, 1920, 1080)).save(png)


def spoken_at(scene, narration, phrase):
    """Seconds from the start of the scene at which `phrase` is spoken."""
    pos = narration.find(phrase)
    if pos < 0:
        return None
    clean = lambda s: re.sub(r"[^\w\u0900-\u097F]", "", s)
    words = [w for w in scene["words"] if w[0].strip()]
    if not words:
        return pos / len(narration) * (scene["speech_end"] - scene["f0"]) / 24
    goal = len(clean(narration[:pos])) / max(1, len(clean(narration))) * sum(len(w[0]) for w in words)
    acc = 0
    for w in words:
        if acc + len(w[0]) / 2 >= goal:
            return w[1]
        acc += len(w[0])
    return words[-1][1]


def frame_overlay(path, picture_h=960):
    """Cinema bars + vignette on top of the picture."""
    W, H = 1920, 1080
    m = Image.new("L", (W // 4, H // 4), 150)
    ImageDraw.Draw(m).ellipse((-60, -40, W // 4 + 60, H // 4 + 40), fill=0)
    m = m.filter(ImageFilter.GaussianBlur(46)).resize((W, H), Image.BICUBIC)
    im = Image.merge("RGBA", [Image.new("L", (W, H), 0)] * 3 + [m])
    bar = (H - picture_h) // 2
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, W, bar - 1), fill=(0, 0, 0, 255))
    d.rectangle((0, H - bar, W, H), fill=(0, 0, 0, 255))
    im.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--edit", required=True)
    ap.add_argument("--script", default=str(ROOT / "stage1" / "documentary_script.json"))
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    edge = next((p for p in EDGE if p.exists()), None)
    if not edge:
        sys.exit("Microsoft Edge was not found; it is needed to draw the Hindi titles.")
    ed = json.loads(Path(args.edit).read_text(encoding="utf-8"))
    script = json.loads(Path(args.script).read_text(encoding="utf-8"))
    text = {s["scene_id"]: s["narration_text"] for a in script["acts"] for s in a["scenes"]}
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    fps, items = ed["fps"], []
    main_title, _, sub = script.get("title_hi", "धरती पर एक सितारा").partition(":")
    for num, act in sorted(ed["acts"].items()):
        title = re.sub(r"^अंक\s+\S+:\s*", "", act["title"])
        if num == "1":
            items.append(dict(kind="card", big=main_title.strip(), small=sub.strip(), start=act["start"] + 12, dur=int(3.9 * fps)))
        else:
            big, _, small = title.partition(":")
            items.append(dict(kind="card", top=f"अध्याय {num}", big=big.strip(), small=small.strip(),
                              start=act["start"] + 8, dur=int(4.0 * fps)))
    missing = []
    for sc in ed["scenes"]:
        busy = sc["f0"]
        for phrase, kind, big, small in CARDS.get(sc["id"], []):
            t = spoken_at(sc, text.get(sc["id"], ""), phrase)
            if t is None:
                missing.append(f"{sc['id']}: {phrase}")
                continue
            start = max(busy, sc["f0"] + round((t - 0.15) * fps))
            dur = round((4.8 if kind == "stat" else 4.2) * fps)
            items.append(dict(kind=kind, big=big, small=small, start=start, dur=dur))
            busy = start + dur + 4
    if ed["acts"].keys() >= {"6"}:
        items.append(dict(kind="card", big=main_title.strip(), small="देखने के लिए धन्यवाद",
                          start=ed["scenes"][-1]["speech_end"] + 14, dur=ed["frames"] - ed["scenes"][-1]["speech_end"] - 20))
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(lambda it: shot(edge, out, it), items))
    items.sort(key=lambda i: i["start"])
    for a, b in zip(items, items[1:]):
        a["dur"] = min(a["dur"], b["start"] - a["start"] - 2)
    frame_overlay(out / "frame.png")
    (out / "titles.json").write_text(json.dumps({"frame": str(out / "frame.png"), "items": items},
                                                ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[titles] {len(items)} titles ready" + (f"; phrase not found: {missing}" if missing else ""))


main()
