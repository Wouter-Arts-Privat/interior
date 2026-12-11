"""Prompt-verbeteraar: een lokaal Qwen3-model via llama-server (llama.cpp).

De server wordt pas gestart als hij nodig is en kan voor het tekenen weer gestopt
worden om VRAM vrij te maken. Communicatie is asynchroon (QNetworkAccessManager),
zodat de GUI nooit blokkeert.
"""
from __future__ import annotations

import json
import re
import socket
import time

from PySide6.QtCore import QByteArray, QObject, QProcess, QTimer, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from .config import Settings, find_llama_exe, model_path

THINK_RE = re.compile(r"<think>.*?</think>", re.S)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def clean_output(text: str) -> str:
    text = THINK_RE.sub("", text).strip()
    # verwijder eventuele aanhalingstekens / labels die het model toch toevoegt
    text = re.sub(r"^(output|prompt|description|subject)\s*:\s*", "", text, flags=re.I)
    return text.strip().strip('"').strip()


class PromptEnhancer(QObject):
    done = Signal(str, str)     # verbeterde prompt, originele prompt
    failed = Signal(str)
    status = Signal(str)
    log = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc: QProcess | None = None
        self.port = 0
        self.ready = False
        self.net = QNetworkAccessManager(self)
        self._pending: tuple[Settings, str] | None = None
        self._health_timer = QTimer(self, interval=400)
        self._health_timer.timeout.connect(self._check_health)
        self._start_time = 0.0
        self._model = ""
        self._reply: QNetworkReply | None = None

    # ------------------------------------------------------------- server
    def is_busy(self) -> bool:
        return self._pending is not None or self._reply is not None

    def _start_server(self, s: Settings) -> None:
        exe = find_llama_exe()
        if exe is None:
            raise RuntimeError("llama-server niet gevonden. Draai de setup opnieuw.")
        model = model_path(s.enhancer_model)
        if not model.exists():
            raise RuntimeError(f"Model niet gevonden: models/{s.enhancer_model}")
        self.port = _free_port()
        self.ready = False
        self._model = s.enhancer_model
        self.proc = QProcess(self)
        self.proc.setProgram(str(exe))
        self.proc.setArguments([
            "-m", str(model),
            "--host", "127.0.0.1", "--port", str(self.port),
            "-ngl", "999", "-c", "4096",
            "--reasoning", "off",
            "--no-webui",
        ])
        self.proc.setWorkingDirectory(str(exe.parent))
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._on_output)
        self.proc.finished.connect(self._on_server_exit)
        self.log.emit(f"> {exe.name} {' '.join(self.proc.arguments())}")
        self._start_time = time.time()
        self.proc.start()
        self._health_timer.start()

    def stop(self) -> None:
        """Stop de server (VRAM vrijmaken)."""
        self._health_timer.stop()
        if self.proc is not None:
            p, self.proc = self.proc, None
            p.finished.disconnect()
            p.kill()
            p.waitForFinished(3000)
        self.ready = False

    def cancel(self) -> None:
        """Lopend verzoek afbreken (server blijft draaien)."""
        self._pending = None
        if self._reply is not None:
            r, self._reply = self._reply, None
            r.finished.disconnect()
            r.abort()
            r.deleteLater()
        if not self.ready:  # nog aan het laden: helemaal stoppen
            self.stop()

    def _on_output(self) -> None:
        if self.proc:
            txt = bytes(self.proc.readAllStandardOutput()).decode("utf-8", errors="replace")
            for line in txt.splitlines():
                if line.strip():
                    self.log.emit("[qwen] " + line)

    def _on_server_exit(self, code, _status) -> None:
        self._health_timer.stop()
        self.proc = None
        self.ready = False
        if self._pending:
            self._pending = None
            self.failed.emit(f"Qwen-server stopte onverwacht (code {code}). Zie Log.")

    def _check_health(self) -> None:
        if time.time() - self._start_time > 180:
            self._health_timer.stop()
            self.stop()
            if self._pending:
                self._pending = None
                self.failed.emit("Qwen-server start niet (time-out). Zie Log.")
            return
        req = QNetworkRequest(QUrl(f"http://127.0.0.1:{self.port}/health"))
        reply = self.net.get(req)
        reply.finished.connect(lambda r=reply: self._on_health(r))

    def _on_health(self, reply: QNetworkReply) -> None:
        ok = reply.error() == QNetworkReply.NoError
        reply.deleteLater()
        if ok and not self.ready and self.proc is not None:
            self.ready = True
            self._health_timer.stop()
            self.log.emit(f"[qwen] klaar na {time.time() - self._start_time:.1f}s")
            if self._pending:
                s, prompt = self._pending
                self._send(s, prompt)

    # ------------------------------------------------------------ verzoek
    def enhance(self, s: Settings, user_prompt: str) -> None:
        if self.is_busy():
            return
        self._pending = (s, user_prompt)
        try:
            if self.proc is not None and self._model != s.enhancer_model:
                self.stop()
            if self.proc is None:
                self.status.emit("Qwen laden...")
                self._start_server(s)
            elif self.ready:
                self._send(s, user_prompt)
        except Exception as ex:  # noqa: BLE001
            self._pending = None
            self.failed.emit(str(ex))

    def _send(self, s: Settings, user_prompt: str) -> None:
        self.status.emit("Prompt verbeteren...")
        body = {
            "messages": [
                {"role": "system", "content": s.enhancer_system},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": s.enhancer_temperature,
            "top_p": 0.9,
            "max_tokens": 400,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        req = QNetworkRequest(QUrl(f"http://127.0.0.1:{self.port}/v1/chat/completions"))
        req.setHeader(QNetworkRequest.ContentTypeHeader, "application/json")
        req.setTransferTimeout(120_000)
        self._reply = self.net.post(req, QByteArray(json.dumps(body).encode("utf-8")))
        self._reply.finished.connect(self._on_reply)

    def _on_reply(self) -> None:
        reply, self._reply = self._reply, None
        pending, self._pending = self._pending, None
        data = bytes(reply.readAll()).decode("utf-8", errors="replace")
        err = reply.error()
        reply.deleteLater()
        if err != QNetworkReply.NoError:
            self.failed.emit(f"Prompt verbeteren mislukt: {reply.errorString()}\n{data[:500]}")
            return
        try:
            text = json.loads(data)["choices"][0]["message"]["content"]
        except (KeyError, IndexError, json.JSONDecodeError):
            self.failed.emit(f"Onverwacht antwoord van Qwen:\n{data[:500]}")
            return
        text = clean_output(text)
        if not text:
            self.failed.emit("Qwen gaf een leeg antwoord.")
            return
        self.done.emit(text, pending[1] if pending else "")
