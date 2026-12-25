"""四类差异匹配器测试（PDR 10.5 第三–六步、ADR-013）。"""

from __future__ import annotations

import pytest

from parsers.reference_list_matcher import (
    CATEGORY_DOCX_ONLY,
    CATEGORY_SYSTEM_ONLY,
    CATEGORY_TEXT_MISMATCH,
    CATEGORY_UNRESOLVED,
    IDENTITY_BASIS_DEFAULT_ENABLED,
    match_reference_lists,
)
from parsers.normalization import normalize_reference


def _docx(items):
    entries = []
    for index, item in enumerate(items, start=1):
        number = item.get("number") if isinstance(item, dict) else None
        text = item["text"] if isinstance(item, dict) else item
        normalized = normalize_reference(text)
        entries.append(
            {
                "position": index,
                "number": number if number is not None else normalized["number"],
                "raw_text": text,
                "normalized": normalized["normalized"],
                "doi": normalized["doi"],
            }
        )
    return entries


def _system(items):
    entries = []
    for index, item in enumerate(items, start=1):
        text = item["text"] if isinstance(item, dict) else item
        normalized = normalize_reference(text)
        entries.append(
            {
                "reference_id": 100 + index,
                "seq_no": index,
                "raw_text": text,
                "normalized": normalized["normalized"],
                "doi": normalized["doi"],
            }
        )
    return entries


def test_exact_match_is_synced_candidate():
    result = match_reference_lists(_docx(["张三. 论文. 2020"]), _system(["张三. 论文. 2020"]))
    assert result["all_matched"] is True
    assert result["matched_count"] == 1
    assert result["differences"] == []


def test_punctuation_whitespace_number_and_doi_differences_still_match():
    docx = _docx(["[1] 张三, 论文 A, DOI: 10.1000/ABC。", "[2] 李四\n论文 B 2021"])
    system = _system(
        ["张三, 论文 A, https://doi.org/10.1000/abc", "李四 论文 B 2021."]
    )
    result = match_reference_lists(docx, system)
    assert result["all_matched"] is True
    assert result["matched_count"] == 2


def test_same_position_different_unique_text_defaults_to_unresolved():
    result = match_reference_lists(_docx(["张三. 论文 A"]), _system(["李四. 论文 B"]))
    assert result["all_matched"] is False
    assert result["identity_basis_enabled"] is IDENTITY_BASIS_DEFAULT_ENABLED is False
    assert result["category_counts"][CATEGORY_TEXT_MISMATCH] == 0
    assert result["category_counts"][CATEGORY_UNRESOLVED] == 1
    diff = result["differences"][0]
    assert diff["docx_text"] == "张三. 论文 A"
    assert diff["system_text"] == "李四. 论文 B"
    assert diff["basis"] == "identity_basis_disabled"


def test_same_position_different_text_with_doi_identity_enabled_is_text_mismatch():
    result = match_reference_lists(
        _docx(["张三. 论文 A. DOI:10.1000/ABC"]),
        _system(["张三. 论文 A 修订版. doi:10.1000/abc"]),
        identity_basis_enabled=True,
    )
    assert result["identity_basis_enabled"] is True
    assert result["category_counts"][CATEGORY_TEXT_MISMATCH] == 1
    assert result["differences"][0]["basis"] == "doi_identity"
    assert "DOI" in result["differences"][0]["basis_label"]


def test_same_position_different_text_with_doi_identity_enabled_but_disabled_switch_downgrades():
    # 同一输入在默认关闭时不得判文本不一致，必须降级为无法唯一确定。
    result = match_reference_lists(
        _docx(["张三. 论文 A. DOI:10.1000/ABC"]),
        _system(["张三. 论文 A 修订版. doi:10.1000/abc"]),
        identity_basis_enabled=False,
    )
    assert result["category_counts"][CATEGORY_TEXT_MISMATCH] == 0
    assert result["category_counts"][CATEGORY_UNRESOLVED] == 1
    assert result["differences"][0]["basis"] == "identity_basis_disabled"


def test_docx_only_when_system_has_no_counterpart():
    result = match_reference_lists(
        _docx(["张三. 论文 A", "王五. 论文 C"]), _system(["张三. 论文 A"])
    )
    assert result["category_counts"][CATEGORY_DOCX_ONLY] == 1
    assert result["differences"][0]["docx_text"] == "王五. 论文 C"


def test_system_only_when_docx_has_no_counterpart():
    result = match_reference_lists(
        _docx(["张三. 论文 A"]), _system(["张三. 论文 A", "王五. 论文 C"])
    )
    assert result["category_counts"][CATEGORY_SYSTEM_ONLY] == 1
    assert result["differences"][0]["system_text"] == "王五. 论文 C"


def test_duplicate_text_is_unresolved_not_text_mismatch():
    result = match_reference_lists(
        _docx(["张三. 论文 A", "张三. 论文 A"]), _system(["李四. 论文 B"])
    )
    assert result["category_counts"][CATEGORY_UNRESOLVED] >= 1
    assert result["category_counts"][CATEGORY_TEXT_MISMATCH] == 0


def test_multiple_candidates_are_unresolved():
    # A 在系统侧出现两次且与 DOCX 侧位置不对应 → 无法唯一确定。
    result = match_reference_lists(
        _docx(["A 文献", "B 文献", "X 文献"]),
        _system(["B 文献", "A 文献", "A 文献"]),
    )
    assert result["has_unresolved"] is True
    assert result["category_counts"][CATEGORY_UNRESOLVED] >= 1


def test_reorder_same_set_matches_via_unique_pairing():
    result = match_reference_lists(
        _docx(["A 文献", "B 文献"]), _system(["B 文献", "A 文献"])
    )
    assert result["all_matched"] is True


def test_doi_identity_requires_unique_doi_on_both_sides():
    result = match_reference_lists(
        _docx(["张三. 论文 A. DOI:10.1000/x", "王五. 论文 C. DOI:10.1000/x"]),
        _system(
            [
                "张三. 论文 A 修订. DOI:10.1000/x",
                "钱七. 论文 E. DOI:10.1000/x",
            ]
        ),
        identity_basis_enabled=True,
    )
    assert result["category_counts"][CATEGORY_TEXT_MISMATCH] == 0
    assert result["category_counts"][CATEGORY_UNRESOLVED] == 2
    assert {item["basis"] for item in result["differences"]} == {"doi_ambiguous"}


@pytest.mark.parametrize(
    "docx_items,system_items,identity_enabled,expected",
    [
        (
            ["张三. 论文 A. 2020"],
            ["张三. 论文 A. 2020"],
            None,
            {"matched": 1, "docx_only": 0, "system_only": 0, "text_mismatch": 0, "unresolved": 0},
        ),
        (
            ["张三. 论文 A. 2020", "王五. 论文 C. 2022"],
            ["张三. 论文 A. 2020"],
            None,
            {"matched": 1, "docx_only": 1, "system_only": 0, "text_mismatch": 0, "unresolved": 0},
        ),
        (
            ["张三. 论文 A. 2020"],
            ["张三. 论文 A. 2020", "王五. 论文 C. 2022"],
            None,
            {"matched": 1, "docx_only": 0, "system_only": 1, "text_mismatch": 0, "unresolved": 0},
        ),
        (
            ["张三. 论文 A"],
            ["李四. 论文 B"],
            None,
            {"matched": 0, "docx_only": 0, "system_only": 0, "text_mismatch": 0, "unresolved": 1},
        ),
        (
            ["张三. 论文 A. DOI:10.1000/ABC"],
            ["张三. 论文 A 修订版. DOI:10.1000/abc"],
            True,
            {"matched": 0, "docx_only": 0, "system_only": 0, "text_mismatch": 1, "unresolved": 0},
        ),
        (
            ["张三. 论文 A. DOI:10.1000/ABC"],
            ["张三. 论文 A 修订版. DOI:10.1000/abc"],
            None,
            {"matched": 0, "docx_only": 0, "system_only": 0, "text_mismatch": 0, "unresolved": 1},
        ),
        (
            ["A 文献", "B 文献"],
            ["B 文献", "A 文献"],
            None,
            {"matched": 2, "docx_only": 0, "system_only": 0, "text_mismatch": 0, "unresolved": 0},
        ),
        (
            ["张三. 论文 A", "张三. 论文 A"],
            ["李四. 论文 B"],
            None,
            {"matched": 0, "docx_only": 1, "system_only": 0, "text_mismatch": 0, "unresolved": 1},
        ),
    ],
    ids=[
        "exact",
        "docx_only",
        "system_only",
        "position_diff_no_identity",
        "doi_identity_on_text_mismatch",
        "doi_identity_off_unresolved",
        "reorder_unique_pairing",
        "duplicate_and_position_unresolved",
    ],
)
def test_eight_classification_cases(docx_items, system_items, identity_enabled, expected):
    result = match_reference_lists(
        _docx(docx_items),
        _system(system_items),
        identity_basis_enabled=identity_enabled,
    )
    counts = result["category_counts"]
    assert result["matched_count"] == expected["matched"]
    assert counts[CATEGORY_DOCX_ONLY] == expected["docx_only"]
    assert counts[CATEGORY_SYSTEM_ONLY] == expected["system_only"]
    assert counts[CATEGORY_TEXT_MISMATCH] == expected["text_mismatch"]
    assert counts[CATEGORY_UNRESOLVED] == expected["unresolved"]
    if expected["unresolved"]:
        assert result["all_matched"] is False


def test_duplicate_text_without_counterpart_is_unresolved_basis():
    result = match_reference_lists(_docx(["张三. 论文 A", "张三. 论文 A"]), [])
    assert result["category_counts"][CATEGORY_UNRESOLVED] == 2
    assert {item["basis"] for item in result["differences"]} == {"duplicate_text"}


def test_delete_and_add_yields_both_docx_only_and_system_only():
    result = match_reference_lists(
        _docx(["张三. 论文 A", "王五. 论文 C"]),
        _system(["李四. 论文 B", "张三. 论文 A"]),
    )
    assert result["category_counts"][CATEGORY_DOCX_ONLY] == 1
    assert result["category_counts"][CATEGORY_SYSTEM_ONLY] == 1
    assert result["all_matched"] is False


def test_every_difference_carries_required_fields():
    result = match_reference_lists(
        _docx(["张三. 论文 A", "王五. 论文 C"]), _system(["李四. 论文 B"])
    )
    for item in result["differences"]:
        for key in (
            "category",
            "category_label",
            "basis",
            "basis_label",
            "docx_position",
            "docx_text",
            "system_seq_no",
            "system_text",
            "suggestion",
        ):
            assert key in item
