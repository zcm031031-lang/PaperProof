"""正文引用提取与编号匹配测试（PDR 5.3、10.1）。"""

from __future__ import annotations

from parsers import citation_parser


def _para(text: str, index: int = 0, *, source: str = "paragraph") -> dict:
    return {
        "index": index,
        "text": text,
        "source": source,
        "section_title": "正文",
        "included_in_content": True,
        "has_textbox": False,
        "has_footnote": False,
    }


def _numbers(result: dict) -> list[int]:
    return [item["ref_number"] for item in result["occurrences"]]


def test_supported_formats_occurrence_and_distinct_counts():
    result = citation_parser.parse_citations(
        [_para("[1] 与 [1,2]、[1, 2, 3]、[1-3]、[1,3-5] 以及中文逗号 [2，4]。")]
    )
    assert _numbers(result) == [1, 1, 2, 1, 2, 3, 1, 2, 3, 1, 3, 4, 5, 2, 4]
    assert result["occurrence_count"] == 15
    assert result["distinct_reference_count"] == 5
    assert result["issue_count"] == 0


def test_group_shares_raw_token_and_positions_but_splits_items():
    result = citation_parser.parse_citations([_para("前文 [1,3-5] 后文")])
    assert result["occurrence_count"] == 4
    assert result["group_count"] == 1
    first = result["occurrences"][0]
    assert first["raw_token"] == "[1,3-5]"
    assert (first["char_start"], first["char_end"]) == (3, 10)
    assert [item["item_index"] for item in result["occurrences"]] == [0, 1, 2, 3]
    assert all(item["item_count"] == 4 for item in result["occurrences"])
    assert first["pattern_kind"] == "mixed"


def test_duplicate_scan_at_same_position_is_counted_once():
    duplicate = [_para("同一段 [1,2]", index=0), _para("同一段 [1,2]", index=0)]
    result = citation_parser.parse_citations(duplicate)
    assert result["occurrence_count"] == 2


def test_ambiguous_year_like_is_diagnostic_not_citation():
    result = citation_parser.parse_citations([_para("发表于 [2024]，另见 [1999]。")])
    assert result["occurrences"] == []
    assert result["ambiguous_year_like_count"] == 2
    assert {issue["code"] for issue in result["issues"]} == {"ambiguous_year_like"}


def test_reverse_range_and_oversize_and_illegal_number():
    result = citation_parser.parse_citations(
        [_para("[5-3]、[1-50]、[0]、[0-2]。")]
    )
    assert result["occurrences"] == []
    codes = [issue["code"] for issue in result["issues"]]
    assert "invalid_range" in codes
    assert "range_too_large" in codes
    assert codes.count("illegal_number") == 2


def test_incomplete_and_invalid_tokens_are_disclosed():
    result = citation_parser.parse_citations([_para("[1,]、[1,2、[1a]。")])
    assert result["occurrences"] == []
    codes = sorted(issue["code"] for issue in result["issues"])
    assert "incomplete_token" in codes
    assert "invalid_token" in codes
    assert all(issue["raw_token"] for issue in result["issues"])


def test_non_numeric_brackets_are_ignored_without_noise():
    result = citation_parser.parse_citations([_para("[注] 与 [见附录] 不是引用。")])
    assert result["occurrences"] == []
    assert result["issues"] == []


def test_toc_page_number_and_reference_section_are_excluded():
    para_map = [
        _para("目录 第一章 ........ 12", index=0),
        _para("- 3 -", index=1),
        _para("正文引用 [1]", index=2),
        _para("[2] 参考文献章节条目", index=3),
    ]
    result = citation_parser.parse_citations(para_map, reference_section_range=[3, 4])
    assert _numbers(result) == [1]
    assert result["excluded_paragraphs"]["toc_or_page_number"] == 2
    assert result["excluded_paragraphs"]["reference_section"] == 1
    assert result["scanned_paragraphs"] == 1


def test_table_rows_keep_source_and_positions():
    result = citation_parser.parse_citations(
        [_para("[1] 表格内引用", index=4, source="table")]
    )
    assert result["occurrences"][0]["source"] == "table"
    assert result["occurrences"][0]["paragraph_index"] == 4


def test_resolve_citations_covers_all_statuses():
    occurrences = citation_parser.parse_citations(
        [_para("[1] [2] [3] [4] [5] [7] [9]")]
    )["occurrences"]
    active = [
        {"reference_id": 11, "seq_no": 1, "text": "[1] 有效文献"},
        {"reference_id": 12, "seq_no": 2, "text": "[2] 有效文献"},
        {"reference_id": 13, "seq_no": 4, "text": ""},
        {"reference_id": 14, "seq_no": 5, "text": "[5] 有效文献"},
        {"reference_id": 15, "seq_no": 6, "text": "[6] 未被引用"},
        {"reference_id": 16, "seq_no": 8, "text": "[8] 未被引用"},
    ]
    deleted = [{"reference_id": 17, "seq_no": 3, "text": "[3] 已删除"}]

    result = citation_parser.resolve_citations(occurrences, active, deleted)
    statuses = {
        item["ref_number"]: item["resolve_status"] for item in result["occurrences"]
    }
    assert statuses[1] == "matched"
    assert statuses[2] == "matched"
    assert statuses[3] == "soft_deleted"
    assert statuses[4] == "empty_text"
    assert statuses[5] == "matched"
    assert statuses[7] == "internal_gap"
    assert statuses[9] == "out_of_range"
    assert result["dangling_occurrence_count"] == 4
    assert [item["seq_no"] for item in result["uncited_references"]] == [6, 8]


def test_resolve_multiple_entries_for_one_number_is_not_matched():
    occurrences = citation_parser.parse_citations([_para("[1]")])["occurrences"]
    active = [
        {"reference_id": 21, "seq_no": 1, "text": "[1] 条目甲"},
        {"reference_id": 22, "seq_no": 1, "text": "[1] 条目乙"},
    ]
    result = citation_parser.resolve_citations(occurrences, active, [])
    assert result["occurrences"][0]["resolve_status"] == "ambiguous_mapping"
    assert result["dangling_occurrence_count"] == 1


def test_check_numbering_detects_gap_and_duplicate():
    assert citation_parser.check_numbering(
        [{"seq_no": 1}, {"seq_no": 2}, {"seq_no": 3}]
    ) == []
    assert citation_parser.check_numbering(
        [{"seq_no": 1}, {"seq_no": 3}]
    )[0]["code"] == "numbering_not_contiguous"
    assert citation_parser.check_numbering(
        [{"seq_no": 1}, {"seq_no": 1}]
    )[0]["code"] == "numbering_duplicate"
    assert citation_parser.check_numbering(
        [{"seq_no": 1}, {"seq_no": None}]
    )[0]["code"] == "numbering_null"


# ---------------------------------------------------------------- 上标数字引用


def _para_with_super(text: str, tokens: list[dict], index: int = 0) -> dict:
    paragraph = _para(text, index=index)
    paragraph["superscript_tokens"] = tokens
    paragraph["has_superscript_number"] = bool(tokens)
    return paragraph


def test_superscript_generates_occurrence_with_exact_position():
    paragraph = _para_with_super(
        "研究结果表明1。", [{"start": 6, "end": 7, "text": "1", "run_count": 1}]
    )
    result = citation_parser.parse_citations([paragraph])
    assert result["occurrence_count"] == 1
    assert result["superscript_occurrence_count"] == 1
    item = result["occurrences"][0]
    assert item["ref_number"] == 1
    assert (item["char_start"], item["char_end"]) == (6, 7)
    assert item["raw_token"] == "1"
    assert item["pattern_kind"] == "superscript"
    assert item["citation_type"] == "superscript"
    assert item["basis"] == "superscript_run"
    assert item["item_count"] == 1


def test_superscript_list_generates_multiple_occurrences():
    paragraph = _para_with_super(
        "结论1，2成立", [{"start": 2, "end": 5, "text": "1，2", "run_count": 3}]
    )
    result = citation_parser.parse_citations([paragraph])
    assert _numbers(result) == [1, 2]
    assert [item["item_index"] for item in result["occurrences"]] == [0, 1]
    assert all(item["item_count"] == 2 for item in result["occurrences"])
    assert all(item["run_count"] == 3 for item in result["occurrences"])


def test_superscript_multi_run_number_is_single_occurrence():
    paragraph = _para_with_super(
        "见文献12。", [{"start": 3, "end": 5, "text": "12", "run_count": 2}]
    )
    result = citation_parser.parse_citations([paragraph])
    assert _numbers(result) == [12]
    assert result["superscript_signal_count"] == 0


def test_superscript_year_like_is_signal_not_citation():
    paragraph = _para_with_super(
        "数据2023。", [{"start": 2, "end": 6, "text": "2023", "run_count": 1}]
    )
    result = citation_parser.parse_citations([paragraph])
    assert result["occurrences"] == []
    assert result["superscript_signal_count"] == 1
    assert result["superscript_signals"][0]["code"] == "ambiguous_year_like"


def test_superscript_after_digit_is_treated_as_exponent():
    paragraph = _para_with_super(
        "面积为10²。", [{"start": 5, "end": 6, "text": "2", "run_count": 1}]
    )
    result = citation_parser.parse_citations([paragraph])
    assert result["occurrences"] == []
    assert result["superscript_signals"][0]["code"] == "superscript_after_digit"


def test_superscript_without_digits_is_signal_only():
    paragraph = _para_with_super(
        "见注abc", [{"start": 2, "end": 5, "text": "abc", "run_count": 1}]
    )
    result = citation_parser.parse_citations([paragraph])
    assert result["occurrences"] == []
    assert result["superscript_signals"][0]["code"] == "superscript_no_digits"


def test_superscript_inside_bracket_is_counted_once():
    paragraph = _para_with_super(
        "前文 [1] 后文", [{"start": 4, "end": 5, "text": "1", "run_count": 1}]
    )
    result = citation_parser.parse_citations([paragraph])
    assert result["occurrence_count"] == 1
    assert result["occurrences"][0]["pattern_kind"] == "single"
    assert result["superscript_occurrence_count"] == 0


def test_superscript_and_bracket_mixed_numbers():
    paragraph = _para_with_super(
        "[1] 与 2", [{"start": 6, "end": 7, "text": "2", "run_count": 1}]
    )
    result = citation_parser.parse_citations([paragraph])
    assert _numbers(result) == [1, 2]
    assert result["group_count"] == 2
    assert result["distinct_reference_count"] == 2


def test_superscript_invalid_position_does_not_create_citation():
    paragraph = _para_with_super(
        "文本1", [{"start": 9, "end": 10, "text": "1", "run_count": 1}]
    )
    result = citation_parser.parse_citations([paragraph])
    assert result["occurrences"] == []
    assert result["superscript_signals"][0]["code"] == "invalid_position"
