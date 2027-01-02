"""Runs llama-server, the llama.cpp program that serves a model on this computer.

At most one model runs at a time, because two do not fit in memory together. The program and the
tested models are downloaded when they are first needed. The server listens on 127.0.0.1 only.
Its output goes to llama-server.log in the data folder.
"""

from __future__ import annotations

import platform
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import catalog
from .config import LlamaCppProfile
from .downloads import Cancelled, DownloadError, fetch_model, install_llama, llama_server, model_file
from .hardware import machine
from .llm import LlmError

LOG_TAIL_LINES = 5


class LlamaServer:
    """One llama-server process, started and stopped by the app.

    state is "stopped", "downloading", "starting" (loading the model), "ready" or "failed".
    message explains a failure, and progress holds the bytes done and total of a download.
    """

    def __init__(self, command: str | list[str] | None, port: int, log_path: Path) -> None:
        # None: the program the app downloads itself.
        self.command = [command] if isinstance(command, str) else list(command) if command else None
        self.port = port
        self.log_path = log_path
        self._proc: subprocess.Popen | None = None
        self._log = None
        self._generation = 0  # changes on every start and stop, so old threads give up
        self._changed = threading.Condition(threading.RLock())
        self.state = "stopped"
        self.message: str | None = None
        self.progress: tuple[int, int] | None = None

    @property
    def url(self) -> str:
        """The server's address, without the /v1 of its OpenAI-style API."""
        return f"http://127.0.0.1:{self.port}"

    def arguments(self, profile: LlamaCppProfile, file: Path | None = None) -> list[str]:
        """The command line that serves *profile*. *file* is its model file, if the app has it."""
        command = self.command or [str(llama_server(platform.system()))]
        if file is None and profile.file:
            file = Path(profile.file).expanduser()
        model = ["-m", str(file)] if file else ["-hf", profile.hf]
        cache = ["-ctk", profile.kv_cache, "-ctv", profile.kv_cache] if profile.kv_cache else []
        # -np 1: one request at a time gets the whole context; others wait their turn.
        return [*command, *model, "--jinja", "-c", str(profile.context), "-np", "1", "-fa", "on",
                *cache, *profile.args, "--host", "127.0.0.1", "--port", str(self.port)]

    def start(self, profile: LlamaCppProfile) -> None:
        """Stop any running model and start *profile*. Returns at once; see state.

        Downloads what is missing first.
        """
        entry = catalog.for_repo(profile.hf)
        with self._changed:
            self._stop()
            self._generation += 1
            file = model_file(entry) if entry else None
            have_program = self.command is not None or llama_server(platform.system()).exists()
            if have_program and (entry is None or file is not None):
                return self._launch(profile, file)
            self._set("downloading", None)
            threading.Thread(target=self._download, args=(self._generation, profile, entry), daemon=True).start()

    def stop(self) -> None:
        """Stop the running model or download, if any. A download continues later."""
        with self._changed:
            self._stop()
            self._generation += 1
            self._set("stopped", None)

    def wait_ready(self, timeout: float) -> None:
        """Return once the model is ready. Raises LlmError if it failed, stopped or is too slow."""
        with self._changed:
            if not self._changed.wait_for(lambda: self.state != "starting", timeout):
                raise LlmError("The local model is still loading. Try again in a moment.")
            if self.state == "downloading":
                raise LlmError("The local model is still downloading. Try again when it is ready.")
            if self.state != "ready":
                raise LlmError(self.message or "The local model is not running. Choose it again in the menu.")

    def _download(self, generation: int, profile: LlamaCppProfile, entry: catalog.Entry | None) -> None:
        """Fetch the program and the model, then start it."""
        def cancelled() -> bool:
            return generation != self._generation

        def progress(done: int) -> None:
            if not cancelled():
                self.progress = (done, entry.size)

        try:
            if self.command is None:
                install_llama(platform.system(), machine(), cancelled)
            if entry:
                progress(0)
            file = fetch_model(entry, progress, cancelled) if entry else None
        except Cancelled:
            return
        except DownloadError as exc:
            error = str(exc)
        except Exception as exc:  # never leave the page waiting
            error = f"The download failed: {exc}"
        else:
            error = None
        with self._changed:
            if not cancelled():
                if error:
                    self._set("failed", error)
                else:
                    self._launch(profile, file)

    def _launch(self, profile: LlamaCppProfile, file: Path | None) -> None:
        """Start the process. Called with the lock held."""
        if port_in_use(self.port):
            self.port = free_port()
        arguments = self.arguments(profile, file)
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self._log = open(self.log_path, "ab")
            self._log.write(f"\n--- {time.ctime()}: {' '.join(arguments)}\n".encode())
            self._log.flush()
        except OSError as exc:
            self._close_log()
            return self._set("failed", f"Could not write {self.log_path}: {exc}")
        try:
            self._proc = subprocess.Popen(arguments, stdin=subprocess.DEVNULL, stdout=self._log,
                                          stderr=subprocess.STDOUT,
                                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except FileNotFoundError:
            self._close_log()
            return self._set("failed", f"{arguments[0]} was not found. Correct llama_server.command in "
                             "config.json, or remove it to let the app download llama.cpp.")
        except OSError as exc:
            self._close_log()
            return self._set("failed", f"Could not start {arguments[0]}: {exc}")
        self._set("starting", None)
        threading.Thread(target=self._watch, args=(self._generation, self._proc), daemon=True).start()

    def _set(self, state: str, message: str | None) -> None:
        with self._changed:
            self.state, self.message = state, message
            if state != "downloading":
                self.progress = None
            self._changed.notify_all()

    def _stop(self) -> None:
        """Stop the process: politely, then by force after 10 seconds."""
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        self._close_log()

    def _close_log(self) -> None:
        if self._log is not None:
            self._log.close()
            self._log = None

    def _current(self, generation: int) -> bool:
        return generation == self._generation

    def _watch(self, generation: int, proc: subprocess.Popen) -> None:
        """Wait until the server answers /health, then watch for it to stop."""
        while self._current(generation):
            if proc.poll() is not None:
                return self._died(generation, "while loading the model")
            try:
                with open_local(f"{self.url}/health") as response:
                    if response.status == 200:
                        break
            except (urllib.error.URLError, OSError):
                pass  # 503 while the model loads, or not listening yet
            time.sleep(0.5)
        with self._changed:
            if not self._current(generation):
                return
            self._set("ready", None)
        proc.wait()
        self._died(generation, "unexpectedly")

    def _died(self, generation: int, when: str) -> None:
        with self._changed:
            if self._current(generation):
                tail = _tail(self.log_path, LOG_TAIL_LINES)
                self._set("failed", f"llama-server stopped {when}. "
                          + (f"Its last words: {tail} " if tail else "")
                          + f"The full output is in {self.log_path}.")


def open_local(url: str):
    """Open an address on this computer, without the proxy that a company network may have set."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=2)


def port_in_use(port: int) -> bool:
    """True if a program on this computer listens on *port*."""
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def free_port() -> int:
    """A port that no program uses."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _tail(path: Path, lines: int) -> str:
    """The last non-empty lines of a file, joined with " / "."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return " / ".join([line.strip() for line in text.splitlines() if line.strip()][-lines:])
