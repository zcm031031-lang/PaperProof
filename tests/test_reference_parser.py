"""参考文献章节识别与条目提取测试（PDR 5.1、10.5 第一步）。"""

from __future__ import annotations

from parsers.reference_parser import (
    detect_reference_section,
    extract_entries,
    matches_supported_title,
)


def _para(index, text, *, is_heading=False, level=None):
    return {
        "index": index,
        "text": text,
        "is_heading": is_heading,
        "heading_level": level,
        "char_start": 0,
        "char_end": len(text),
        "style": "Heading 1" if is_heading else None,
        "section_title": None,
        "has_textbox": False,
        "has_math": False,
        "has_footnote": False,
        "included_in_content": True,
    }


def test_supported_titles_are_recognized_case_insensitively():
    for title in ("参考文献", "参考书目", "References", "REFERENCES", "Bibliography"):
        assert matches_supported_title(title), title
    assert matches_supported_title("参考文献：")
    assert not matches_supported_title("文献综述")
    assert not matches_supported_title("参考文献列表说明")


def test_detect_section_for_heading_and_plain_paragraph():
    heading_map = [
        _para(0, "论文标题"),
        _para(1, "参考文献", is_heading=True, level=1),
        _para(2, "[1] 张三. 论文. 2020."),
    ]
    section = detect_reference_section(heading_map)
    assert section is not None
    assert section["heading_paragraph_index"] == 1
    assert section["paragraph_range"] == [2, 3]

    plain_map = [
        _para(0, "论文标题"),
        _para(1, "参考文献"),
        _para(2, "[1] 张三. 论文. 2020."),
    ]
    assert detect_reference_section(plain_map)["heading_paragraph_index"] == 1


def test_section_ends_at_next_heading():
    para_map = [
        _para(0, "参考文献", is_heading=True, level=1),
        _para(1, "[1] 张三. 论文. 2020."),
        _para(2, "致谢", is_heading=True, level=1),
        _para(3, "感谢导师"),
    ]
    section = detect_reference_section(para_map)
    assert section["paragraph_range"] == [1, 2]


def test_section_ends_at_terminal_title_even_without_style():
    para_map = [
        _para(0, "参考文献"),
        _para(1, "[1] 张三. 论文. 2020."),
        _para(2, "附录"),
        _para(3, "附录内容"),
    ]
    section = detect_reference_section(para_map)
    assert section["paragraph_range"] == [1, 2]


def test_unknown_title_returns_none():
    para_map = [_para(0, "引用文献"), _para(1, "[1] 张三. 论文. 2020.")]
    assert detect_reference_section(para_map) is None


def test_entries_split_by_number_and_join_hanging_indent():
    para_map = [
        _para(0, "[1] 张三. 论文 A."),
        _para(1, "出版社, 2020."),
        _para(2, "[2] 李四. 论文 B."),
        _para(3, "期刊, 2021."),
    ]
    entries = extract_entries(para_map, [0, 4])
    assert [entry["position"] for entry in entries] == [1, 2]
    assert entries[0]["number"] == 1
    assert entries[0]["normalized"] == "张三. 论文 A. 出版社, 2020"
    assert entries[1]["number"] == 2
    assert entries[1]["normalized"] == "李四. 论文 B. 期刊, 2021"


def test_unnumbered_paragraphs_become_separate_entries():
    para_map = [
        _para(0, "张三. 论文 A. 2020."),
        _para(1, "李四. 论文 B. 2021."),
    ]
    entries = extract_entries(para_map, [0, 2])
    assert len(entries) == 2
    assert entries[0]["number"] is None
    assert entries[1]["number"] is None


def test_empty_paragraphs_are_ignored():
    para_map = [_para(0, " "), _para(1, "[1] 张三. 论文. 2020."), _para(2, "")]
    entries = extract_entries(para_map, [0, 3])
    assert len(entries) == 1
