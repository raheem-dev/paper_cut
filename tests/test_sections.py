from paper_cut.sections import build_sections, check_rewrite, cited_ids, without_citations

TEXT = "A passage that is long enough to matter."


def block(n, kind="text", text=TEXT):
    return {"id": f"b{n}", "page": 1, "bbox": [0, 0, 1, 1], "kind": kind, "text": text}


def section(title, start, level=1):
    return {"title": title, "level": level, "start_block": start, "summary": "", "importance": "core"}


def test_sections_end_where_the_next_begins_and_bad_starts_are_dropped():
    blocks = [block(1, "heading"), block(2), block(3, "heading"), block(4, "heading"), block(5), block(6)]
    raw = [section("4.1 Data", "b4", level=2), section("Abstract", "b1"), section("4 Experiments", "b3"),
           section("Invented", "b99"), section("Duplicate", "b1"), section("References", "b6")]
    result = build_sections(raw, blocks)
    assert [(s["id"], s["title"], s["blocks"]) for s in result] == [
        ("s1", "Abstract", ["b1", "b2"]), ("s2", "4 Experiments", ["b3"]),
        ("s3", "4.1 Data", ["b4", "b5"]), ("s4", "References", ["b6"])]
    assert [s["readable"] for s in result] == [True, False, True, False]


def test_a_section_whose_text_shares_a_block_with_the_next_one_keeps_it():
    blocks = [block(1, "heading"), block(2)]
    result = build_sections([section("5 Conclusion", "b1"), section("Acknowledgement", "b2")], blocks)
    assert [s["blocks"] for s in result] == [["b1", "b2"], ["b2"]]
    assert result[0]["readable"]


def test_only_a_bare_references_title_is_the_reference_list():
    blocks = [block(1), block(2), block(3)]
    raw = [section("3. Learning from References", "b1"), section("7. References", "b2"),
           section("BIBLIOGRAPHY", "b3")]
    assert [s["readable"] for s in build_sections(raw, blocks)] == [True, False, False]


def test_citations_accept_lists_and_ranges():
    assert cited_ids("One. [[b1]] Two. [[b3, b4]] Three. [[b6-b8,b3]] Not [a9] or b9.") == [
        "b1", "b3", "b4", "b6", "b7", "b8"]


def test_citations_are_removed_from_the_map():
    assert without_citations({"a": ["It works. [[b1,b2]]"], "n": 1}) == {"a": ["It works."], "n": 1}


def test_check_lists_missing_passages_and_invented_ids():
    blocks = [block(1, "heading"), block(2), block(3, "caption"), block(4, "label"), block(5, text="tr")]
    sec = {"blocks": [b["id"] for b in blocks]}
    assert check_rewrite("Text. [[b2]] More. [[b42]]", sec, blocks) == {
        "uncovered": ["b3"], "unknown": ["b42"]}


def test_citations_written_as_separate_brackets_count_too():
    text = "One [[b7],[b8]]. Two [[b9], [b10]]. Three [[b11]]."
    assert cited_ids(text) == ["b7", "b8", "b9", "b10", "b11"]
    assert without_citations(text) == "One. Two. Three."


def test_a_start_block_may_be_written_as_its_whole_tag():
    blocks = [block(1, "heading"), block(2), block(3, "heading"), block(4)]
    result = build_sections([section("Abstract", "b1 p1 heading"), section("1 Intro", "[b3 p1 heading]")], blocks)
    assert [s["blocks"] for s in result] == [["b1", "b2"], ["b3", "b4"]]


def test_citations_in_single_brackets_are_accepted():
    text = "One [b5]. Two [b7, b8]. Three [b9], [b10]. Four [b11-b13]."
    assert cited_ids(text) == ["b5", "b7", "b8", "b9", "b10", "b11", "b12", "b13"]
    assert without_citations(text) == "One. Two. Three. Four."


def test_a_reference_list_the_model_left_out_gets_its_own_section():
    blocks = [block(1, "heading", "7. Conclusion"), block(2), block(3, "heading", "References"), block(4),
              block(5, "heading", "A Appendix"), block(6)]
    result = build_sections([section("7. Conclusion", "b1")], blocks)
    assert [(s["title"], s["blocks"], s["readable"]) for s in result] == [
        ("7. Conclusion", ["b1", "b2"], True), ("References", ["b3", "b4"], False),
        ("A Appendix", ["b5", "b6"], True)]
    # A list the model did find is left as it is.
    result = build_sections([section("7. Conclusion", "b1"), section("References", "b3")], blocks)
    assert [s["blocks"] for s in result] == [["b1", "b2"], ["b3", "b4", "b5", "b6"]]
