"""Eenmalige setup (hergebruikt ../kleurplaat als die al bin/ en models/ heeft): downloadt stable-diffusion.cpp + llama.cpp en de modellen.

Werkt op Windows (Vulkan build, voor AMD/NVIDIA/Intel) en macOS Apple Silicon (Metal).

Gebruik:  python setup_interieur.py
Downloads zijn hervatbaar: als het afbreekt, gewoon opnieuw starten.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import stat
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BIN = ROOT / "bin"
MODELS_DIR = ROOT / "models"

HF = "https://huggingface.co"
MODELS = {
    # bestandsnaam lokaal: url
    "flux-2-klein-4b-Q8_0.gguf": f"{HF}/leejet/FLUX.2-klein-4B-GGUF/resolve/main/flux-2-klein-4b-Q8_0.gguf",
    # Qwen3-4B wordt dubbel gebruikt: tekst-encoder voor FLUX en prompt-verbeteraar via llama.cpp
    "Qwen3-4B-Q8_0.gguf": f"{HF}/unsloth/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q8_0.gguf",
    "flux2-vae.safetensors": f"{HF}/Comfy-Org/Flux-2-Klein-4B/resolve/main/split_files/vae/flux2-vae.safetensors",
}

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

# (map, github repo, regex voor de asset per platform, exe-naam)
TOOLS = [
    ("sd", "leejet/stable-diffusion.cpp",
     r"bin-win-vulkan-x64\.zip$" if IS_WIN else r"bin-Darwin-macOS-.*-arm64\.zip$", "sd-cli"),
    ("llama", "ggml-org/llama.cpp",
     r"^llama-b\d+-bin-win-vulkan-x64\.zip$" if IS_WIN else r"^llama-b\d+-bin-macos-arm64\.tar\.gz$",
     "llama-server"),
]

UA = {"User-Agent": "interieur-setup/1.0"}


def _progress(done: int, total: int, name: str) -> None:
    if total:
        pct = done * 100 / total
        bar = "#" * int(pct / 4)
        sys.stdout.write(f"\r  {name}: [{bar:<25}] {pct:5.1f}%  {done/1e9:.2f}/{total/1e9:.2f} GB")
    else:
        sys.stdout.write(f"\r  {name}: {done/1e6:.1f} MB")
    sys.stdout.flush()


def download(url: str, dest: Path) -> None:
    """Download met hervatten (HTTP Range) naar dest."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")

    req = urllib.request.Request(url, headers=UA, method="HEAD")
    with urllib.request.urlopen(req) as r:
        total = int(r.headers.get("Content-Length", 0))

    if dest.exists() and (total == 0 or dest.stat().st_size == total):
        print(f"  {dest.name}: al aanwezig")
        return

    start = part.stat().st_size if part.exists() else 0
    headers = dict(UA)
    if start and start < total:
        headers["Range"] = f"bytes={start}-"
    elif start >= total and total:
        start = 0
        part.unlink()

    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req) as r:
        if start and r.status != 206:  # server negeert Range -> opnieuw
            start = 0
        mode = "ab" if start else "wb"
        done = start
        with open(part, mode) as f:
            while True:
                chunk = r.read(1024 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                _progress(done, total, dest.name)
    print()
    if total and part.stat().st_size != total:
        raise RuntimeError(f"Download van {dest.name} onvolledig, start de setup opnieuw.")
    part.replace(dest)


def find_exe(folder: Path, name: str) -> Path | None:
    for n in (f"{name}.exe", name) if IS_WIN else (name,):
        hits = sorted(p for p in folder.rglob(n) if p.is_file()) if folder.exists() else []
        if hits:
            return hits[0]
    return None


def _find_asset(repo: str, pattern: str) -> tuple[str, dict]:
    url = f"https://api.github.com/repos/{repo}/releases?per_page=15"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA)) as r:
        releases = json.load(r)
    rx = re.compile(pattern)
    for rel in releases:
        if rel.get("draft"):  # llama.cpp markeert builds als prerelease, die zijn prima
            continue
        for a in rel["assets"]:
            if rx.search(a["name"]):
                return rel["tag_name"], a
    raise RuntimeError(f"Geen passende build gevonden voor {repo} ({pattern}).")


def install_tool(folder_name: str, repo: str, pattern: str, exe: str) -> None:
    folder = BIN / folder_name
    if find_exe(folder, exe):
        print(f"  {exe}: al aanwezig ({find_exe(folder, exe)})")
        return
    tag, asset = _find_asset(repo, pattern)
    print(f"  {repo} {tag}: {asset['name']}")
    archive = BIN / asset["name"]
    download(asset["browser_download_url"], archive)
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(folder)
    else:
        with tarfile.open(archive) as t:
            t.extractall(folder, filter="tar") if hasattr(tarfile, "data_filter") else t.extractall(folder)
    archive.unlink()
    if not IS_WIN:  # zip bewaart geen uitvoerrechten; macOS quarantaine verwijderen
        for p in folder.rglob("*"):
            if p.is_file():
                p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        if IS_MAC:
            os.system(f'xattr -dr com.apple.quarantine "{folder}" 2>/dev/null')
    (folder / "VERSION.txt").write_text(tag, encoding="utf-8")
    found = find_exe(folder, exe)
    if not found:
        raise RuntimeError(f"{exe} niet gevonden na uitpakken van {asset['name']}")
    print(f"  geinstalleerd: {found}")


def main() -> None:
    sib = ROOT.parent / "kleurplaat"
    if (sib / "bin" / "sd").exists() and (sib / "models" / "flux-2-klein-4b-Q8_0.gguf").exists()             and not (BIN / "sd").exists() and not MODELS_DIR.exists():
        print("Programma's en modellen van ../kleurplaat worden hergebruikt: niets te downloaden.")
        return
    if not (IS_WIN or (IS_MAC and platform.machine() == "arm64")):
        print("Let op: alleen Windows x64 en macOS Apple Silicon worden automatisch ondersteund.")
        print("Zet anders zelf sd-cli in bin/sd/ en llama-server in bin/llama/.")
    print("[1/2] Programma's (stable-diffusion.cpp, llama.cpp) ...")
    for tool in TOOLS:
        install_tool(*tool)
    print("[2/2] Modellen (ca. 9 GB) ...")
    for name, url in MODELS.items():
        download(url, MODELS_DIR / name)
    print("\nKlaar! Start de app met start.bat (Windows) of ./start.sh (Mac)")


if __name__ == "__main__":
    main()
