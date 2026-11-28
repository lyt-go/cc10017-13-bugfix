"""报告归属与归档核对单归属的共享判定逻辑。

规则：
- 勘察报告的归属以登记表「所属项目」为准，且该项目必须在项目登记中存在，
  否则视为缺少可确认的所属项目（旧报告只剩编号时属于这种情况）。
- 归档记录引用了可确认归属的报告时，归档核对单沿用报告归属；
  未引用报告时，按归档对象文本中的项目编号推断（相近编号按最长优先匹配，
  避免 PROJ-0001 误命中 PROJ-00010 之类的编号）。
"""
from __future__ import annotations

from typing import Any

from app.store import store


def registered_project_ids() -> set[str]:
    """项目登记中全部已登记的项目编号。"""
    return {
        str(p.get("项目编号", "") or "").strip()
        for p in store.rows("project_register")
        if str(p.get("项目编号", "") or "").strip()
    }


def report_owner_project(
    report: dict[str, Any], project_ids: set[str] | None = None
) -> str | None:
    """报告可确认的所属项目；编号再相近也不作为归属依据。"""
    owner = str(report.get("所属项目", "") or "").strip()
    if not owner:
        return None
    ids = project_ids if project_ids is not None else registered_project_ids()
    return owner if owner in ids else None


def find_reports_by_number(text: str) -> list[dict[str, Any]]:
    """在文本中定位引用的勘察报告（按报告编号精确包含匹配）。"""
    haystack = str(text or "")
    hits: list[dict[str, Any]] = []
    for report in store.rows("survey_report"):
        number = str(report.get("报告编号", "") or "").strip()
        if number and number in haystack:
            hits.append(report)
    return hits


def archive_target_project(
    archive_object_text: str, project_ids: set[str] | None = None
) -> str | None:
    """从归档对象文本推断本次归档登记所针对的项目。

    先剔除引用的报告编号（旧报告编号里可能含有别的项目号），
    再在剩余文本中按最长优先匹配已登记的项目编号。
    """
    text = str(archive_object_text or "")
    for report in find_reports_by_number(text):
        number = str(report.get("报告编号", "") or "").strip()
        text = text.replace(number, " ")
    ids = project_ids if project_ids is not None else registered_project_ids()
    for pid in sorted(ids, key=len, reverse=True):
        if pid and pid in text:
            return pid
    return None


def archive_owner_project(
    archive: dict[str, Any], project_ids: set[str] | None = None
) -> str | None:
    """归档核对单中该记录的归属项目：引用报告时沿用报告归属。"""
    text = str(archive.get("归档对象", "") or "")
    for report in find_reports_by_number(text):
        owner = report_owner_project(report, project_ids)
        if owner:
            return owner
    return archive_target_project(text, project_ids)
