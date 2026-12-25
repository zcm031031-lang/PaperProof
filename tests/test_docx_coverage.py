"""解析覆盖判定测试（PDR 5.1、10.5 第一步；ADR-013 实现边界）。

覆盖规则：只有**参考文献章节范围内**的未支持结构才会导致 ``unknown``；
页眉页脚、封面表格、章节外文本框/公式/普通表格只做全篇声明，不影响章节判定。
"""

from __future__ import annotations

from parsers import docx_parser


def _parse(make_docx, paragraphs, **kwargs) -> dict:
    return docx_parser.parse_docx_bytes(make_docx(paragraphs, **kwargs))


def _paragraphs(entries=("[1] 张三. 论文 A. 2020.", "[2] 李四. 论文 B. 2021.")):
    return [("论文标题", None), ("参考文献", "Heading 1")] + [
        (entry, None) for entry in entries
    ]


def test_section_fully_supported_is_sufficient(make_docx):
    parsed = _parse(make_docx, _paragraphs())
    coverage = parsed["scan_coverage"]
    assert parsed["reference_section"] is not None
    assert coverage["section_coverage_sufficient"] is True
    assert coverage["section_affecting_unsupported"] == []
    assert parsed["reference_section"]["entry_count"] == 2


def test_textbox_outside_section_does_not_make_unknown(make_docx):
    parsed = _parse(make_docx, _paragraphs(), textbox_at=0)
    coverage = parsed["scan_coverage"]
    assert coverage["section_coverage_sufficient"] is True
    assert coverage["section_affecting_unsupported"] == []
    assert any("文本框" in item for item in coverage["global_uncovered"])


def test_math_outside_section_does_not_make_unknown(make_docx):
    parsed = _parse(make_docx, _paragraphs(), math_at=0)
    coverage = parsed["scan_coverage"]
    assert coverage["section_coverage_sufficient"] is True
    assert coverage["section_affecting_unsupported"] == []
    assert any("公式" in item for item in coverage["global_uncovered"])


def test_cover_table_outside_section_does_not_make_unknown(make_docx):
    parsed = _parse(make_docx, _paragraphs(), table_after=0)
    coverage = parsed["scan_coverage"]
    assert coverage["section_coverage_sufficient"] is True
    assert coverage["unsupported"]["tables"] == 1
    assert coverage["unsupported"]["tables_fully_parsed"] == 1
    assert not any("表格" in item for item in coverage["global_uncovered"])


def test_headers_and_footers_do_not_make_unknown(make_docx):
    parsed = _parse(
        make_docx,
        _paragraphs(),
        header_text="学校页眉",
        footer_text="页码 1",
    )
    coverage = parsed["scan_coverage"]
    assert coverage["section_coverage_sufficient"] is True
    assert coverage["section_affecting_unsupported"] == []
    assert any("页眉/页脚" in item for item in coverage["global_uncovered"])


def test_textbox_inside_section_makes_unknown(make_docx):
    parsed = _parse(make_docx, _paragraphs(), textbox_at=2)
    coverage = parsed["scan_coverage"]
    assert coverage["section_coverage_sufficient"] is False
    assert any("文本框" in item for item in coverage["section_affecting_unsupported"])
    assert any(
        issue["code"] == "reference_section_coverage_insufficient"
        for issue in coverage["issues"]
    )


def test_math_inside_section_makes_unknown(make_docx):
    parsed = _parse(make_docx, _paragraphs(), math_at=3)
    coverage = parsed["scan_coverage"]
    assert coverage["section_coverage_sufficient"] is False
    assert any("公式" in item for item in coverage["section_affecting_unsupported"])


def test_fully_parsed_table_inside_section_does_not_make_unknown(make_docx):
    parsed = _parse(make_docx, _paragraphs(), table_after=3)
    coverage = parsed["scan_coverage"]
    assert coverage["section_coverage_sufficient"] is True
    assert coverage["unsupported"]["tables_fully_parsed"] == 1
    assert coverage["section_affecting_unsupported"] == []
    # 表格行应作为章节内容参与条目抽取，而不是被静默丢弃。
    assert any(
        paragraph.get("source") == "table" for paragraph in parsed["para_map"]
    )


def test_table_with_textbox_inside_section_makes_unknown(make_docx):
    parsed = _parse(make_docx, _paragraphs(), table_textbox_after=3)
    coverage = parsed["scan_coverage"]
    assert coverage["section_coverage_sufficient"] is False
    assert any(
        "表格" in item for item in coverage["section_affecting_unsupported"]
    )
    assert coverage["unsupported"]["tables_partially_parsed"] == 1


def test_section_not_found_or_empty_entries_is_insufficient(make_docx):
    missing = _parse(
        make_docx,
        [("论文标题", None), ("引用文献", "Heading 1"), ("[1] 张三. 论文 A.", None)],
    )
    assert missing["reference_section"] is None
    assert missing["scan_coverage"]["section_coverage_sufficient"] is False
    assert any(
        issue["code"] == "reference_section_not_found"
        for issue in missing["scan_coverage"]["issues"]
    )

    empty = _parse(make_docx, [("论文标题", None), ("参考文献", "Heading 1")])
    coverage = empty["scan_coverage"]
    assert coverage["section_coverage_sufficient"] is False
    assert any("未抽取到任何条目" in item for item in coverage["section_affecting_unsupported"])


def test_truly_empty_table_inside_section_does_not_make_unknown(make_docx):
    paragraphs = [("论文标题", None), ("参考文献", "Heading 1"), ("[1] 张三. 论文 A.", None)]
    parsed = _parse(make_docx, paragraphs, empty_table_after=1)
    coverage = parsed["scan_coverage"]
    assert coverage["section_coverage_sufficient"] is True
    block = coverage["table_blocks"][0]
    assert block["has_content"] is False
    assert block["fully_parsed"] is True


def test_unsupported_only_table_inside_section_makes_unknown(make_docx):
    paragraphs = [("论文标题", None), ("参考文献", "Heading 1"), ("[1] 张三. 论文 A.", None)]
    parsed = _parse(make_docx, paragraphs, table_unsupported_only_after=1)
    coverage = parsed["scan_coverage"]
    assert coverage["section_coverage_sufficient"] is False
    block = coverage["table_blocks"][0]
    assert block["has_content"] is True
    assert block["fully_parsed"] is False
    assert block["entry_count"] == 0
    assert any("表格" in item for item in coverage["section_affecting_unsupported"])


def test_mixed_table_in_body_makes_citation_coverage_unknown(db_path, upload_dir, make_docx):
    from services import paper_service, project_service

    project_id = project_service.create_project("表格覆盖", db_path=db_path)
    data = make_docx(
        [
            ("论文", None),
            ("正文 [1]。", None),
            ("参考文献", "Heading 1"),
            ("[1] 张三. 论文 A.", None),
        ],
        table_textbox_after=1,
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "unknown"
    detail = result["citation_detail"]
    assert any("表格" in reason for reason in detail["coverage"]["reasons"])


def test_citation_inside_body_table_is_scanned(make_docx):
    from parsers import citation_parser

    parsed = _parse(
        make_docx,
        [("论文", None), ("正文", None), ("参考文献", "Heading 1"), ("[1] 张三.", None)],
        table_cells_after=1,
        table_grid=[["表格内引用 [1]"]],
    )
    section = parsed["reference_section"]
    result = citation_parser.parse_citations(
        parsed["para_map"],
        reference_section_range=section["paragraph_range"] if section else None,
    )
    assert [item["ref_number"] for item in result["occurrences"]] == [1]
    assert result["occurrences"][0]["source"] == "table"


def test_citation_inside_reference_table_is_not_scanned_and_becomes_entry(make_docx):
    from parsers import citation_parser

    parsed = _parse(
        make_docx,
        [("论文", None), ("参考文献", "Heading 1")],
        table_cells_after=1,
        table_grid=[["[1] 表格内参考文献"]],
    )
    section = parsed["reference_section"]
    assert section is not None
    assert section["entry_count"] == 1
    result = citation_parser.parse_citations(
        parsed["para_map"], reference_section_range=section["paragraph_range"]
    )
    assert result["occurrences"] == []


def test_adjacent_identical_cells_are_not_deduplicated(make_docx):
    parsed = _parse(
        make_docx,
        [("论文", None)],
        table_cells_after=0,
        table_grid=[["有", "有"]],
    )
    row = next(p for p in parsed["para_map"] if p.get("source") == "table")
    assert row["text"] == "有 有"


def test_merged_cells_are_deduplicated_by_structure(make_docx):
    parsed = _parse(make_docx, [("论文", None)], table_merged_after=0)
    row = next(p for p in parsed["para_map"] if p.get("source") == "table")
    assert row["text"] == "合并内容"


def test_content_limit_counts_utf8_bytes_for_chinese(make_docx, monkeypatch):
    monkeypatch.setattr(docx_parser, "CONTENT_LIMIT_BYTES", 20)
    parsed = _parse(
        make_docx,
        [("标", None), ("题", None), ("中", None), ("文", None), ("测", None), ("试", None)],
    )
    assert parsed["content_text"] == "标\n题\n中\n文\n测"
    assert len(parsed["content_text"].encode("utf-8")) == 19
    assert parsed["scan_coverage"]["content_truncated"] is True
    assert parsed["para_map"][-1]["included_in_content"] is False


def test_content_limit_counts_utf8_bytes_for_english(make_docx, monkeypatch):
    monkeypatch.setattr(docx_parser, "CONTENT_LIMIT_BYTES", 20)
    parsed = _parse(
        make_docx,
        [("aaaa", None), ("bbbb", None), ("cccc", None), ("dddd", None), ("eeee", None)],
    )
    assert parsed["content_text"] == "aaaa\nbbbb\ncccc\ndddd"
    assert len(parsed["content_text"].encode("utf-8")) == 19
    assert parsed["scan_coverage"]["content_truncated"] is True


def test_content_limit_counts_utf8_bytes_for_mixed_text(make_docx, monkeypatch):
    monkeypatch.setattr(docx_parser, "CONTENT_LIMIT_BYTES", 20)
    parsed = _parse(
        make_docx,
        [("中文", None), ("abc", None), ("汉字", None), ("xy", None), ("z", None)],
    )
    assert parsed["content_text"] == "中文\nabc\n汉字\nxy"
    assert len(parsed["content_text"].encode("utf-8")) == 20
    assert parsed["scan_coverage"]["content_truncated"] is True


# ---------------------------------------------------------------- 上标数字位置


def _single_para(make_docx, plan: list[tuple[str, str]]) -> dict:
    parsed = _parse(make_docx, [("占位", None)], run_plans={0: plan})
    return parsed["para_map"][0]


def test_superscript_in_independent_run_has_exact_position(make_docx):
    paragraph = _single_para(
        make_docx,
        [("研究结果表明", "normal"), ("1", "super"), ("。", "normal")],
    )
    assert paragraph["text"] == "研究结果表明1。"
    assert paragraph["has_superscript_number"] is True
    tokens = paragraph["superscript_tokens"]
    assert len(tokens) == 1
    assert tokens[0] == {"start": 6, "end": 7, "text": "1", "run_count": 1}


def test_superscript_split_across_runs_is_merged_with_position(make_docx):
    paragraph = _single_para(
        make_docx,
        [("见文献", "normal"), ("1", "super"), ("2", "super"), ("。", "normal")],
    )
    assert paragraph["text"] == "见文献12。"
    tokens = paragraph["superscript_tokens"]
    assert len(tokens) == 1
    assert tokens[0]["text"] == "12"
    assert (tokens[0]["start"], tokens[0]["end"]) == (3, 5)
    assert tokens[0]["run_count"] == 2


def test_superscript_list_in_superscript_runs_is_one_token(make_docx):
    paragraph = _single_para(
        make_docx,
        [("结论", "normal"), ("1", "super"), ("，", "super"), ("2", "super"), ("成立", "normal")],
    )
    assert paragraph["text"] == "结论1，2成立"
    tokens = paragraph["superscript_tokens"]
    assert len(tokens) == 1
    assert tokens[0]["text"] == "1，2"
    assert (tokens[0]["start"], tokens[0]["end"]) == (2, 5)


def test_plain_numbers_are_not_marked_superscript(make_docx):
    paragraph = _single_para(
        make_docx,
        [("2023 年共 12 项数据", "normal")],
    )
    assert paragraph["has_superscript_number"] is False
    assert paragraph["superscript_tokens"] == []


def test_body_and_table_keep_superscript_coverage_flag(make_docx):
    parsed = _parse(
        make_docx,
        [("论文", None), ("正文 [1] 上标", None), ("参考文献", "Heading 1"), ("[1] 张三.", None)],
        superscript_after=1,
        table_cells_after=1,
        table_grid=[["表格内容"]],
    )
    paragraph = parsed["para_map"][1]
    assert paragraph["text"].endswith("1")
    assert paragraph["has_superscript_number"] is True
    assert paragraph["superscript_tokens"][0]["text"] == "1"
    table_row = next(p for p in parsed["para_map"] if p.get("source") == "table")
    assert table_row["superscript_tokens"] == []

