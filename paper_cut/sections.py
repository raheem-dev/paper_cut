"""Section ranges, citations and coverage. Plain code, so it can be trusted to check the model."""

from __future__ import annotations

import re

# [[b3]], [[b3,b7]] or [[b3-b5]]; also [b3] and [[b3],[b7]], which some local models write.
CITATION = re.compile(r"\[\[?\s*(b\d+\]?(?:\s*[-–,]\s*\[?b\d+\]?)*)\s*\]?\]")
# "References" or "7. References", but not "Learning from References".
REFERENCES_TITLE = re.compile(r"^(?:[A-Z]|\d+)?[.:\s]*(references|bibliography)\s*$", re.IGNORECASE)
# Shorter uncited pieces are stray symbols, not missing content.
MIN_UNCOVERED_CHARS = 25


def build_sections(raw: list[dict], blocks: list[dict]) -> list[dict]:
    """Turn the model's start blocks into ordered block ranges.

    *raw* is the sections list of a llm.PaperMap, as dicts. A section with an unknown start
    block is dropped. So is a later section that starts at the same block as an earlier one.
    A reference list that the model left out is added, so it is not read as part of another
    section.

    Each result has id (s1, s2, ... in reading order), title, level, summary, importance,
    blocks (block IDs), page and readable. readable is false for the reference list and
    for a heading that has no text of its own. Ranges do not overlap, with one exception
    that is noted in the code.
    """
    index = {b["id"]: i for i, b in enumerate(blocks)}
    starts: dict[int, dict] = {}
    for section in raw:
        # Some models copy the whole tag, such as "b4 p1 heading".
        found = re.match(r"\W*(b\d+)\b", section["start_block"])
        i = index.get(found[1]) if found else None
        if i is not None:
            starts.setdefault(i, section)
    if not any(REFERENCES_TITLE.match(s["title"]) for s in starts.values()):
        starts = {**_reference_list(blocks), **starts}
    result = []
    ordered = sorted(starts)
    for n, i in enumerate(ordered):
        end = ordered[n + 1] if n + 1 < len(ordered) else len(blocks)
        s = starts[i]
        has_children = end < len(blocks) and starts[end]["level"] > s["level"]
        if end < len(blocks) and not has_children and all(b["kind"] == "heading" for b in blocks[i:end]):
            end += 1  # its text shares a block with the next section, so both get that block
        part = blocks[i:end]
        is_references = bool(REFERENCES_TITLE.match(s["title"]))
        result.append({
            "id": f"s{n + 1}",
            "title": s["title"],
            "level": s["level"],
            "summary": s["summary"],
            "importance": s["importance"],
            "blocks": [b["id"] for b in part],
            "page": part[0]["page"],
            # A bare parent heading and the reference list have nothing to rewrite.
            "readable": not is_references and any(b["kind"] in ("text", "caption") for b in part),
        })
    return result


def _reference_list(blocks: list[dict]) -> dict[int, dict]:
    """Sections for the reference list and for the heading after it, by start index.

    The second one keeps an appendix that the model also left out from being hidden in the list.
    """
    headings = [i for i, b in enumerate(blocks) if b["kind"] == "heading"]
    for n, i in enumerate(headings):
        if REFERENCES_TITLE.match(blocks[i]["text"]):
            return {j: {"title": " ".join(blocks[j]["text"].split()), "level": 1, "summary": "", "importance": "skim"}
                    for j in headings[n:n + 2]}
    return {}


def without_citations(value):
    """*value* (text, list or dict) with every [[b1]] removed."""
    if isinstance(value, str):
        return re.sub(r"\s*" + CITATION.pattern, "", value)
    if isinstance(value, list):
        return [without_citations(v) for v in value]
    if isinstance(value, dict):
        return {k: without_citations(v) for k, v in value.items()}
    return value


def cited_ids(text: str) -> list[str]:
    """Block IDs cited in *text*, with ranges such as b3-b5 expanded."""
    ids: list[str] = []
    for group in CITATION.findall(text):
        for item in group.split(","):
            ends = [int(x) for x in re.findall(r"b(\d+)", item)]
            last = min(ends[-1], ends[0] + 200)
            ids.extend(f"b{n}" for n in range(ends[0], last + 1))
    return list(dict.fromkeys(ids))


def check_rewrite(text: str, section: dict, blocks: list[dict]) -> dict:
    """Which of the section's blocks were not cited, and which cited IDs do not exist.

    Returns uncovered and unknown, both lists of block IDs. Headings, figure labels and
    pieces shorter than MIN_UNCOVERED_CHARS are not expected to be cited.
    """
    by_id = {b["id"]: b for b in blocks}
    cited = cited_ids(text)
    uncovered = [i for i in section["blocks"]
                 if i not in cited and by_id[i]["kind"] in ("text", "caption")
                 and len(by_id[i]["text"]) >= MIN_UNCOVERED_CHARS]
    return {"uncovered": uncovered, "unknown": [i for i in cited if i not in by_id]}
