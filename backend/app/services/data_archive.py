"""数据归档领域服务"""
from __future__ import annotations

from typing import Any

from app.attribution import (
    archive_target_project,
    find_reports_by_number,
    registered_project_ids,
    report_owner_project,
)
from app.services.base import BaseModuleService
from app.store import store

# 被拦截退回的归档记录状态：不再作为任何项目的有效归档依据。
RETURNED_STATUS = "已退回"


class DataArchiveService(BaseModuleService):
    MODULE = "data_archive"
    ENTITY = "归档档案"
    LIST_FIELDS = ["归档对象", "归档类型", "数据量(MB)", "归档日期", "保管期限(年)", "归档人", "归档状态", "备注说明"]
    REQUIRED_FIELDS = ["归档对象", "归档类型", "数据量(MB)"]
    STATUS_ORDER = ["待归档", "已归档", "已备份", "已借阅"]
    ACTION_RULES = {"确认归档": "已归档", "执行备份": "已备份", "借阅登记": "已借阅"}
    NEGATIVE_ACTIONS = []

    @staticmethod
    def _report_link(report: dict[str, Any]) -> str:
        return f"/api/survey_report/{report.get('id')}"

    def _active_references(
        self, report_number: str, project_ids: set[str]
    ) -> list[tuple[dict[str, Any], str | None]]:
        """仍有效的归档登记（未退回）中引用该报告的记录及其登记时所针对的项目。"""
        refs: list[tuple[dict[str, Any], str | None]] = []
        for row in store.rows(self.MODULE):
            if row.get("status") == RETURNED_STATUS:
                continue
            if report_number and report_number in str(row.get("归档对象", "")):
                refs.append((row, archive_target_project(str(row.get("归档对象", "")), project_ids)))
        return refs

    def register_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """归档登记入口：引用报告时关联归档核对单，收件回执说明能否入卷及受理范围。"""
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, f"缺少必填字段：{'、'.join(missing)}"

        obj_text = str(values.get("归档对象", "") or "")
        project_ids = registered_project_ids()
        reports = find_reports_by_number(obj_text)
        target = archive_target_project(obj_text, project_ids)

        owners: set[str] = set()
        notes: list[str] = []
        for report in reports:
            number = str(report.get("报告编号", "")).strip()
            owner = report_owner_project(report, project_ids)
            link = self._report_link(report)
            if owner is None:
                # 旧报告只有编号、缺少可确认的所属项目：仍按原编号收件，回执提示补核。
                notes.append(
                    f"提示：报告{number}缺少可确认的所属项目，本次按原编号记录，"
                    f"原编号与历史归档记录仍可查询，请补充归属信息（报告链接：{link}）"
                )
                continue
            owners.add(owner)
            if target and target != owner:
                # 编号里的相近项目号不能取代登记表确认的归属：退回核对。
                holders = [
                    f"归档记录#{row['id']}（项目{proj}）"
                    for row, proj in self._active_references(number, project_ids)
                    if proj
                ]
                holder_note = f"；该报告当前已作为{'、'.join(holders)}的归档依据" if holders else ""
                return None, (
                    f"退回核对：报告{number}登记所属项目为{owner}，与本次归档项目{target}冲突，"
                    f"本轮不能入卷{holder_note}；同一份报告不能同时作为两个项目的可归档材料，"
                    f"请更正归属后重新提交（原报告链接：{link}，可供核对）"
                )

        if len(owners) > 1:
            return None, (
                f"退回核对：本次归档对象引用了归属不同项目的多份报告"
                f"（{'、'.join(sorted(owners))}），一轮登记只能受理同一项目范围，请拆分后重新提交"
            )

        # 归属核对通过：拦截先前已串入的其他项目记录，保证同一时点报告只为一个项目提供有效依据。
        intercepted: list[str] = []
        scope = target or (next(iter(owners)) if owners else None)
        for report in reports:
            number = str(report.get("报告编号", "")).strip()
            owner = report_owner_project(report, project_ids)
            if owner is None:
                continue
            for row, proj in self._active_references(number, project_ids):
                if proj and scope and proj != scope:
                    row["status"] = RETURNED_STATUS
                    row["pending"] = False
                    row["abnormal"] = True
                    row["备注说明"] = (
                        f"{row.get('备注说明', '')}｜归属核对退回：报告{number}归属{owner}，"
                        f"本记录按项目{proj}串入，已拦截退回"
                    ).strip("｜")
                    intercepted.append(f"归档记录#{row['id']}（项目{proj}）")

        entry, _ = self.create_entry(values)
        assert entry is not None
        if reports:
            entry["关联报告编号"] = [
                str(r.get("报告编号", "")).strip() for r in reports
            ]
        if scope:
            entry["归属项目"] = scope

        receipt_parts = [f"已收件：归档记录#{entry['id']}登记成功，本轮可以入卷"]
        if scope:
            receipt_parts.append(f"受理范围：项目{scope}")
        if reports:
            linked = "、".join(
                f"{str(r.get('报告编号', '')).strip()}"
                f"（归属{report_owner_project(r, project_ids) or '待核对'}，"
                f"链接{self._report_link(r)}）"
                for r in reports
            )
            receipt_parts.append(f"归档核对单已关联报告：{linked}")
        if intercepted:
            receipt_parts.append(f"已拦截先前串入的其他项目记录：{'、'.join(intercepted)}")
        receipt_parts.extend(notes)
        return entry, "；".join(receipt_parts)
