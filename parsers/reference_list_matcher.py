"""参考文献章节与系统列表的确定性匹配（PDR 10.5 第三步–第六步）。

硬性规则：
1. 只允许**归一化全文完全相等**建立配对；禁止任何相似度/模糊匹配。
2. 位置相同但文本不同，不得仅凭位置认定同一文献。
3. 剩余项只有在两侧都**恰好出现一次**时才配对。
4. 四类差异：``docx_only``、``system_only``、``text_mismatch``、``unresolved``。
5. 同时可能属于"文本不一致"与"无法唯一确定"时，一律归入 ``unresolved``。
6. 只有存在**独立可靠身份依据**时才允许判 ``text_mismatch``。该依据规则待批准，
   由 :data:`IDENTITY_BASIS_DEFAULT_ENABLED` 控制，**默认关闭**；关闭时同位置
   文本不同一律降级为 ``unresolved``（见 ADR-013）。

本模块为纯函数：不读数据库、不写文件、不访问 Streamlit。
"""

from __future__ import annotations

import re
from collections import Counter

#: 独立身份依据规则（待批准）：默认关闭。关闭时同位置文本不同不得判 ``text_mismatch``。
IDENTITY_BASIS_DEFAULT_ENABLED = False

#: DOI 有效性下界：形如 ``10.xxxx/后缀``，且必须同时存在于两侧。
_VALID_DOI = re.compile(r"^10\.\d{4,9}/\S+$")

CATEGORY_DOCX_ONLY = "docx_only"
CATEGORY_SYSTEM_ONLY = "system_only"
CATEGORY_TEXT_MISMATCH = "text_mismatch"
CATEGORY_UNRESOLVED = "unresolved"

CATEGORY_LABELS: dict[str, str] = {
    CATEGORY_DOCX_ONLY: "DOCX 多出",
    CATEGORY_SYSTEM_ONLY: "系统多出",
    CATEGORY_TEXT_MISMATCH: "文本不一致",
    CATEGORY_UNRESOLVED: "无法唯一确定",
}

BASIS_LABELS: dict[str, str] = {
    "position_exact": "同位置且归一化文本完全相等",
    "unique_text": "剩余集合中两侧各出现恰好一次",
    "doi_identity": "两侧 DOI 有效且相同、均唯一，无相反证据",
    "identity_basis_disabled": "独立身份依据规则待批准且默认关闭，无法确认是否为同一文献",
    "no_independent_identity": "缺少可靠独立身份依据（如两侧有效且相同的 DOI）",
    "doi_ambiguous": "DOI 在至少一侧重复出现，无法唯一确定",
    "no_counterpart": "另一侧剩余集合中不存在该归一化文本",
    "duplicate_text": "同一归一化文本在本侧重复出现，无法确定唯一身份",
    "multiple_candidates": "同一归一化文本在另一侧出现多次，存在多候选",
    "ambiguous_position": "同位置文本不同且存在重复、多候选或相反证据",
}


def match_reference_lists(
    docx_entries: list[dict],
    system_entries: list[dict],
    *,
    identity_basis_enabled: bool | None = None,
) -> dict:
    """比对 DOCX 章节条目与系统有效参考文献列表。

    ``docx_entries``：``{position, number, raw_text, normalized, doi}``
    ``system_entries``：``{reference_id, seq_no, raw_text, normalized, doi}``

    ``identity_basis_enabled`` 为 ``None`` 时使用 :data:`IDENTITY_BASIS_DEFAULT_ENABLED`；
    显式传入 ``True`` 才启用 DOI 独立身份依据。两种路径都必须有测试。
    """

    identity_enabled = (
        IDENTITY_BASIS_DEFAULT_ENABLED
        if identity_basis_enabled is None
        else bool(identity_basis_enabled)
    )

    docx_count = len(docx_entries)
    system_count = len(system_entries)
    paired_docx: set[int] = set()
    paired_system: set[int] = set()

    # 第三步：按位置逐条精确比对；只有归一化全文相等才配对。
    for index in range(min(docx_count, system_count)):
        if docx_entries[index]["normalized"] == system_entries[index]["normalized"]:
            paired_docx.add(index)
            paired_system.add(index)

    # 第四步：剩余集合中两侧各出现恰好一次才配对。
    docx_left = [i for i in range(docx_count) if i not in paired_docx]
    system_left = [i for i in range(system_count) if i not in paired_system]
    docx_occurrences = _occurrences(docx_entries, docx_left)
    system_occurrences = _occurrences(system_entries, system_left)

    for text, docx_indices in docx_occurrences.items():
        system_indices = system_occurrences.get(text, [])
        if len(docx_indices) == 1 and len(system_indices) == 1:
            paired_docx.add(docx_indices[0])
            paired_system.add(system_indices[0])

    docx_left = [i for i in range(docx_count) if i not in paired_docx]
    system_left = [i for i in range(system_count) if i not in paired_system]

    differences: list[dict] = []

    # 第五步（A）：先处理同位置且仍未配对的记录。
    docx_left_set = set(docx_left)
    system_left_set = set(system_left)
    docx_occurrences = _occurrences(docx_entries, docx_left)
    system_occurrences = _occurrences(system_entries, system_left)
    docx_doi_counts = _doi_occurrences(docx_entries, docx_left)
    system_doi_counts = _doi_occurrences(system_entries, system_left)

    for index in sorted(docx_left_set & system_left_set):
        docx_entry = docx_entries[index]
        system_entry = system_entries[index]

        has_identity, basis = _independent_identity(
            identity_enabled=identity_enabled,
            docx_entry=docx_entry,
            system_entry=system_entry,
            docx_doi_counts=docx_doi_counts,
            system_doi_counts=system_doi_counts,
            docx_occurrences=docx_occurrences,
            system_occurrences=system_occurrences,
        )
        category = CATEGORY_TEXT_MISMATCH if has_identity else CATEGORY_UNRESOLVED

        differences.append(
            _difference(
                category=category,
                basis=basis,
                docx_entry=docx_entry,
                system_entry=system_entry,
            )
        )
        docx_left_set.discard(index)
        system_left_set.discard(index)

    # 第五步（B）：剩余项。重复/多候选归入无法唯一确定，其余按单侧多出。
    docx_occurrences = _occurrences(docx_entries, sorted(docx_left_set))
    system_occurrences = _occurrences(system_entries, sorted(system_left_set))

    for index in sorted(docx_left_set):
        entry = docx_entries[index]
        text = entry["normalized"]
        same_side = len(docx_occurrences.get(text, []))
        other_side = len(system_occurrences.get(text, []))
        if same_side > 1:
            category, basis = CATEGORY_UNRESOLVED, "duplicate_text"
        elif other_side > 1:
            category, basis = CATEGORY_UNRESOLVED, "multiple_candidates"
        elif other_side == 1:
            # 第四步已保证不会出现；保留为不可唯一确定，避免静默配对。
            category, basis = CATEGORY_UNRESOLVED, "ambiguous_position"
        else:
            category, basis = CATEGORY_DOCX_ONLY, "no_counterpart"
        differences.append(_difference(category=category, basis=basis, docx_entry=entry))

    for index in sorted(system_left_set):
        entry = system_entries[index]
        text = entry["normalized"]
        same_side = len(system_occurrences.get(text, []))
        other_side = len(docx_occurrences.get(text, []))
        if same_side > 1:
            category, basis = CATEGORY_UNRESOLVED, "duplicate_text"
        elif other_side > 1:
            category, basis = CATEGORY_UNRESOLVED, "multiple_candidates"
        elif other_side == 1:
            category, basis = CATEGORY_UNRESOLVED, "ambiguous_position"
        else:
            category, basis = CATEGORY_SYSTEM_ONLY, "no_counterpart"
        differences.append(_difference(category=category, basis=basis, system_entry=entry))

    categories = Counter(item["category"] for item in differences)
    category_counts = {
        CATEGORY_DOCX_ONLY: categories.get(CATEGORY_DOCX_ONLY, 0),
        CATEGORY_SYSTEM_ONLY: categories.get(CATEGORY_SYSTEM_ONLY, 0),
        CATEGORY_TEXT_MISMATCH: categories.get(CATEGORY_TEXT_MISMATCH, 0),
        CATEGORY_UNRESOLVED: categories.get(CATEGORY_UNRESOLVED, 0),
    }

    return {
        "docx_count": docx_count,
        "system_count": system_count,
        "matched_count": len(paired_docx),
        "differences": differences,
        "category_counts": category_counts,
        "all_matched": not differences,
        "has_unresolved": category_counts[CATEGORY_UNRESOLVED] > 0,
        "identity_basis_enabled": identity_enabled,
    }


def _independent_identity(
    *,
    identity_enabled: bool,
    docx_entry: dict,
    system_entry: dict,
    docx_doi_counts: dict[str, int],
    system_doi_counts: dict[str, int],
    docx_occurrences: dict[str, list[int]],
    system_occurrences: dict[str, list[int]],
) -> tuple[bool, str]:
    """判断同位置两条记录是否存在独立可靠身份依据；返回 ``(是否同一文献, 依据)``。

    规则（待批准，默认关闭）：DOI 在两侧**均有效且完全相同**，两侧各自只出现一次，
    且不存在相反文本证据。任一条件不满足都不得判为同一文献。
    """

    if not identity_enabled:
        return False, "identity_basis_disabled"

    docx_doi = (docx_entry.get("doi") or "").lower()
    system_doi = (system_entry.get("doi") or "").lower()
    if not (_VALID_DOI.match(docx_doi) and _VALID_DOI.match(system_doi)):
        return False, "no_independent_identity"
    if docx_doi != system_doi:
        return False, "no_independent_identity"
    if docx_doi_counts.get(docx_doi, 0) != 1 or system_doi_counts.get(docx_doi, 0) != 1:
        return False, "doi_ambiguous"

    cross_conflict = bool(
        system_occurrences.get(docx_entry["normalized"])
        or docx_occurrences.get(system_entry["normalized"])
    )
    if cross_conflict:
        return False, "ambiguous_position"
    return True, "doi_identity"


def _occurrences(entries: list[dict], indices: list[int]) -> dict[str, list[int]]:
    result: dict[str, list[int]] = {}
    for index in indices:
        text = entries[index]["normalized"]
        result.setdefault(text, []).append(index)
    return result


def _doi_occurrences(entries: list[dict], indices: list[int]) -> dict[str, int]:
    result: dict[str, int] = {}
    for index in indices:
        doi = (entries[index].get("doi") or "").lower()
        if _VALID_DOI.match(doi):
            result[doi] = result.get(doi, 0) + 1
    return result


def _difference(
    *,
    category: str,
    basis: str,
    docx_entry: dict | None = None,
    system_entry: dict | None = None,
) -> dict:
    return {
        "category": category,
        "category_label": CATEGORY_LABELS[category],
        "basis": basis,
        "basis_label": BASIS_LABELS.get(basis, basis),
        "docx_position": docx_entry.get("position") if docx_entry else None,
        "docx_number": docx_entry.get("number") if docx_entry else None,
        "docx_text": docx_entry.get("raw_text") if docx_entry else None,
        "system_seq_no": system_entry.get("seq_no") if system_entry else None,
        "system_reference_id": system_entry.get("reference_id") if system_entry else None,
        "system_text": system_entry.get("raw_text") if system_entry else None,
        "suggestion": _suggestion(category),
    }


def _suggestion(category: str) -> str:
    return {
        CATEGORY_DOCX_ONLY: "请核对 DOCX 中该条目是否应加入系统参考文献列表",
        CATEGORY_SYSTEM_ONLY: "请核对系统列表中的该条目是否仍存在于论文参考文献章节",
        CATEGORY_TEXT_MISMATCH: "两侧存在独立可靠身份依据但文本不同；请人工核对并修正其中一侧文本",
        CATEGORY_UNRESOLVED: "存在重复、多候选或身份依据不足，系统不做猜测；请人工确认对应关系与处理方式",
    }[category]
