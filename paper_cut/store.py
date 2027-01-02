"""Everything the app remembers, as plain files under data/.

    settings.json                the model chosen last in the menu

and for each paper, under data/<paper id>/:

    paper.pdf                    the uploaded file
    blocks.json                  its text blocks and page sizes (see pdf.py)
    state.json                   title, reading progress and token use
    map.json                     sections and glossary, once the paper is mapped
    rewrites/<section id>.json   the clear version of one section
    chats/<section id>.json      the questions and answers of one section

A file is written under a temporary name and then renamed, so a crash cannot leave a
half-written file.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path


PAPER_ID = re.compile(r"[0-9a-f]{16}")


class NotFound(Exception):
    """No paper, section or page has the given ID. Answered with 404."""


class Store:
    """Reads and writes the files of all papers under *root*.

    Paper IDs are checked here: a method that takes one raises NotFound if the paper does
    not exist. Section IDs are not checked. app.py only passes section IDs it found in the
    paper's map, and that is what keeps them safe to use in file names.
    """
    def __init__(self, root: Path) -> None:
        self.root = root
        self._lock = threading.RLock()

    def dir(self, pid: str) -> Path:
        """The folder of paper *pid*. Raises NotFound for a malformed or unknown ID."""
        if not PAPER_ID.fullmatch(pid) or not (self.root / pid / "state.json").exists():
            raise NotFound(pid)
        return self.root / pid

    def _write(self, path: Path, value) -> None:
        """Save *value* as JSON, replacing the file in one step."""
        text = json.dumps(value, ensure_ascii=False, indent=1)
        tmp = path.with_name(path.name + ".tmp")
        with self._lock:  # Windows cannot replace a file that is being read
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)

    def _read(self, path: Path, default=None):
        """The JSON content of *path*, or *default* if the file does not exist."""
        with self._lock:
            if not path.exists():
                return default
            text = path.read_text(encoding="utf-8")
        return json.loads(text)

    def settings(self) -> dict:
        """The app's own settings: model, the model chosen last in the menu."""
        return self._read(self.root / "settings.json", {})

    def save_settings(self, **changes) -> None:
        """Change the given app settings."""
        with self._lock:
            self._write(self.root / "settings.json", self.settings() | changes)

    def add(self, data: bytes, filename: str, extract) -> str:
        """Save a PDF and its blocks. The same file always gets the same ID.

        *extract* is pdf.extract_blocks. If it raises PdfError, nothing is saved. A file that
        is already stored is left as it is.
        """
        pid = hashlib.sha256(data).hexdigest()[:16]
        folder = self.root / pid
        if not (folder / "state.json").exists():
            blocks, pages = extract(data)  # may raise, so nothing is written before it
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "paper.pdf").write_bytes(data)
            self._write(folder / "blocks.json", {"blocks": [b.to_dict() for b in blocks], "pages": pages})
            self._write(folder / "state.json", {
                "filename": filename, "title": filename, "added": time.time(), "opened": time.time(),
                "current": None, "read": [],
                "usage": {"calls": 0, "input": 0, "cached": 0, "output": 0, "cost": 0.0}})
        return pid

    def papers(self) -> list[dict]:
        """A summary of every paper, most recently opened first.

        Each has id, title, filename, opened, total (readable sections) and read (how many of
        those are marked as read).
        """
        found = []
        for path in self.root.glob("*/state.json"):
            if not PAPER_ID.fullmatch(path.parent.name):
                continue  # not ours, such as a copy of a paper's folder
            state = self._read(path)
            readable = [s for s in (self.map(path.parent.name) or {}).get("sections", []) if s["readable"]]
            found.append({"id": path.parent.name, "title": state["title"], "filename": state["filename"],
                          "opened": state["opened"], "total": len(readable),
                          "read": sum(s["id"] in state["read"] for s in readable)})
        return sorted(found, key=lambda p: -p["opened"])

    def pdf_path(self, pid: str) -> Path:
        """Where the paper's PDF is stored."""
        return self.dir(pid) / "paper.pdf"

    def blocks(self, pid: str) -> dict:
        """The paper's blocks and pages.

        blocks is a list of pdf.Block dicts. pages holds the width and height of each page in
        PDF points.
        """
        return self._read(self.dir(pid) / "blocks.json")

    def state(self, pid: str) -> dict:
        """The paper's state.

        It has filename, title, added and opened (Unix times), current (the section being
        read), read (IDs of read sections) and usage (see add_usage).
        """
        return self._read(self.dir(pid) / "state.json")

    def update_state(self, pid: str, **changes) -> dict:
        """Change the given fields of the state. Returns the new state."""
        with self._lock:
            state = self.state(pid) | changes
            self._write(self.dir(pid) / "state.json", state)
            return state

    def add_usage(self, pid: str, usage: dict) -> None:
        """Add one call's token counts (see llm.usage_dict) to the paper's total."""
        with self._lock:
            total = self.state(pid)["usage"]
            total["calls"] += 1
            for k in ("input", "cached", "output"):
                total[k] += usage[k]
            # One call with an unknown price makes the total unknown.
            total["cost"] = None if None in (usage["cost"], total["cost"]) else total["cost"] + usage["cost"]
            self.update_state(pid, usage=total)

    def map(self, pid: str) -> dict | None:
        """The paper's saved map, or None if it is not mapped yet.

        It has the fields of llm.PaperMap, with sections as built by sections.build_sections.
        """
        return self._read(self.dir(pid) / "map.json")

    def save_map(self, pid: str, value: dict) -> None:
        """Save the paper's map, replacing any earlier one."""
        self._write(self.dir(pid) / "map.json", value)

    def rewrite(self, pid: str, sid: str) -> dict | None:
        """The saved rewrite of a section, or None."""
        return self._read(self.dir(pid) / "rewrites" / f"{sid}.json")

    def save_rewrite(self, pid: str, sid: str, value: dict) -> None:
        """Save the rewrite of a section, replacing any earlier one."""
        self._write(self.dir(pid) / "rewrites" / f"{sid}.json", value)

    def rewritten(self, pid: str) -> list[str]:
        """IDs of the sections that have a saved rewrite."""
        return sorted(p.stem for p in (self.dir(pid) / "rewrites").glob("*.json"))

    def chat(self, pid: str, sid: str) -> list[dict]:
        """The questions and answers of a section, oldest first.

        Each entry is a dict with question and answer.
        """
        return self._read(self.dir(pid) / "chats" / f"{sid}.json", [])

    def add_chat(self, pid: str, sid: str, question: str, answer: str) -> None:
        """Add one question and its answer to the end of a section's chat."""
        with self._lock:
            self._write(self.dir(pid) / "chats" / f"{sid}.json",
                        [*self.chat(pid, sid), {"question": question, "answer": answer}])
