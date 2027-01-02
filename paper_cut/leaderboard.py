"""Other free models this computer can run, from the Artificial Analysis leaderboard.

Taken from model_picker.py. These models were not tested with paper_cut, and what they need is
estimated from their size. The list is looked up when the Models page is open, and kept in
HOME/models.json for a day.
"""

from __future__ import annotations

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from . import catalog
from .config import HOME, LlamaCppProfile
from .downloads import SPARE, gb, model_file
from .hardware import GIB, Computer

BOARD = "https://artificialanalysis.ai"
HF = "https://huggingface.co"
# Who to trust for compressed (GGUF) copies, after the model's own maker. The most downloaded
# copies on Hugging Face are often modified versions.
PUBLISHERS = ["ggml-org", "unsloth", "lmstudio-community", "bartowski"]
QUANT, BITS = "Q4_K_M", 4.85  # the usual compression, and its bits per weight
SYSTEM = 4  # GiB of memory to leave for the system and other programs
OVERHEAD = 2.5  # GiB for a 64K context and working memory
CONTEXT = 65536
MOST = 10  # models to show
SMALLEST = 3  # billion parameters; smaller models are too weak for papers
DAY = 24 * 3600

_lock = threading.Lock()


def find(computer: Computer) -> list[dict]:
    """The models that fit. Slow the first time each day.

    Raises ValueError if the list cannot be read and there is no saved one.
    """
    path = HOME / "models.json"
    with _lock:
        saved = _saved()
        if saved and time.time() - path.stat().st_mtime < DAY:
            return saved
        try:
            with httpx.Client(headers={"User-Agent": "Mozilla/5.0"}, timeout=30, follow_redirects=True) as web:
                found = _look_up(web, computer)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            if saved:
                return saved
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
                raise ValueError("the website is busy, so try again in five minutes") from exc
            raise ValueError(f"the leaderboard could not be read ({type(exc).__name__})") from exc
        # Keep a model that is on this computer, even if it left the leaderboard.
        names = {m["name"] for m in found}
        found += [m for m in saved if m["name"] not in names and model_file(entry(m))]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(found, indent=1), encoding="utf-8")
        return found


def describe(found: list[dict], computer: Computer) -> list[dict]:
    """What the Models page shows about each model.

    At most MOST: those with a score, best first, then the most downloaded ones. A model that is
    already on this computer is always among them.
    """
    def rank(m: dict) -> tuple:
        return m["score"] is None, -(m["score"] or 0), -m["downloads"]

    found = sorted(found, key=lambda m: (model_file(entry(m)) is None, *rank(m)))[:MOST]
    found.sort(key=rank)
    return [{"name": m["name"], "label": m["label"], "score": m["score"] and round(m["score"]), "size": gb(m["size"]),
             "page": m["page"], "downloaded": (here := model_file(entry(m)) is not None),
             "slow": _need(m["size"]) > _gpu(computer),
             "problem": None if here or m["size"] + SPARE <= computer.disk * GIB
             else f"Needs {gb(m['size'] + SPARE)} of free disk space"} for m in found]


def entry(m: dict) -> catalog.Entry:
    """A found model as a catalog entry, so that it is downloaded and checked in the same way."""
    # A list saved by an earlier version has no revision.
    return catalog.Entry(m["repo"], m["file"], m.get("revision", "main"), m["size"], m["sha256"])


def profile(m: dict) -> LlamaCppProfile:
    """The settings to run a found model. Its file is registered with the catalog."""
    hf = f"{m['repo']}:{QUANT}"
    catalog.FOUND[hf] = entry(m)
    return LlamaCppProfile(provider="llamacpp", label=m["label"], hf=hf, context=CONTEXT, max_output_tokens=16384)


def downloaded(chosen: str | None) -> dict[str, LlamaCppProfile]:
    """The found models that are on this computer, and *chosen*, by name. Needs no internet."""
    return {m["name"]: profile(m) for m in _saved() if m["name"] == chosen or model_file(entry(m))}


def _saved() -> list[dict]:
    try:
        return json.loads((HOME / "models.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _need(size: float) -> float:
    return size / GIB + OVERHEAD


def _gpu(computer: Computer) -> float:
    """Graphics memory a model can use. Other programs and the screen use some of a card's own."""
    return computer.gpu_memory if computer.shared else max(computer.gpu_memory - 1, 0)


def _total(computer: Computer) -> float:
    """All memory a model can use. The part that is not graphics memory is slower."""
    if computer.system == "Darwin" and not computer.shared:
        return 0  # llama.cpp has no download for Intel Macs
    return max(computer.memory - SYSTEM, 0) + (0 if computer.shared else _gpu(computer))


def _look_up(web: httpx.Client, computer: Computer) -> list[dict]:
    total = _total(computer)
    best: dict[str, dict] = {}  # the best-scoring variant of each release
    for m in sorted((m for m in _board(web) if m["isOpenWeights"]), key=lambda m: -(m["intelligenceIndex"] or 0)):
        best.setdefault(m["release"]["slug"], m)
    # Without a known size, the size of the file decides.
    fits = [m for m in best.values() if not m["parameters"] or (
        m["parameters"] >= SMALLEST and _need(m["parameters"] * 1e9 * BITS / 8) <= total)]
    # The two of the catalog are left out: a config can name them.
    tested = {_model_name(e.repo) for e in catalog.CATALOG.values()}

    def look(m: dict) -> dict | None:
        slug = m["release"]["slug"]
        try:
            page = _get(web, f"{BOARD}/models/{slug}").text
            official = re.search(r'href="https://huggingface\.co/([\w.-]+/[\w.-]+)/?"[^>]*>\s*Hugging Face', page)
            copy = _copy(web, official[1], total) if official and _model_name(official[1]) not in tested else None
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (401, 403, 404):
                return None  # this model has no public page
            raise  # a busy website would leave most models out, so give up instead
        return copy and {"name": slug, "label": m["release"]["name"], "score": m["intelligenceIndex"], **copy}

    with ThreadPoolExecutor(8) as pool:
        return list({m["repo"]: m for m in pool.map(look, fits) if m}.values())


def _board(web: httpx.Client) -> list[dict]:
    """The leaderboard's rows, which the page holds as JSON in its scripts."""
    page = _get(web, f"{BOARD}/leaderboards/models", weights="open").content.decode("utf-8")
    text = "".join(json.loads(c) for c in
                   re.findall(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', page, re.S))
    marker = '"initialModels":'
    start = text.find(marker)
    if start < 0:
        raise ValueError("the page layout has changed")
    return json.JSONDecoder().raw_decode(text, start + len(marker))[0]


def _copy(web: httpx.Client, repo: str, total: float) -> dict | None:
    """A trusted compressed copy of *repo* in one file that fits, or None."""
    found = _get(web, f"{HF}/api/models", filter=f"gguf,base_model:quantized:{repo}", sort="downloads", limit=100).json()
    publishers = [repo.split("/")[0], *PUBLISHERS]
    trusted = {m["id"]: m["downloads"] for m in found if m["id"].split("/")[0] in publishers}
    for copy in sorted(trusted, key=lambda i: publishers.index(i.split("/")[0])):
        about = _get(web, f"{HF}/api/models/{copy}", **{"expand[]": ["gguf", "sha"]}).json()
        gguf, revision = about.get("gguf") or {}, about.get("sha") or "main"
        if gguf.get("context_length", 0) < CONTEXT or gguf.get("total", 0) < SMALLEST * 1e9 or "diffusion" in copy.lower():
            continue  # it cannot hold a long paper, or llama-server cannot chat with it
        for f in _get(web, f"{HF}/api/models/{copy}/tree/{revision}", recursive="true").json():
            # Helper files (vision, draft models) have a prefix, such as "mmproj-<model name>".
            if (re.search(rf"^[^/]+[-_.]{QUANT}\.gguf$", f["path"], re.I) and f.get("lfs")
                    and not re.match(r"(mmproj|mtp|dflash|dspark|draft)\b", f["path"], re.I)
                    and _need(f["size"]) <= total):
                # The revision keeps the file and its checksum together when the repository changes.
                return {"repo": copy, "file": f["path"], "revision": revision, "size": f["size"], "sha256": f["lfs"]["oid"],
                        "downloads": trusted[copy],
                        "page": f"{HF}/{copy}"}
    return None


def _get(web: httpx.Client, url: str, **params) -> httpx.Response:
    return web.get(url, params=params or None).raise_for_status()


def _model_name(repo: str) -> str:
    """The name of a model without its publisher and the "-GGUF" of a copy."""
    return repo.split("/")[1].lower().removesuffix("-gguf")
