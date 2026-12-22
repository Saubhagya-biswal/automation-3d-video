# Building a Star on Earth: Inside the Tokamak Fusion Reactor

An 18-minute, 3D-animated YouTube documentary with **Hindi narration**, built by a
4-stage pipeline: Gemini writes the script, Blender builds, animates and renders
the reactor, and Blender's video editor assembles the final MP4.

Tested with **Blender 5.3.1** and **Python 3.14** on Windows 11.

## Make the film: one command

```bash
cd /d/my_automation_projects/automation-3d-video
python -m pip install -r stage1/requirements.txt
python make_film.py --test
python make_film.py
```

| Command | What you get |
|---|---|
| `python make_film.py --test` | `TEST_VIDEO.mp4`: a 20-second sample with voice, music and titles |
| `python make_film.py` | `FINAL_VIDEO.mp4` (1080p) and `FINAL_SUBTITLES_HINDI.srt` |
| `python make_film.py --status` | How much of the render is finished |

* Stop any time with **Ctrl+C** and run the same command again: finished frames are kept.
* It records the free Hindi voice (needs internet), builds the 3D scenes, draws the titles,
  composes the music, renders, and edits the video.
* If the graphics driver crashes, it throws away the bad frames and restarts by itself.
* It keeps Windows awake. Keep the laptop plugged in and the lid open, and close Blender first.
* Other voice: `python stage1/make_voiceover.py --voice hi-IN-SwaraNeural` (female), then
  change the default voice in that file.
* The voice comes from Microsoft Edge's read-aloud service through the unofficial `edge-tts`
  package. Check Microsoft's terms before earning money from the video, or put your own
  recordings in `voiceover/`.

Everything below describes the older step-by-step way. You only need it if you want to change something.

> **Which commands do I use?** Section 2 is written for **PowerShell**.
> If your terminal prompt shows `MINGW64` (**Git Bash**), follow
> [section 3 — Run with Git Bash](#3-run-with-git-bash-step-by-step) instead.

---

## Project structure

```
automation-3d-video\
├── README.md                          ← this guide
├── .env                               ← YOUR GEMINI API KEY goes here (never committed)
├── .env.example                       Key-free template of .env
├── .gitignore                         Keeps .env, renders, caches out of git
│
├── stage1\                            STAGE 1 — Hindi script with Gemini
│   ├── generate_script.py             Calls the Gemini API, writes the full 6-act script
│   ├── requirements.txt               Python packages: google-genai, pydantic
│   ├── sample_act1.json               Hand-written Act I example (not from Gemini)
│   └── documentary_script.json        ← created when you run generate_script.py
│
├── stage2\                            STAGE 2 — the 3D reactor (Blender)
│   ├── 01_build_tokamak.py            Geometry: solenoid, vessel + cutaway, 18 TF coils,
│   │                                  6 PF coils, plasma, field lines, Sun
│   ├── 02_materials_plasma.py         Shaders: brushed steel, copper, Nb3Sn blue, plasma
│   ├── 03_camera_and_lighting.py      World, lights, render settings (1920x1080, 24 fps)
│   ├── 04_animate_assembly.py         Act III exploded-view assembly
│   ├── run_all.py                     Runs 01→04 and saves the .blend
│   ├── tokamak_documentary.blend      ← the Blender scene (re-created by run_all.py)
│   ├── test_renders\                  Test frames from development
│   └── renders\                       ← created when you render (PNG frames, MP4)
│
├── stage3\                            STAGE 3 — shots from the script
│   ├── 05_build_shots_from_script.py  One camera per scene, voice-over sync, particle FX,
│   │                                  Act III retiming, subtitles, cue sheet
│   └── stage3_output\
│       ├── subtitles_hi.srt           Hindi subtitles for YouTube
│       └── cue_sheet.csv              Scene list for voice-over recording and editing
│
└── stage4\                            STAGE 4 — render and final video
    ├── 06_render_batch.py             Resumable batch renderer with ETA and benchmark
    ├── render_setup.py                Helper used by 06 (do not run directly)
    ├── 07_assemble_video.py           Frames + Hindi voice-over + music → MP4
    └── test_output\                   Test animatic from development
```

---

## 1. One-time installation

### 1.1 Blender
Already installed at `C:\Program Files\Blender Foundation\Blender 5.3\blender.exe`.
If yours is somewhere else, change that path in the commands below and pass
`--blender "<path>"` to `06_render_batch.py`.

### 1.2 Python packages (for the Gemini script only)
Open PowerShell **in the project folder** and run:

```powershell
pip install -r stage1\requirements.txt
```

Check that it worked:

```powershell
python -c "import google.genai; print('google-genai', google.genai.__version__)"
```

The Blender scripts need no packages: they use Blender's own built-in Python.

### 1.3 Gemini API key — where to keep it

The key goes in the **`.env` file in the project folder**
(`D:\my_automation_projects\automation-3d-video\.env`).

1. Go to **Google AI Studio** (aistudio.google.com), sign in, and click **Get API key → Create API key**.
2. Open `.env` in Notepad:

   ```powershell
   notepad .env
   ```

3. Replace `paste-your-key-here` with your key, so the line looks like
   `GEMINI_API_KEY=AIza...` (no spaces, no quotes needed). Save and close.

That's all: `generate_script.py` reads `.env` automatically and prints
`Using Gemini key AIza...xx` when it starts. If the key is missing it tells you
exactly which file to edit.

If `.env` is ever deleted, re-create it from the template:

```powershell
Copy-Item .env.example .env
```

**Keep the key secret.** `.env` is listed in `.gitignore`, so git never commits it.
Don't paste the key into chats, screenshots, or any other file. If it leaks,
delete it in AI Studio and create a new one.

*Alternative:* a Windows environment variable named `GEMINI_API_KEY` also works and
takes priority over `.env`.

---

## 2. Run the pipeline (PowerShell)

Using Git Bash? Skip to [section 3](#3-run-with-git-bash-step-by-step).

Run every command from the **project folder**
(`D:\my_automation_projects\automation-3d-video`).

### Step 1 — Generate the Hindi script with Gemini

```powershell
python stage1\generate_script.py --fact-check
```

* Creates `stage1\documentary_script.json` (6 acts, ~36 scenes, Hindi narration)
  and `stage1\documentary_script_factcheck.json` (claims to review).
* Takes a few minutes. Progress is printed per act. It saves after every act, so if
  it stops, run it again and it keeps the acts already done.
* Useful options:
  * `--acts 1 2` — only these acts
  * `--model <name>` — a different model. The default is `gemini-3.8-flash`; if your key can't use it, the script lists the models it can use
  * `--wpm 135` — narration speed in Hindi words per minute (default 140)
* **Read the fact-check file** and fix any flagged lines in the JSON before going on.

### Step 2 — Build the 3D reactor in Blender

```powershell
& "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" -b -P stage2\run_all.py
```

Creates `stage2\tokamak_documentary.blend`. Takes about 30 seconds.
(`-b` = run Blender in the background without opening a window, `-P` = run this Python script.)

### Step 3 — Build the shots from your script

```powershell
& "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" -b stage2\tokamak_documentary.blend -P stage3\05_build_shots_from_script.py -- --script stage1\documentary_script.json
```

* Adds one camera per scene, effects and visibility, and saves the .blend.
* Writes `stage3\stage3_output\subtitles_hi.srt` and `cue_sheet.csv`.
* **Always run Step 3 after Step 2.** If you run Step 2 again, run Step 3 again too.

**Preview it:** double-click `stage2\tokamak_documentary.blend`, then press **Space**
to play. The view switches camera at every scene.

### Step 4 — Record the Hindi voice-over (optional but recommended)

1. Open `stage3\stage3_output\cue_sheet.csv` in Excel: it lists every scene with its
   Hindi narration.
2. Record **one audio file per scene**, named by its `scene_id`:
   `A1_S01.wav`, `A1_S02.wav`, ... (`.mp3`, `.flac`, `.ogg`, `.m4a` also work).
   Put them all in one folder, for example `D:\vo_hindi`.
3. Run Step 3 again with `--audio`, so every scene's length follows the real recording:

```powershell
& "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" -b stage2\tokamak_documentary.blend -P stage3\05_build_shots_from_script.py -- --script stage1\documentary_script.json --audio D:\vo_hindi
```

### Step 5 — Quick test video (animatic)

Low resolution, every 6th frame. Takes about an hour for the whole film.

```powershell
python stage4\06_render_batch.py --quality animatic
```

```powershell
& "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" -b --factory-startup -P stage4\07_assemble_video.py -- --frames stage2\renders\animatic
```

Watch `stage2\renders\animatic.mp4` to check timing and shots before the long render.

### Step 6 — Final render (1080p)

Estimate the time first. It renders a few real frames:

```powershell
python stage4\06_render_batch.py --benchmark
```

Then render. On this laptop that's about **6.6 s per frame, so ~2 days** for 18 minutes:

```powershell
python stage4\06_render_batch.py
```

* You can stop it any time with **Ctrl+C**. Run the same command again to continue.
* To render in parts: `--act 1`, `--scene A3_S02 A3_S03` or `--range 1 5000`.
* Keep the laptop plugged in and set Windows to **never sleep** while rendering.

### Step 7 — Final MP4

```powershell
& "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" -b --factory-startup -P stage4\07_assemble_video.py -- --frames stage2\renders\final --music D:\music\bed.mp3
```

* Output: `stage2\renders\final.mp4` (H.264 + AAC, 1920x1080, 16:9), plus `final.blend`
  for adjusting the edit in Blender's Video Editing workspace.
* `--music` is optional. The music is looped, turned down under the narration and
  faded out at the end. **Use only music you have the rights to use on YouTube.**

### Step 8 — Upload to YouTube

Upload `final.mp4`, then add `stage3\stage3_output\subtitles_hi.srt` as the
**Hindi** subtitle track (YouTube Studio → Subtitles → Upload file → With timing).

---

## 3. Run with Git Bash (step by step)

Use this section if your terminal prompt shows **`MINGW64`** (Git Bash).
Git Bash needs **forward slashes** (`stage1/requirements.txt`): a backslash is an
escape character there, so `stage1\requirements.txt` becomes `stage1requirements.txt`.

### Step 0 — Open the project folder and name Blender

```bash
cd /d/my_automation_projects/automation-3d-video
BLENDER="/c/Program Files/Blender Foundation/Blender 5.3/blender.exe"
```

The `BLENDER` shortcut lasts only for this window: run that line again in every new Git Bash window.

### Step 1 — Install the Python packages (one time)

```bash
python -m pip install -r stage1/requirements.txt
python -c "import google.genai, pydantic; print('OK', google.genai.__version__, pydantic.__version__)"
```

✅ The second command prints `OK` and two version numbers.

### Step 2 — Put your Gemini API key in `.env` (one time)

```bash
notepad .env
```

Change the key line to `GEMINI_API_KEY=your-key` (no spaces, no quotes), then save and close.
Get the key from Google AI Studio (aistudio.google.com) → **Get API key**.

### Step 3 — Generate the Hindi script with Gemini (~5 min)

```bash
python stage1/generate_script.py --fact-check
```

✅ The first line reads `Using Gemini key AQ.A...xx | model gemini-3.8-flash`, followed by progress for each of the 6 acts.
✅ It creates `stage1/documentary_script.json` and `stage1/documentary_script_factcheck.json`.

* If it says **`Model ... is not available for your API key`**, it also prints the
  models your key can use. Run again with one of them:
  `python stage1/generate_script.py --fact-check --model <name>`
  (or add `GEMINI_MODEL=<name>` to `.env` to make it permanent).
* If it stops halfway, run the same command again: finished acts are kept.
* **Check the facts:** open `stage1/documentary_script_factcheck.json` and fix any
  line marked `incorrect` or `imprecise` in `documentary_script.json`.

### Step 4 — Build the 3D reactor (~30 s)

```bash
"$BLENDER" -b -P stage2/run_all.py
```

✅ The last line says `Saved .../stage2/tokamak_documentary.blend`.

### Step 5 — Build the shots, subtitles and cue sheet (~30 s)

```bash
"$BLENDER" -b stage2/tokamak_documentary.blend -P stage3/05_build_shots_from_script.py -- --script stage1/documentary_script.json
```

✅ It prints the number of shots and the film length, and writes
`stage3/stage3_output/subtitles_hi.srt` and `cue_sheet.csv`.

**Preview:** double-click `stage2/tokamak_documentary.blend`, then press **Space** in Blender to play.

### Step 6 — Record the Hindi voice-over (optional, recommended)

1. Open `stage3/stage3_output/cue_sheet.csv` in Excel: every scene with its Hindi text.
2. Record one file per scene, named `A1_S01.wav`, `A1_S02.wav`, ... into one folder,
   e.g. `D:\vo_hindi`.
3. Re-run Step 5 with the recordings, so each scene lasts as long as your voice:

```bash
"$BLENDER" -b stage2/tokamak_documentary.blend -P stage3/05_build_shots_from_script.py -- --script stage1/documentary_script.json --audio /d/vo_hindi
```

Without a voice-over, the video is silent unless you add music in Step 8 / Step 11.

### Step 7 — Render a quick test version (~1 hour)

```bash
python stage4/06_render_batch.py --quality animatic
```

✅ A live progress line with an ETA; frames go to `stage2/renders/animatic/`.

### Step 8 — Turn the test into an MP4 (~1 min)

```bash
"$BLENDER" -b --factory-startup -P stage4/07_assemble_video.py -- --frames stage2/renders/animatic
```

✅ Creates `stage2/renders/animatic.mp4`. **Watch it** to check timing, shots and
voice sync. To change something, edit the script JSON, then repeat Steps 5, 7 and 8.

### Step 9 — Estimate the final render time (~1 min)

```bash
python stage4/06_render_batch.py --benchmark
```

On the development laptop: ~6.6 s per frame, i.e. **about 2 days** for 18 minutes.

### Step 10 — Final render, 1080p (~2 days)

Plug the laptop in and set **Windows → Power → Sleep: Never**. Then:

```bash
python stage4/06_render_batch.py
```

* Stop any time with **Ctrl+C**; run the same command again to continue where it stopped.
* Or render one act at a time: `python stage4/06_render_batch.py --act 1`, then `--act 2`, ...

✅ It ends with `Missing frames: 0`. Frames are in `stage2/renders/final/`.

### Step 11 — Make the final video (~10–20 min)

```bash
"$BLENDER" -b --factory-startup -P stage4/07_assemble_video.py -- --frames stage2/renders/final
```

With background music (only music you may use on YouTube):

```bash
"$BLENDER" -b --factory-startup -P stage4/07_assemble_video.py -- --frames stage2/renders/final --music /d/music/bed.mp3
```

✅ **Your finished video:** `stage2/renders/final.mp4` (1920×1080, H.264, Hindi voice-over).

### Step 12 — Upload to YouTube

1. Upload `stage2/renders/final.mp4`.
2. YouTube Studio → **Subtitles → Add language: Hindi → Upload file → With timing**
   → choose `stage3/stage3_output/subtitles_hi.srt`.

| # | What | Time |
|---|---|---|
| 1–2 | Install packages, add key | once |
| 3 | Gemini Hindi script | ~5 min |
| 4–5 | Build reactor + shots | ~1 min |
| 6 | Record voice-over | your time |
| 7–8 | Test video (animatic) | ~1 hour |
| 9–10 | Final render | ~2 days |
| 11 | Final MP4 | ~15 min |
| 12 | Upload + subtitles | — |

---

### Faster render options

Measured on the development laptop (Intel graphics, EEVEE) with the real 18-minute script:

| `--quality` | Size | Time per frame | Whole film | Look |
|---|---|---|---|---|
| `final` (default) | 1920×1080, 64 samples | ~12 s | **~4 days** | Cleanest |
| `fast` | 1920×1080, 16 samples | ~6 s | ~2 days | Sharp but visibly grainy on metal |
| `hd720` | 1280×720, 32 samples | ~3 s | **~22 hours** | Clean, slightly softer. **Best trade-off** |
| `preview` | 960×540, 16 samples | ~1.5 s | ~11 hours | Soft and grainy |

Example: `python stage4/06_render_batch.py --quality hd720`, then assemble with
`--frames stage2/renders/hd720`. Re-measure on your PC with `--benchmark --quality <name>`.

## Quick reference

| What | Command (from the project folder) |
|---|---|
| Install packages | `pip install -r stage1\requirements.txt` |
| Add API key | `notepad .env` → `GEMINI_API_KEY=<your key>` |
| Hindi script | `python stage1\generate_script.py --fact-check` |
| Build reactor | `blender -b -P stage2\run_all.py` |
| Build shots | `blender -b stage2\tokamak_documentary.blend -P stage3\05_build_shots_from_script.py -- --script stage1\documentary_script.json [--audio D:\vo_hindi]` |
| Test video | `python stage4\06_render_batch.py --quality animatic` then `07_assemble_video.py -- --frames stage2\renders\animatic` |
| Final render | `python stage4\06_render_batch.py` |
| Final MP4 | `blender -b --factory-startup -P stage4\07_assemble_video.py -- --frames stage2\renders\final` |

In the table, `blender` means `& "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"` in PowerShell,
or `"$BLENDER"` in Git Bash (see section 3, Step 0). In Git Bash, also use `/` instead of `\` in paths.

## Troubleshooting

| Problem | Fix |
|---|---|
| `No Gemini API key found. Open ...\.env` | Put your key in `.env` (section 1.3) and save the file. |
| `google-genai is not installed` | `pip install -r stage1\requirements.txt` |
| `Model ... is not available for your API key` | Pick one from the list the script prints and add `--model <name>`, or set `GEMINI_MODEL=<name>` in `.env`. |
| `Collection 'TOKAMAK' not found` / `Run Stage 2 first` | Run Step 2 before Step 3. |
| Rendering stopped or the PC restarted | Run the same `06_render_batch.py` command again: it resumes. |
| `frames missing` in Step 7 | Finish rendering, or add `--allow-missing` to hold the previous frame. |
| Hindi text looks broken in Excel | Open `cue_sheet.csv` by double-clicking it (it is saved as UTF-8 with BOM). |
