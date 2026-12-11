"""Aansturing van stable-diffusion.cpp (sd-cli) met referentiebeelden (FLUX.2 klein edit)."""
from __future__ import annotations

import random
import re
import shlex
import time
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter

from .config import Settings, find_sd_exe, model_path

STALL_SECONDS = 240  # geen enkele output zo lang: waarschijnlijk te groot voor het videogeheugen
PROGRESS_RE = re.compile(r"\|\s*(\d+)/(\d+)\s*-")


def prepare_ref(src: Path, dest: Path, max_side: int) -> tuple[int, int]:
    """Beeld inlezen, transparantie op wit zetten, verkleinen, opslaan als PNG. Geeft (w, h)."""
    img = QImage(str(src))
    if img.isNull():
        raise RuntimeError(f"Kan afbeelding niet lezen: {src.name}")
    if img.hasAlphaChannel():
        flat = QImage(img.size(), QImage.Format_RGB32)
        flat.fill(QColor("white"))
        p = QPainter(flat)
        p.drawImage(0, 0, img)
        p.end()
        img = flat
    img = img.convertToFormat(QImage.Format_RGB888)
    if max(img.width(), img.height()) > max_side:
        img = img.scaled(max_side, max_side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    # sd.cpp wil afmetingen die deelbaar zijn door 16
    w, h = img.width() // 16 * 16 or 16, img.height() // 16 * 16 or 16
    if (w, h) != (img.width(), img.height()):
        img = img.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(dest), "PNG")
    return w, h


def output_size(base_w: int, base_h: int, long_side: int) -> tuple[int, int]:
    """Formaat van de render: verhouding van het basisbeeld, deelbaar door 16."""
    scale = long_side / max(base_w, base_h)
    w = max(16, round(base_w * scale / 16) * 16)
    h = max(16, round(base_h * scale / 16) * 16)
    return w, h


def missing_files(s: Settings) -> list[str]:
    missing = []
    if find_sd_exe() is None:
        missing.append("sd-cli (bin/sd)")
    for name in (s.diffusion_model, s.llm_model, s.vae_model):
        if not model_path(name).exists():
            missing.append(f"models/{name}")
    return missing


@dataclass
class Job:
    seed: int
    width: int
    height: int
    steps: int
    cfg_scale: float
    output: Path
    refs: list[Path] = field(default_factory=list)
    started: float = 0.0


class Generator(QObject):
    progress = Signal(int, int)
    status = Signal(str)
    log = Signal(str)
    finished = Signal(object)   # Job
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc: QProcess | None = None
        self.job: Job | None = None
        self._buf = ""
        self._tail: list[str] = []
        self._cancelled = False
        self._stalled = False
        self._last_output = 0.0
        self._watchdog = QTimer(self, interval=5000)
        self._watchdog.timeout.connect(self._check_stall)

    def _check_stall(self) -> None:
        if self.is_running() and time.time() - self._last_output > STALL_SECONDS:
            self._stalled = True
            self.proc.kill()

    def is_running(self) -> bool:
        return self.proc is not None and self.proc.state() != QProcess.NotRunning

    def build_args(self, s: Settings, job: Job, prompt_file: Path) -> list[str]:
        args = [
            "--diffusion-model", str(model_path(s.diffusion_model)),
            "--llm", str(model_path(s.llm_model)),
            "--vae", str(model_path(s.vae_model)),
            "--prompt-file", str(prompt_file),
            "--cfg-scale", str(job.cfg_scale),
            "--steps", str(job.steps),
            "--sampling-method", "euler",
            "-W", str(job.width), "-H", str(job.height),
            "--seed", str(job.seed),
            "-o", str(job.output),
            "-v",
        ]
        for r in job.refs:
            args += ["-r", str(r)]
        if s.flash_attention in ("on", "off"):
            args += ["--flash-attn", s.flash_attention]
        if s.offload_to_cpu:
            args.append("--offload-to-cpu")
        if s.vae_tiling:
            args.append("--vae-tiling")
        if s.extra_args.strip():
            args += shlex.split(s.extra_args, posix=False)
        return args

    def start(self, s: Settings, prompt: str, refs: list[Path], size: tuple[int, int],
              output: Path, seed: int | None = None) -> Job:
        exe = find_sd_exe()
        if exe is None:
            raise RuntimeError("sd-cli niet gevonden. Draai eerst setup.bat.")
        if seed is None or seed < 0:
            seed = random.randint(0, 2**31 - 1)
        job = Job(seed, size[0], size[1], s.steps, s.cfg_scale, output, refs)
        output.parent.mkdir(parents=True, exist_ok=True)
        prompt_file = output.with_suffix(".prompt.txt")
        prompt_file.write_text(prompt, encoding="utf-8")

        self.job = job
        self._buf, self._tail, self._cancelled, self._stalled = "", [], False, False
        self._last_output = time.time()
        self._watchdog.start()
        self.proc = QProcess(self)
        self.proc.setProgram(str(exe))
        self.proc.setArguments(self.build_args(s, job, prompt_file))
        self.proc.setWorkingDirectory(str(exe.parent))
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._on_output)
        self.proc.finished.connect(self._on_finished)
        self.proc.errorOccurred.connect(self._on_error)
        job.started = time.time()
        self.status.emit("Modellen laden...")
        self.log.emit(f"> {exe.name} {' '.join(self.proc.arguments())}\n")
        self.proc.start()
        return job

    def cancel(self) -> None:
        if self.is_running():
            self._cancelled = True
            self.proc.kill()

    def _on_output(self) -> None:
        self._last_output = time.time()
        self._buf += bytes(self.proc.readAllStandardOutput()).decode("utf-8", errors="replace")
        parts = re.split(r"[\r\n]", self._buf)
        self._buf = parts.pop()
        for line in parts:
            self._handle_line(line)
        if self._buf:
            m = PROGRESS_RE.search(self._buf)
            if m:
                self.progress.emit(int(m.group(1)), int(m.group(2)))

    def _handle_line(self, line: str) -> None:
        if not line.strip():
            return
        m = PROGRESS_RE.search(line)
        if m:
            step, total = int(m.group(1)), int(m.group(2))
            self.progress.emit(step, total)
            if self.job and total == self.job.steps:
                self.status.emit(f"Renderen... stap {step}/{total}")
            else:
                self.status.emit(f"Modellen laden... {step * 100 // max(total, 1)}%")
            return
        self._tail = (self._tail + [line])[-40:]
        self.log.emit(line)
        low = line.lower()
        if "loading" in low and "model" in low:
            self.status.emit("Modellen laden...")
        elif "get_learned_condition" in low or "text encoder" in low or "conditioning" in low:
            self.status.emit("Prompt en beelden verwerken...")
        elif "decod" in low:
            self.status.emit("Afbeelding decoderen...")

    def _on_error(self, err) -> None:
        if err == QProcess.FailedToStart:
            self.failed.emit("sd-cli kon niet gestart worden.")

    def _on_finished(self, code: int, _status) -> None:
        if self._buf:
            self._handle_line(self._buf)
            self._buf = ""
        self._watchdog.stop()
        job, self.proc = self.job, None
        job.output.with_suffix(".prompt.txt").unlink(missing_ok=True)
        if self._stalled:
            self.failed.emit(
                f"De render reageerde {STALL_SECONDS // 60} minuten niet meer en is gestopt. Meestal is de "
                "taak te groot voor het videogeheugen. Verklein 'Lange zijde render' en/of 'Max. grootte "
                "invoerbeelden' (Instellingen), of gebruik minder invoerbeelden.")
        elif self._cancelled:
            self.failed.emit("Geannuleerd.")
        elif code == 0 and job.output.exists():
            self.finished.emit(job)
        else:
            self.failed.emit(f"Genereren mislukt (exitcode {code}).\n\n" + "\n".join(self._tail[-12:]))
