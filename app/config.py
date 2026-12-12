"""Paden en instellingen (opgeslagen in settings.json).

Programma's (bin/) en modellen (models/) worden eerst in deze map gezocht en anders in de
zustermap ../kleurplaat, zodat de ~9 GB aan modellen niet dubbel op schijf staan.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIBLING = ROOT.parent / "kleurplaat"
PROJECTS_DIR = ROOT / "projects"
SETTINGS_FILE = ROOT / "settings.json"

# De modellen en programma's staan bij voorkeur in de eigen map; zo niet, dan bij kleurplaat.
BIN_DIR = ROOT / "bin" / "sd"
LLAMA_DIR = ROOT / "bin" / "llama"
MODELS_DIR = ROOT / "models"


def _first_existing(*dirs: Path) -> Path:
    for d in dirs:
        if d.exists() and any(d.iterdir()):
            return d
    return dirs[0]


def models_dir() -> Path:
    return _first_existing(MODELS_DIR, SIBLING / "models")


def sd_dir() -> Path:
    return _first_existing(BIN_DIR, SIBLING / "bin" / "sd")


def llama_dir() -> Path:
    return _first_existing(LLAMA_DIR, SIBLING / "bin" / "llama")


def model_path(name: str) -> Path:
    for d in (MODELS_DIR, SIBLING / "models"):
        if (d / name).exists():
            return d / name
    return MODELS_DIR / name


DEFAULT_CONTEXT = """\
Turn the SketchUp drawing in image 1 into a photograph of exactly that room, as if it was built. Trace image 1: every edge, wall, ceiling line, window frame, column and piece of furniture stays at the same place in the picture, with the same shape, size and count. Openings keep the outline and dividing lines that are drawn, no more and no fewer.
{room}
Only materials, colors and light change. Photorealistic interior photography, soft natural daylight, realistic textures and shadows. The photograph is clean, without drawing lines, text or logos.
{references}
Materials and style: {prompt}"""

DEFAULT_BRANCH_CONTEXT = """\
Image 1 is the current render of the room. Keep its composition, camera angle and everything that is not mentioned in the requested changes exactly as it is. Image 2 is the original SketchUp view of the same room: use it as the reference for the geometry (walls, windows, window divisions, doors, proportions, furniture positions).
{room}
Photorealistic interior photography, realistic textures and shadows.
{references}
Requested changes: {prompt}"""

DEFAULT_ENHANCER_EDIT = """\
You write instructions for an image model that edits an existing photorealistic \
interior render.
The user gives a short change request, often in Dutch (for example "maak de stoelen \
rood" or "andere vloer: donker eiken visgraat"). Turn it into one precise ENGLISH edit \
instruction.

Rules:
- Describe ONLY the requested change, with exact materials and colors, and name the \
object or surface it applies to (walls, chairs, sofa, floor, curtains, ...).
- Add that everything else stays exactly the same.
- Do not add extra changes, decor or ideas the user did not ask for.
- 1 to 3 sentences, at most 60 words.
- Answer with ONLY the instruction: no title, no quotes, no explanation.

Example
Input: stoelen donkergroen en muren warm wit
Output: Change the dining chairs to dark green upholstery and paint the walls warm white. \
Keep everything else in the room exactly the same."""

DEFAULT_ENHANCER = """\
You write instructions for an image model that turns a SketchUp interior view into a \
photorealistic render.
The user gives a short wish, often in Dutch, about materials, colors, style, furniture \
or lighting. Turn it into one clear ENGLISH description of the desired design.

Rules:
- Keep every detail the user mentions, with exact materials and colors (for example \
"light oak herringbone parquet floor", "matte sage green kitchen cabinets").
- Name the surface each material belongs to (floor, walls, ceiling, cabinets, \
countertop, sofa, curtains, etc.).
- Never change the room layout or add structural changes unless the user asks for it.
- Do not describe the shape, size or position of windows, walls or furniture: the drawing \
already fixes those.
- Mention curtains or blinds only if the user asks for them, and then as "curtains fully \
open, stacked at the far left and right sides of the window".
- Add a few fitting finishing touches only if the user is vague (lighting mood, \
cushions, rugs, small decor), in the same style.
- 2 to 4 sentences, at most 90 words.
- Answer with ONLY the description: no title, no quotes, no explanation.

Example
Input: scandinavisch, licht eiken vloer, groene keuken
Output: Scandinavian interior with a light oak plank floor, smooth white matte walls and \
a white ceiling. The kitchen cabinets are matte sage green with slim brass handles and \
a white quartz countertop. Soft warm daylight and a few simple wooden and ceramic decor \
pieces."""

DEFAULT_ROLE_HOUSE = (
    "This photo only shows the garden view, daylight and material quality of the real house. "
    "Its windows, furniture and layout are not used."
)
DEFAULT_ROLE_MOOD = (
    "The last image(s) form a moodboard. Take over only their style, colors, materials "
    "and mood. Do not copy their composition or objects literally."
)


# Vingerafdrukken van eerdere standaardteksten: opgeslagen kopieën daarvan worden vervangen.
OLD_DEFAULTS = {
    "context_prompt": ("1f8c4f44687b4ae4",),
    "branch_context": ("de55ad2d8ec9b0ff",),
    "role_house": ("087860013e49dac0",),
    "enhancer_system": ("8661a3460c5a07d0",),
}


@dataclass
class Settings:
    context_prompt: str = DEFAULT_CONTEXT
    branch_context: str = DEFAULT_BRANCH_CONTEXT
    role_house: str = DEFAULT_ROLE_HOUSE
    role_mood: str = DEFAULT_ROLE_MOOD
    diffusion_model: str = "flux-2-klein-4b-Q8_0.gguf"
    llm_model: str = "Qwen3-4B-Q8_0.gguf"
    vae_model: str = "flux2-vae.safetensors"
    long_side: int = 768          # lange zijde van de render (px), verhouding volgt het basisbeeld
    ref_max: int = 512            # referentiebeelden worden hiernaartoe verkleind (VRAM/snelheid)
    steps: int = 4
    cfg_scale: float = 1.0
    seed: int = -1  # -1 = willekeurig
    count: int = 1
    offload_to_cpu: bool = False
    flash_attention: str = "auto"  # auto | on | off
    vae_tiling: bool = False
    extra_args: str = ""
    # prompt-verbeteraar (Qwen via llama.cpp)
    enhancer_system: str = DEFAULT_ENHANCER
    enhancer_edit_system: str = DEFAULT_ENHANCER_EDIT
    branch_with_refs: bool = False  # huisfoto's/moodboard ook meesturen bij aanpassen van een render
    enhancer_model: str = "Qwen3-4B-Q8_0.gguf"
    enhancer_temperature: float = 0.6
    auto_enhance: bool = True
    keep_llm_loaded: bool = False
    last_project: str = ""
    window_geometry: str = ""
    splitter_state: str = ""
    _unknown: dict = field(default_factory=dict, repr=False)

    @classmethod
    def load(cls) -> "Settings":
        s = cls()
        if SETTINGS_FILE.exists():
            try:
                data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                names = {f.name for f in fields(cls)}
                for k, v in data.items():
                    if k in names and not k.startswith("_"):
                        setattr(s, k, v)
            except (json.JSONDecodeError, OSError):
                pass
        defaults = cls()
        for name, hashes in OLD_DEFAULTS.items():
            digest = hashlib.sha1(getattr(s, name).strip().encode("utf-8")).hexdigest()[:16]
            if digest in hashes:
                setattr(s, name, getattr(defaults, name))
        return s

    def save(self) -> None:
        data = {k: v for k, v in asdict(self).items() if not k.startswith("_")}
        SETTINGS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _find_exe(folder: Path, names: tuple[str, ...]) -> Path | None:
    if not folder.exists():
        return None
    for name in names:
        variants = (f"{name}.exe",) if sys.platform == "win32" else (name,)
        for v in variants:
            hits = sorted(p for p in folder.rglob(v) if p.is_file())
            if hits:
                return hits[0]
    return None


def find_sd_exe() -> Path | None:
    return _find_exe(sd_dir(), ("sd-cli", "sd"))


def find_llama_exe() -> Path | None:
    return _find_exe(llama_dir(), ("llama-server",))


def build_prompt(context: str, user_prompt: str, references: str, room: str = "") -> str:
    text = context if "{prompt}" in context else context.rstrip() + "\n\nRequested design: {prompt}"
    for tag in ("{room}", "{references}"):
        if tag not in text:
            text = text.replace("{prompt}", tag + "\n{prompt}", 1)
    room = f"This room: {room.strip()}" if room.strip() else ""
    text = text.replace("{room}", room).replace("{references}", references)
    text = re.sub(r"\n{2,}", "\n", text)  # lege regels van niet-ingevulde onderdelen weg
    return text.replace("{prompt}", user_prompt.strip())
