"""Model files the app downloads itself: two that a config can name, and those of leaderboard.py.

The two were tried on a 42-page paper: they made a usable map, and the passages they cited exist.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Entry:
    """One model file on Hugging Face."""

    repo: str
    file: str
    revision: str
    size: int  # bytes
    sha256: str


CATALOG = {
    "gemma-4-e4b": Entry(
        "unsloth/gemma-4-E4B-it-GGUF", "gemma-4-E4B-it-Q4_K_M.gguf",
        "bfc15c382204943c3a8fff0c750b94ae2364d7a3", 4977171584,
        "85a896a047553e842f25297ee5b031d64ff30147d9c4af17b1e4b394cd1fab87"),
    "gpt-oss-20b": Entry(
        "ggml-org/gpt-oss-20b-GGUF", "gpt-oss-20b-MXFP4.gguf",
        "41e8a94d15d62070b36cf4553a0250717ecf46b8", 12109566624,
        "27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901"),
}

FOUND: dict[str, Entry] = {}  # models from the leaderboard, by hf setting


def for_repo(hf: str | None) -> Entry | None:
    """The entry for a config's hf setting ("repo" or "repo:quant"), if the app knows the file."""
    repo, _, quant = (hf or "").partition(":")
    for entry in CATALOG.values():
        if entry.repo == repo and (not quant or f"-{quant}.gguf".lower() in entry.file.lower()):
            return entry
    return FOUND.get(hf)
