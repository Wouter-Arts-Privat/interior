"""Projecten (één per kamer) met invoerbeelden en een boom van gegenereerde renders.

projects/<naam>/
    project.json        invoer (SketchUp, huisfoto's, moodboard), laatste prompt
    inputs/             kopieën van de gekozen invoerbeelden
    nodes/<id>.png      render
    nodes/<id>.json     metadata (parent_id maakt er een boom van)
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from .config import PROJECTS_DIR


def new_id() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]


def safe_name(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*]', "_", name).strip().strip(".")
    return name or "Project"


def list_projects() -> list[str]:
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    return sorted(p.name for p in PROJECTS_DIR.iterdir() if p.is_dir())


@dataclass
class Node:
    id: str
    parent_id: str = ""            # render waaruit vertakt is ("" = direct uit SketchUp)
    prompt: str = ""               # wat de gebruiker typte
    improved_prompt: str = ""      # door Qwen herschreven (leeg = niet gebruikt)
    full_prompt: str = ""
    seed: int = 0
    width: int = 0
    height: int = 0
    steps: int = 4
    sketch: str = ""               # bestandsnamen in inputs/
    houses: list[str] = field(default_factory=list)
    moods: list[str] = field(default_factory=list)
    created: str = ""
    duration_s: float = 0.0
    note: str = ""
    room: str = ""                 # vaste kenmerken van de kamer die meegestuurd zijn
    _project: str = field(default="", repr=False)

    @property
    def dir(self) -> Path:
        return PROJECTS_DIR / self._project / "nodes"

    @property
    def image_path(self) -> Path:
        return self.dir / f"{self.id}.png"

    @property
    def meta_path(self) -> Path:
        return self.dir / f"{self.id}.json"

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        data = {k: v for k, v in asdict(self).items() if not k.startswith("_")}
        self.meta_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


class Project:
    def __init__(self, name: str):
        self.name = name
        self.dir = PROJECTS_DIR / name
        self.inputs_dir = self.dir / "inputs"
        self.nodes_dir = self.dir / "nodes"
        self.state_file = self.dir / "project.json"
        self.inputs_dir.mkdir(parents=True, exist_ok=True)
        self.nodes_dir.mkdir(parents=True, exist_ok=True)
        self.sketch = ""
        self.houses: list[str] = []
        self.moods: list[str] = []
        self.room = ""      # vaste kenmerken (ramen, kolommen, gordijnen), gaat bij elke render mee
        self.prompt = ""
        self.improved = ""
        self.improved_for = ""
        self.base_id = ""   # "" = SketchUp als basis, anders id van een render
        self._load()

    # --- toestand ---
    def _load(self) -> None:
        if self.state_file.exists():
            try:
                d = json.loads(self.state_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return
            for k in ("sketch", "houses", "moods", "room", "prompt", "improved", "improved_for", "base_id"):
                if k in d:
                    setattr(self, k, d[k])

    def save(self) -> None:
        d = {k: getattr(self, k) for k in
             ("sketch", "houses", "moods", "room", "prompt", "improved", "improved_for", "base_id")}
        self.state_file.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")

    # --- invoerbeelden ---
    def import_image(self, src: Path) -> str:
        """Kopieer een invoerbeeld naar inputs/ (naam = hash, dus geen dubbelen). Geeft bestandsnaam."""
        h = hashlib.sha1(src.read_bytes()).hexdigest()[:12]
        dest = self.inputs_dir / f"{h}{src.suffix.lower() or '.png'}"
        if not dest.exists():
            shutil.copyfile(src, dest)
        return dest.name

    def input_path(self, name: str) -> Path:
        return self.inputs_dir / name

    # --- renders ---
    def load_nodes(self) -> list[Node]:
        nodes = []
        for meta in self.nodes_dir.glob("*.json"):
            try:
                n = Node(**json.loads(meta.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError, TypeError):
                continue
            n._project = self.name
            if n.image_path.exists():
                nodes.append(n)
        nodes.sort(key=lambda n: n.id)
        return nodes

    def new_node(self, **kw) -> Node:
        n = Node(id=new_id(), created=datetime.now().isoformat(timespec="seconds"), **kw)
        n._project = self.name
        return n

    def delete_node(self, node: Node, nodes: list[Node]) -> None:
        """Verwijder een render; kinderen hangen daarna aan de ouder."""
        for c in nodes:
            if c.parent_id == node.id:
                c.parent_id = node.parent_id
                c.save()
        if self.base_id == node.id:
            self.base_id = node.parent_id
        node.image_path.unlink(missing_ok=True)
        node.meta_path.unlink(missing_ok=True)
        self.save()


def create_project(name: str) -> Project:
    return Project(safe_name(name))
