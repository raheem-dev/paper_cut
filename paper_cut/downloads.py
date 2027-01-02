"""Fetches llama.cpp and the model files, and checks that they arrived whole.

Everything goes to HOME (~/.paper_cut), where every copy of the app finds it. A download that
is stopped continues where it left off the next time.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tarfile
import zipfile
from collections.abc import Callable
from pathlib import Path

import httpx

from .config import HOME

# The llama.cpp release the app was tested with, and its files with their SHA-256 digests, from
# https://github.com/ggml-org/llama.cpp/releases. To update it, change both and test again.
LLAMA_TAG = "b13368"
LLAMA_URL = "https://github.com/ggml-org/llama.cpp/releases/download"
LLAMA_FILES = {
    ("Darwin", "arm64"): ("bin-macos-arm64.tar.gz", 17629551,
                          "615d610946ca893197d29d6fe4fced29db4a65aafc06c6883617902cdf8b066c"),
    ("Linux", "x64"): ("bin-ubuntu-vulkan-x64.tar.gz", 29003767,
                       "cf3808175fe69d93f2b5283a9585638603cb61a7b4e6bb7e03fc2f8994ebddd5"),
    ("Linux", "arm64"): ("bin-ubuntu-vulkan-arm64.tar.gz", 24392530,
                         "fc115b1915440b027e787cbeb323afca71c79f461ac3e264f0df744b0c4f31be"),
    ("Windows", "x64"): ("bin-win-vulkan-x64.zip", 30696248,
                         "77549767d85ad0fa04d8c5823394baad7b24ee032e2f444b065c65d51e125a07"),
    ("Windows", "arm64"): ("bin-win-vulkan-arm64.zip", 18888251,
                           "2ec662c8493b390b331fd7ac5162a7841f8c41555422f30767326817c0947400"),
}
SPARE = 2 * 1024**3  # disk space to leave free


class DownloadError(Exception):
    """A failed download; the message is meant for the user."""


class Cancelled(Exception):
    """The download was stopped on request. What arrived is kept."""


def fetch(url: str, path: Path, size: int, sha256: str, progress: Callable[[int], None] = lambda done: None,
          cancelled: Callable[[], bool] = lambda: False) -> Path:
    """Download *url* to *path*, unless it is there already. Returns *path*.

    *progress* gets the number of bytes so far. The file only gets its final name once its
    checksum is right. Raises DownloadError, or Cancelled once cancelled() is true.
    """
    if path.exists() and path.stat().st_size == size:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    done = part.stat().st_size if part.exists() else 0
    if done > size:
        part.unlink()
        done = 0
    if shutil.disk_usage(path.parent).free < size - done + SPARE:
        raise DownloadError(f"There is not enough free disk space: this needs {gb(size - done + SPARE)}.")
    failures = 0
    while done < size:
        before = done
        try:
            headers = {"Range": f"bytes={done}-"} if done else {}
            with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=30) as response:
                response.raise_for_status()
                if done and response.status_code != 206:
                    done = 0  # the server sends the whole file again
                with open(part, "ab" if done else "wb") as out:
                    for chunk in response.iter_raw(1024 * 1024):
                        if cancelled():
                            raise Cancelled
                        out.write(chunk)
                        done += len(chunk)
                        progress(done)
            if done < size and done == before:
                raise DownloadError("The download stopped early. Try again.")
        except httpx.HTTPStatusError as exc:
            raise DownloadError(f"The download was refused ({exc.response.status_code}). Try again later.") from exc
        except httpx.HTTPError as exc:
            # A dropped connection is normal in a long download: continue, but not forever.
            failures = 1 if done > before else failures + 1
            if failures >= 3:
                raise DownloadError("The download stopped. Check the internet connection and try again; "
                                    "it continues where it left off.") from exc
        except OSError as exc:
            raise DownloadError(f"The download could not be saved: {exc}") from exc
    if checksum(part, cancelled) != sha256:
        part.unlink()
        raise DownloadError("The downloaded file was damaged. Try again.")
    os.replace(part, path)
    return path


def checksum(path: Path, cancelled: Callable[[], bool] = lambda: False) -> str:
    """The SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(8 * 1024 * 1024):
            if cancelled():
                raise Cancelled
            digest.update(chunk)
    return digest.hexdigest()


def gb(size: float) -> str:
    """A number of bytes as text, in GB as shops and browsers count them."""
    return f"{size / 1e9:.0f} GB" if size >= 9.5e9 else f"{size / 1e9:.1f} GB"


def llama_server(system: str) -> Path:
    """Where the app keeps its llama-server program."""
    return HOME / "llama.cpp" / LLAMA_TAG / ("llama-server.exe" if system == "Windows" else "llama-server")


def install_llama(system: str, machine: str, cancelled: Callable[[], bool] = lambda: False) -> Path:
    """Download and unpack llama.cpp, unless it is there. Returns the llama-server program."""
    program = llama_server(system)
    if program.exists():
        return program
    if (system, machine) not in LLAMA_FILES:
        raise DownloadError("Local models do not work on this kind of computer. Use a paid model.")
    name, size, sha256 = LLAMA_FILES[system, machine]
    folder = program.parent
    archive = fetch(f"{LLAMA_URL}/{LLAMA_TAG}/llama-{LLAMA_TAG}-{name}", folder.parent / name, size, sha256,
                    cancelled=cancelled)
    unpacked = folder.with_name(folder.name + ".new")
    shutil.rmtree(unpacked, ignore_errors=True)
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(unpacked)
    else:
        with tarfile.open(archive) as t:
            t.extractall(unpacked, filter="data")
    # The program is at the top of the archive or in its only folder.
    found = next(unpacked.rglob(program.name), None)
    if found is None:
        raise DownloadError("The llama.cpp download has no llama-server in it.")
    shutil.rmtree(folder, ignore_errors=True)
    os.replace(found.parent, folder)
    shutil.rmtree(unpacked, ignore_errors=True)
    archive.unlink()
    return program


def model_file(entry) -> Path | None:
    """The file of a catalog.Entry if it is on this computer: ours, or Hugging Face's cache."""
    ours = HOME / "models" / entry.file
    if ours.exists() and ours.stat().st_size == entry.size:
        return ours
    hub = Path(os.environ.get("HF_HUB_CACHE") or
               Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub")
    for path in (hub / f"models--{entry.repo.replace('/', '--')}" / "snapshots").glob(f"*/{entry.file}"):
        if path.exists() and path.stat().st_size == entry.size:
            return path
    return None


def fetch_model(entry, progress: Callable[[int], None], cancelled: Callable[[], bool]) -> Path:
    """The file of a catalog.Entry, downloaded if needed."""
    return model_file(entry) or fetch(
        f"https://huggingface.co/{entry.repo}/resolve/{entry.revision}/{entry.file}",
        HOME / "models" / entry.file, entry.size, entry.sha256, progress, cancelled)
