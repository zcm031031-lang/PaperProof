"""PDR 10.5 第二步：确定性归一化样例测试。"""

from __future__ import annotations

from parsers.normalization import (
    extract_doi,
    normalize_reference,
    normalize_text,
    strip_number_prefix,
)


def test_nfc_and_fullwidth_punctuation_are_unified():
    # PDR 样例：全角括号/标点应能与半角形式比较为同一文本。
    assert normalize_text("张三（2020）") == "张三(2020)"
    assert normalize_text("张三，2020。") == "张三,2020"


def test_whitespace_collapsed_and_newlines_become_spaces():
    assert normalize_text("  张三   2020 ") == "张三 2020"
    assert normalize_text("张三\n2020") == "张三 2020"
    assert normalize_text("张三\r\n2020") == "张三 2020"


def test_number_prefixes_are_stripped_and_recorded():
    for raw in ("[3] 张三. 论文", "(3) 张三. 论文", "3. 张三. 论文", "（3）张三. 论文"):
        number, remainder = strip_number_prefix(normalize_text(raw))
        assert number == 3, raw
        assert remainder == "张三. 论文", raw


def test_number_prefix_is_not_stripped_mid_text():
    number, remainder = strip_number_prefix("张三 3. 论文")
    assert number is None
    assert remainder == "张三 3. 论文"


def test_terminal_punctuation_removed_but_author_separators_and_year_parens_kept():
    assert normalize_text("张三, 李四 (2020).") == "张三, 李四 (2020)"
    assert normalize_text("张三; 李四 (2020);") == "张三; 李四 (2020)"


def test_doi_variants_normalize_identically():
    variants = [
        "DOI: 10.1000/ABC",
        "https://doi.org/10.1000/ABC",
        "http://dx.doi.org/10.1000/abc",
        "doi:10.1000/Abc",
    ]
    normalized = {normalize_text(value) for value in variants}
    assert normalized == {"10.1000/abc"}
    assert extract_doi(variants[0]) == "10.1000/abc"
    assert extract_doi(variants[1]) == "10.1000/abc"


def test_doi_trailing_punctuation_removed():
    assert extract_doi("见 doi:10.1000/XYZ.") == "10.1000/xyz"
    assert normalize_text("文献 DOI:10.1000/XYZ.") == "文献 10.1000/xyz"


def test_normalize_reference_returns_parts():
    result = normalize_reference("[12] 张三，论文标题，2020。\nDOI: 10.1000/ABC")
    assert result["number"] == 12
    assert result["normalized"] == "张三,论文标题,2020. 10.1000/abc"
    assert result["doi"] == "10.1000/abc"


def test_empty_and_none_are_safe():
    assert normalize_text(None) == ""
    assert normalize_text("   ") == ""
    assert normalize_reference(None)["normalized"] == ""
