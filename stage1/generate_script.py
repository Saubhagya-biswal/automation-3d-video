"""
Stage 1 - Documentary script generator
"Building a Star on Earth: Inside the Tokamak Fusion Reactor"

Uses the google-genai SDK to expand a 6-act outline into an ~18-minute
HINDI (Devanagari) narration script (~2,500 Hindi words @ 140 WPM), returned as structured JSON that
the Blender pipeline (Stage 2) can consume directly.

Design choices
--------------
* One Gemini call PER ACT (not one giant call). Keeps every response well under
  output-token limits, lets us enforce a word budget per act, and lets us retry
  a single act without regenerating the film.
* Structured output via a Pydantic schema -> Gemini returns validated JSON.
  `camera_angle` and `visible_components` are closed enums, so every value maps
  1:1 to a camera path / object name in the Blender scripts.
* Continuity: the closing narration of act N is passed into the prompt for
  act N+1 so transitions read as one film.
* Optional fact-check pass (--fact-check): a second, low-temperature call that
  audits every numeric/scientific claim in the act and reports corrections.
* Durations are derived from Hindi word count (140 WPM) after generation, so the
  timeline always matches what the narrator will actually say.

Usage
-----
    pip install -r requirements.txt
    Put your key in the project's .env file:  GEMINI_API_KEY=your-key
    (or set the GEMINI_API_KEY environment variable, which takes priority)
    python generate_script.py                      # all 6 acts
    python generate_script.py --acts 1             # Act I only
    python generate_script.py --acts 3 4 --fact-check
    python generate_script.py --model gemini-3.8-flash --out my_script.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

PROJECT_DIR = Path(__file__).resolve().parent.parent
PLACEHOLDER_KEY = "paste-your-key-here"


def load_dotenv(*paths: Path) -> list[Path]:
    """Minimal .env reader (no extra package): KEY=value lines, # comments, optional quotes.
    Real environment variables win over the file, so a key set in Windows still works."""
    loaded = []
    for path in paths:
        if not path.is_file():
            continue
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.removeprefix("export ").partition("=")
            key, value = key.strip(), value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            else:
                value = value.split(" #", 1)[0].strip()      # inline comment
            if key and key not in os.environ:
                os.environ[key] = value
        loaded.append(path)
    return loaded


# Project-root .env first, then stage1\.env (same key in both: the first one wins).
ENV_FILES = load_dotenv(PROJECT_DIR / ".env", Path(__file__).resolve().parent / ".env")

try:
    from google import genai
    from google.genai import errors as genai_errors
    from google.genai import types
except ImportError:  # pragma: no cover
    sys.exit("google-genai is not installed. Run:  pip install -r requirements.txt")


# --------------------------------------------------------------------------- #
# Global production constants
# --------------------------------------------------------------------------- #
TITLE = "Building a Star on Earth: Inside the Tokamak Fusion Reactor"
TITLE_HI = "धरती पर एक सितारा: टोकामैक फ़्यूज़न रिएक्टर के अंदर"
# Hindi narration pace. Hindi has many short function words (का, के, में, है),
# so the same content runs ~5-10% more words than English; documentary Hindi VO
# typically lands around 135-150 WPM. Override with --wpm after timing a test read.
WPM = 140
TOTAL_SECONDS = 18 * 60         # 1080 s
DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")   # override: --model or GEMINI_MODEL in .env
WORD_TOLERANCE = 0.12           # +/-12% of an act's word budget before retry
MAX_RETRIES = 3


# --------------------------------------------------------------------------- #
# Controlled vocabularies (shared contract with the Blender pipeline)
# --------------------------------------------------------------------------- #
class CameraAngle(str, Enum):
    """Each value is a named Bezier camera path built in 03_camera_and_lighting.py."""
    WIDE_ORBIT = "wide_orbit"                    # slow 360 orbit, full reactor in frame
    SLOW_PUSH_IN = "slow_push_in"                # dolly from wide toward cutaway
    CUTAWAY_INTERIOR = "cutaway_interior"        # through the 90-degree wedge, inside vessel
    TOP_DOWN = "top_down"                        # bird's-eye, shows radial TF coil array
    LOW_HERO = "low_hero"                        # low angle looking up the central solenoid
    MACRO_CLOSEUP = "macro_closeup"              # tight shot on a coil / surface detail
    TRACKING_FIELD_LINE = "tracking_field_line"  # camera rides along a helical field line
    EXPLODED_VIEW = "exploded_view"              # wide 3/4 view for the Act III assembly
    COSMIC_WIDE = "cosmic_wide"                  # space / Sun shots, no reactor


class Component(str, Enum):
    """Each value is a Blender collection name created in 01_build_tokamak.py."""
    CENTRAL_SOLENOID = "central_solenoid"
    VACUUM_VESSEL = "vacuum_vessel"
    TOROIDAL_FIELD_COILS = "toroidal_field_coils"
    POLOIDAL_FIELD_COILS = "poloidal_field_coils"
    PLASMA_CORE = "plasma_core"
    MAGNETIC_FIELD_LINES = "magnetic_field_lines"
    SUN_SPHERE = "sun_sphere"          # emissive sphere for cosmic shots
    PARTICLE_FX = "particle_fx"        # D/T nuclei, neutrons, fusion flashes
    TEXT_OVERLAY = "text_overlay"      # on-screen numbers / labels (comp stage)


class Scene(BaseModel):
    scene_id: str = Field(description="Format 'A{act}_S{nn}', e.g. 'A1_S01'.")
    duration_seconds: float = Field(description="Estimated narration length in seconds at the target WPM.")
    narration_text: str = Field(description="Exact Hindi voiceover text in Devanagari script. Spoken Hindi, no stage directions.")
    camera_angle: CameraAngle
    visible_components: list[Component] = Field(description="Every object visible in frame.")
    visual_mood: str = Field(description="Short art-direction note: lighting, colour, motion, emotion (max ~25 words).")


class ActScript(BaseModel):
    act_number: int
    act_title: str = Field(description="Act title in Hindi (Devanagari).")
    scenes: list[Scene]


class ClaimCheck(BaseModel):
    scene_id: str
    claim: str
    verdict: str = Field(description="One of: correct, imprecise, incorrect.")
    correction: str = Field(description="Corrected Hindi wording (Devanagari) if not 'correct', else empty string.")
    source_hint: str = Field(description="Where a researcher can verify it (organisation / paper / year).")


class FactCheckReport(BaseModel):
    act_number: int
    checks: list[ClaimCheck]


# --------------------------------------------------------------------------- #
# The 6-act outline (durations sum to 1080 s)
# --------------------------------------------------------------------------- #
ACTS: list[dict] = [
    {
        "number": 1,
        "title": "A Star in a Bottle",
        "seconds": 150,
        "beats": [
            "Cold open in space: the Sun, 15 million degrees C at its core, fusing ~600 million tonnes of hydrogen every second.",
            "Gravity is the Sun's confinement system; on Earth we have no star-sized gravity, so we must cheat.",
            "The promise: fuel from seawater (deuterium) and lithium (tritium), no CO2, no long-lived high-level waste, no runaway chain reaction.",
            "Reveal the machine: a tokamak - from the Russian acronym for 'toroidal chamber with magnetic coils' - first proven in the Soviet Union in the late 1960s.",
            "Thesis: to build a star on Earth we must make something ten times hotter than the Sun's core - and hold it without touching it.",
        ],
        "suggested_cameras": ["cosmic_wide", "slow_push_in", "wide_orbit"],
    },
    {
        "number": 2,
        "title": "The Physics of 150 Million Degrees",
        "seconds": 180,
        "beats": [
            "Fusion basics: deuterium + tritium -> helium-4 (3.5 MeV) + neutron (14.1 MeV), 17.6 MeV total; E = mc^2.",
            "The Coulomb barrier: nuclei repel; the Sun relies on density and quantum tunnelling, we compensate with ~150 million degrees C.",
            "At these temperatures matter becomes plasma - the fourth state - electrically charged, so it can be steered by magnetic fields.",
            "The Lawson criterion / triple product: temperature x density x confinement time must exceed a threshold.",
            "No material wall survives; the answer is a magnetic bottle shaped like a doughnut - the torus.",
        ],
        "suggested_cameras": ["macro_closeup", "cutaway_interior", "slow_push_in"],
    },
    {
        "number": 3,
        "title": "Anatomy of a Tokamak",
        "seconds": 210,
        "beats": [
            "Exploded-view assembly, component by component, using ITER-class dimensions as the reference design.",
            "Vacuum vessel: a hollow steel torus, major radius 6.2 m, minor radius 2.0 m; ultra-high vacuum, first line of defence.",
            "Toroidal field coils: 18 D-shaped niobium-tin superconducting magnets, cooled with liquid helium to about 4 kelvin (-269 C).",
            "Central solenoid: the reactor's heart, a tall stack of coils that drives the plasma current like a transformer.",
            "Poloidal field coils: 6 horizontal rings that shape, position and stabilise the plasma.",
            "Final assembled reveal: cryostat-scale machine, magnets colder than space surrounding a plasma hotter than the Sun.",
        ],
        "suggested_cameras": ["exploded_view", "low_hero", "top_down", "macro_closeup"],
    },
    {
        "number": 4,
        "title": "The Magnetic Bottle",
        "seconds": 180,
        "beats": [
            "Charged particles spiral (gyrate) around magnetic field lines; a straight field leaks at the ends, so close it into a ring.",
            "A purely toroidal field causes particle drift; the plasma current adds a poloidal field, twisting lines into helices.",
            "Helical field lines form nested magnetic surfaces - the plasma is confined on these invisible shells.",
            "Instabilities: kinks, edge-localised modes (ELMs), disruptions - the plasma constantly tries to escape.",
            "Real-time control: sensors and poloidal coils react in milliseconds; AI-driven control is now being tested.",
        ],
        "suggested_cameras": ["tracking_field_line", "cutaway_interior", "wide_orbit"],
    },
    {
        "number": 5,
        "title": "Lighting the Fire",
        "seconds": 180,
        "beats": [
            "Heating stage 1: ohmic heating from the plasma current itself - effective only up to a point.",
            "Heating stage 2: neutral beam injection - fast neutral atoms fired into the plasma.",
            "Heating stage 3: radio-frequency waves (ion and electron cyclotron) - a microwave oven for plasma.",
            "Milestones: JET's 69 megajoule record (2023, announced 2024); the energy-gain factor Q; ITER's goal of Q = 10 (500 MW out for 50 MW of heating).",
            "Burning plasma: when alpha particles from fusion keep the plasma hot on their own.",
        ],
        "suggested_cameras": ["cutaway_interior", "macro_closeup", "slow_push_in"],
    },
    {
        "number": 6,
        "title": "The Road to the Grid",
        "seconds": 180,
        "beats": [
            "The neutron problem: 14 MeV neutrons carry 80% of the energy - captured in a blanket as heat, which drives turbines.",
            "Breeding tritium from lithium inside the blanket - a reactor must make its own fuel.",
            "Materials that survive years of neutron bombardment; remote handling and maintenance.",
            "Global race: ITER in France, compact high-field designs using high-temperature superconductors, national DEMO programmes.",
            "Closing: we are learning to do what every star does - hold the fire, and bring it home. Return to the opening image of the Sun.",
        ],
        "suggested_cameras": ["macro_closeup", "top_down", "wide_orbit", "cosmic_wide"],
    },
]


# --------------------------------------------------------------------------- #
# Prompts
# --------------------------------------------------------------------------- #
def system_instruction() -> str:
    """Built at call time so --wpm is reflected."""
    return f"""You are the head writer of a premium science documentary channel
(tone: awe-inspiring but rigorous, in the spirit of high-end broadcast science documentaries).
You are writing "{TITLE_HI}" ("{TITLE}"), an 18-minute fully 3D-animated documentary
for a HINDI-speaking YouTube audience.

Language rules (strict):
- narration_text, act_title and fact-check corrections are written ONLY in Hindi, Devanagari script.
  No Roman-script Hindi, no English sentences.
- Register: clear, natural, documentary Hindi (like a quality Hindi science broadcast) - not overly
  Sanskritised, not casual Hinglish. Prefer everyday Hindi words (ऊर्जा, तापमान, चुंबकीय क्षेत्र, ईंधन).
- Technical terms with no common Hindi equivalent are transliterated into Devanagari:
  टोकामैक, प्लाज़्मा, फ़्यूज़न, ड्यूटेरियम, ट्रिटियम, सुपरकंडक्टर, न्यूट्रॉन, सोलेनॉइड.
  On first use of a key term you may add a short Hindi explanation.
- Write numbers as spoken Hindi words (e.g. "पंद्रह करोड़ डिग्री सेल्सियस", "छह सौ करोड़") so the
  narrator/TTS reads them correctly. Use Indian number words (लाख, करोड़) where natural.
- Use the Devanagari danda (।) to end sentences.
- visual_mood stays in ENGLISH (it is for the 3D artist). All enum values stay in English.

Writing rules:
- Narration is spoken aloud by one narrator at about {WPM} Hindi words per minute. Write for the ear:
  short-to-medium sentences, concrete imagery, rhythm, occasional rhetorical questions.
- Scientific accuracy is mandatory. Use well-established figures only. When a figure is uncertain
  or schedule-dependent, phrase it carefully ("is designed to", "aims to"). Never invent quotes,
  people, or results.
- Use metric units; give temperatures in degrees Celsius (kelvin only for cryogenics).
- No stage directions, sound cues, or speaker labels inside narration_text.
- Each scene is one continuous shot of 15-40 seconds of narration.
- camera_angle must be chosen from the allowed enum; vary it - never use the same angle for more
  than two consecutive scenes.
- visible_components lists only objects actually in frame (the reactor model has: central_solenoid,
  vacuum_vessel, toroidal_field_coils, poloidal_field_coils, plasma_core, magnetic_field_lines;
  plus sun_sphere, particle_fx, text_overlay for non-reactor visuals).
- visual_mood is a concise art-direction note for the 3D artist (lighting, palette, motion, emotion).
"""


def build_act_prompt(act: dict, previous_closing: str | None) -> str:
    target_words = round(act["seconds"] / 60 * WPM)
    n_scenes = max(4, round(act["seconds"] / 30))
    beats = "\n".join(f"  - {b}" for b in act["beats"])
    continuity = (
        f'\nThe previous act ended with this narration (continue seamlessly from it, do not repeat it):\n"""{previous_closing}"""\n'
        if previous_closing else
        "\nThis is the opening act: begin with a striking cold open that hooks the viewer in the first 10 seconds.\n"
    )
    return f"""Write ACT {act['number']} of 6 (working English title: "{act['title']}"; give it a Hindi act_title).

Target length: {act['seconds']} seconds = about {target_words} words of narration in total
of Hindi narration in Devanagari (stay within +/-10%). Split it into about {n_scenes} scenes.
Scene ids must be A{act['number']}_S01, A{act['number']}_S02, ...
Preferred camera angles for this act (others allowed): {', '.join(act['suggested_cameras'])}.

Story beats to cover, in order:
{beats}
{continuity}
For duration_seconds, use (word count of narration_text / {WPM}) * 60, rounded to one decimal.
Return act_number={act['number']}. The outline above is in English; the narration must be in Hindi.
"""


def build_fact_check_prompt(act_script: ActScript) -> str:
    body = "\n".join(f"[{s.scene_id}] {s.narration_text}" for s in act_script.scenes)
    return f"""You are a fusion-physics fact checker (plasma physics PhD level).
Audit every factual, numeric, historical or technical claim in the narration below.
Mark each as correct, imprecise, or incorrect. For anything not 'correct', give corrected wording
in Hindi (Devanagari) that keeps the narration's rhythm. Include a short source_hint (e.g. "ITER Organization", "EUROfusion 2024",
"NASA Sun fact sheet"). Do not flag stylistic choices.

Act {act_script.act_number}: {act_script.act_title}
{body}
"""


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def word_count(text: str) -> int:
    # Whitespace split: Python's \w does not match Devanagari vowel signs (matras),
    # so a regex would split one Hindi word into several. Ignore lone punctuation.
    return sum(1 for tok in text.split() if re.search(r"[^\s\u0964\u0965,.;:!?\"'()-]", tok))


def normalise_durations(act: ActScript) -> None:
    """Overwrite model-estimated durations with exact WPM-based ones."""
    for s in act.scenes:
        s.duration_seconds = round(word_count(s.narration_text) / WPM * 60, 1)


def call_structured(client: genai.Client, model: str, prompt: str, schema, temperature: float):
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction(),
            temperature=temperature,
            response_mime_type="application/json",
            response_schema=schema,
        ),
    )
    if response.parsed is not None:
        return response.parsed
    # Fallback: parse raw text if the SDK could not hydrate the model.
    return schema.model_validate_json(response.text)


class FatalAPIError(RuntimeError):
    """An API error that retrying cannot fix (bad key, unknown model, bad request)."""
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def usable_models(client) -> list[str]:
    """Model ids this API key can call with generateContent."""
    try:
        return sorted(m.name.removeprefix("models/") for m in client.models.list()
                      if "generateContent" in (m.supported_actions or []))
    except Exception:
        return []


def explain_fatal(client, err: FatalAPIError, model: str) -> str:
    text = str(err)
    if err.code == 404:
        models = usable_models(client)
        listing = "\n".join(f"    {m}" for m in models) or "    (could not list models)"
        return (f"\nModel '{model}' is not available for your API key.\n"
                f"Models your key can use:\n{listing}\n\n"
                f"Run again with one of them, e.g.  python stage1/generate_script.py --model <name>\n"
                f"or set it permanently in .env:     GEMINI_MODEL=<name>")
    if err.code in (401, 403) or "API key" in text or "API_KEY" in text:
        return ("\nGoogle rejected the API key. Check GEMINI_API_KEY in .env (no spaces or quotes), "
                "or create a new key in Google AI Studio.\n" + text)
    return f"\nGemini API error {err.code}:\n{text}"


def generate_act(client, model: str, act: dict, previous_closing: str | None) -> ActScript:
    target_words = act["seconds"] / 60 * WPM
    prompt = build_act_prompt(act, previous_closing)
    last_err = None
    draft = None                           # best usable draft so far (word count slightly off)
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            result: ActScript = call_structured(client, model, prompt, ActScript, temperature=0.8)
            normalise_durations(result)
            words = sum(word_count(s.narration_text) for s in result.scenes)
            drift = (words - target_words) / target_words
            print(f"  Act {act['number']} attempt {attempt}: {len(result.scenes)} scenes, "
                  f"{words} words (target {target_words:.0f}, drift {drift:+.0%})")
            if abs(drift) <= WORD_TOLERANCE:
                return result
            draft = result
            direction = "shorter" if drift > 0 else "longer"
            prompt += (f"\n\nYour previous draft was {words} words; the target is {target_words:.0f}. "
                       f"Rewrite the whole act {direction}, keeping the same beats.")
            last_err = f"word count drift {drift:+.0%}"
        except genai_errors.ClientError as e:
            if e.code != 429:              # 4xx other than rate limit: retrying won't help
                raise FatalAPIError(e.code, str(e)) from e
            last_err = e
            wait = 30 * attempt
            print(f"  Act {act['number']} attempt {attempt}: rate limited; waiting {wait}s")
            time.sleep(wait)
        except (ValidationError, ValueError, json.JSONDecodeError) as e:
            last_err = e
            print(f"  Act {act['number']} attempt {attempt}: invalid JSON ({e}); retrying")
        except Exception as e:  # network / server errors
            last_err = e
            wait = 5 * attempt
            print(f"  Act {act['number']} attempt {attempt}: API error ({e}); retrying in {wait}s")
            time.sleep(wait)
    if draft is not None:                  # always keep a usable draft
        print(f"  WARNING: Act {act['number']} kept despite {last_err}")
        return draft
    raise RuntimeError(f"Act {act['number']} failed after {MAX_RETRIES} attempts: {last_err}")


def fact_check_act(client, model: str, act_script: ActScript) -> FactCheckReport:
    return call_structured(client, model, build_fact_check_prompt(act_script),
                           FactCheckReport, temperature=0.1)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> None:
    global WPM
    ap = argparse.ArgumentParser(description=f"Generate the script for '{TITLE}'.")
    ap.add_argument("--acts", type=int, nargs="+", default=[1, 2, 3, 4, 5, 6],
                    help="Act numbers to generate (default: all).")
    ap.add_argument("--model", default=DEFAULT_MODEL, help=f"Gemini model id (default: {DEFAULT_MODEL}).")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "documentary_script.json"),
                    help="Output JSON path (default: stage1\\documentary_script.json).")
    ap.add_argument("--wpm", type=float, default=WPM, help=f"Narration pace in Hindi words/min (default: {WPM}).")
    ap.add_argument("--fact-check", action="store_true", help="Run a fact-check pass on every act.")
    args = ap.parse_args()
    WPM = args.wpm

    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key or key == PLACEHOLDER_KEY:
        where = ", ".join(str(p) for p in ENV_FILES) or str(PROJECT_DIR / ".env")
        sys.exit(f"No Gemini API key found. Open {where} and replace "
                 f"'{PLACEHOLDER_KEY}' with your key (GEMINI_API_KEY=...), then run again.")
    print(f"Using Gemini key {key[:4]}...{key[-2:]} | model {args.model}")

    client = genai.Client()  # reads the API key from the environment
    out_path = Path(args.out)

    # Resume support: keep acts already generated in an existing output file.
    existing = {}
    if out_path.exists():
        try:
            existing = {a["act_number"]: a for a in json.loads(out_path.read_text("utf-8"))["acts"]}
        except (KeyError, json.JSONDecodeError):
            existing = {}

    acts_out: dict[int, dict] = dict(existing)
    fact_checks: list[dict] = []
    previous_closing = None

    for act in ACTS:
        n = act["number"]
        if n not in args.acts:
            if n in acts_out:  # still use it for continuity
                previous_closing = acts_out[n]["scenes"][-1]["narration_text"]
            continue
        print(f"Generating Act {n}: {act['title']} ...")
        try:
            act_script = generate_act(client, args.model, act, previous_closing)
        except FatalAPIError as e:
            sys.exit(explain_fatal(client, e, args.model))
        acts_out[n] = act_script.model_dump(mode="json")
        previous_closing = act_script.scenes[-1].narration_text

        if args.fact_check:
            print(f"  Fact-checking Act {n} ...")
            try:
                report = fact_check_act(client, args.model, act_script)
            except genai_errors.ClientError as e:
                sys.exit(explain_fatal(client, FatalAPIError(e.code, str(e)), args.model))
            flagged = [c for c in report.checks if c.verdict.lower() != "correct"]
            print(f"  {len(report.checks)} claims checked, {len(flagged)} flagged")
            fact_checks.append(report.model_dump(mode="json"))

        # Save after every act so a crash never loses work.
        ordered = [acts_out[k] for k in sorted(acts_out)]
        total_s = sum(s["duration_seconds"] for a in ordered for s in a["scenes"])
        total_w = sum(word_count(s["narration_text"]) for a in ordered for s in a["scenes"])
        out_path.write_text(json.dumps({
            "title": TITLE,
            "title_hi": TITLE_HI,
            "language": "hi",
            "model": args.model,
            "words_per_minute": WPM,
            "total_words": total_w,
            "total_duration_seconds": round(total_s, 1),
            "acts": ordered,
        }, indent=2, ensure_ascii=False), encoding="utf-8")

    if fact_checks:
        fc_path = out_path.with_name(out_path.stem + "_factcheck.json")
        fc_path.write_text(json.dumps(fact_checks, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Fact-check report -> {fc_path}")

    data = json.loads(out_path.read_text("utf-8"))
    print(f"\nDone -> {out_path}  |  {data['total_words']} words, "
          f"{data['total_duration_seconds'] / 60:.1f} min (target {TOTAL_SECONDS / 60:.0f} min)")


if __name__ == "__main__":
    main()
