"""勘察报告归属与归档核对单验收测试。

场景：登记编号为 PROJ-0001-R09、所属项目为 PROJ-0002 的报告，
分别从两个项目发起归档引用，再更正冲突后重新发起，
核对可收件归属及退回说明。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.store import store

client = TestClient(app)

CONFLICT_REPORT_NO = "PROJ-0001-R09"
OWNER_PROJECT = "PROJ-0002"
OTHER_PROJECT = "PROJ-0001"
OLD_REPORT_NO = "BG-1998-017"


@pytest.fixture(autouse=True)
def fresh_store():
    """每个用例前后重建内存仓库，避免登记记录在用例间串扰。"""
    store.__init__()
    yield
    store.__init__()


def _chain(project_id: str) -> dict:
    response = client.get(f"/api/cross-module/chain?project_id={project_id}")
    assert response.status_code == 200
    chains = response.json()["chains"]
    assert len(chains) == 1
    return chains[0]


def _register_archive(obj: str) -> dict:
    response = client.post("/api/data_archive", json={
        "values": {
            "归档对象": obj,
            "归档类型": "勘察报告档案",
            "数据量(MB)": "12",
            "归档日期": "2026-11-28",
            "保管期限(年)": "30",
            "归档人": "档案管理员",
            "归档状态": "",
            "备注说明": "",
        }
    })
    assert response.status_code == 200
    return response.json()


def _seed_mixed_in_archive(entry_id: int = 900) -> None:
    """模拟先前按旧编号串入另一项目的有效归档记录。"""
    store.rows("data_archive").append({
        "id": entry_id, "status": "待归档", "pending": True, "abnormal": False,
        "归档对象": f"{OTHER_PROJECT}卷宗{CONFLICT_REPORT_NO}勘察报告",
        "归档类型": "勘察报告档案", "数据量(MB)": "10",
        "归档日期": "", "保管期限(年)": "30", "归档人": "",
        "归档状态": "", "备注说明": "",
    })


class TestReportAttribution:
    """修复报告归属：旧编号含其他项目号时不再双项目收录"""

    def test_report_only_in_owner_chain(self):
        """报告只收录进实际所属项目的勘察链"""
        owner_chain = _chain(OWNER_PROJECT)
        other_chain = _chain(OTHER_PROJECT)
        owner_report_nos = [r["报告编号"] for r in owner_chain["reports"]]
        other_report_nos = [r["报告编号"] for r in other_chain["reports"]]
        assert CONFLICT_REPORT_NO in owner_report_nos
        assert CONFLICT_REPORT_NO not in other_report_nos

    def test_report_detail_shows_actual_project(self):
        """报告详情只列出实际所属项目"""
        reports = [r for r in store.rows("survey_report")
                   if r["报告编号"] == CONFLICT_REPORT_NO]
        assert len(reports) == 1
        response = client.get(f"/api/survey_report/{reports[0]['id']}")
        assert response.status_code == 200
        assert response.json()["所属项目"] == OWNER_PROJECT

    def test_archive_checklist_follows_report_owner(self):
        """归档核对单沿用报告归属：串入记录归到报告实际所属项目"""
        _seed_mixed_in_archive()
        owner_chain = _chain(OWNER_PROJECT)
        other_chain = _chain(OTHER_PROJECT)
        owner_archive_ids = [a["id"] for a in owner_chain["archives"]]
        other_archive_ids = [a["id"] for a in other_chain["archives"]]
        assert 900 in owner_archive_ids
        assert 900 not in other_archive_ids


class TestUnattributedOldReport:
    """旧报告只有编号、缺少可确认所属项目时的可查性"""

    def test_old_report_findable_by_number(self):
        """仍能按原编号查到旧报告"""
        response = client.get(f"/api/survey_report?keyword={OLD_REPORT_NO}")
        assert response.status_code == 200
        items = response.json()["items"]
        assert any(r["报告编号"] == OLD_REPORT_NO for r in items)

    def test_old_report_and_history_in_unattributed_lists(self):
        """旧报告及其历史归档记录出现在未确认归属清单中"""
        response = client.get("/api/cross-module/chain")
        data = response.json()
        unattributed_report_nos = [r["报告编号"] for r in data["unattributed_reports"]]
        assert OLD_REPORT_NO in unattributed_report_nos
        unattributed_archive_objs = [a["归档对象"] for a in data["unattributed_archives"]]
        assert any(OLD_REPORT_NO in obj for obj in unattributed_archive_objs)

    def test_old_report_not_in_any_project_chain(self):
        """归属未确认的旧报告不进入任何项目的勘察链"""
        for pid in (OWNER_PROJECT, OTHER_PROJECT, "PROJ-0003"):
            chain = _chain(pid)
            report_nos = [r["报告编号"] for r in chain["reports"]]
            assert OLD_REPORT_NO not in report_nos


class TestArchiveRegistration:
    """归档登记入口：冲突退回、收件回执与唯一归属"""

    def test_wrong_project_registration_returned(self):
        """按编号里的相近项目号发起归档：退回核对并说明实际归属"""
        result = _register_archive(f"{OTHER_PROJECT}卷宗{CONFLICT_REPORT_NO}勘察报告")
        assert result["ok"] is False
        assert result["entry"] is None
        assert "退回核对" in result["message"]
        assert OWNER_PROJECT in result["message"]
        assert CONFLICT_REPORT_NO in result["message"]
        # 原报告链接仍可供核对
        assert "/api/survey_report/" in result["message"]

    def test_owner_project_registration_accepted(self):
        """所属项目发起归档：收件回执说明受理范围并关联归档核对单"""
        result = _register_archive(f"{OWNER_PROJECT}卷宗{CONFLICT_REPORT_NO}勘察报告")
        assert result["ok"] is True
        assert "已收件" in result["message"]
        assert f"受理范围：项目{OWNER_PROJECT}" in result["message"]
        entry = result["entry"]
        assert entry["归属项目"] == OWNER_PROJECT
        assert CONFLICT_REPORT_NO in entry["关联报告编号"]
        # 归档核对单（勘察链归档列表）收录该记录
        chain = _chain(OWNER_PROJECT)
        assert entry["id"] in [a["id"] for a in chain["archives"]]

    def test_report_serves_only_one_project_at_a_time(self):
        """每份报告同一时点最多为一个项目的归档登记提供有效依据"""
        first = _register_archive(f"{OWNER_PROJECT}卷宗{CONFLICT_REPORT_NO}勘察报告")
        assert first["ok"] is True
        again = _register_archive(f"{OTHER_PROJECT}卷宗{CONFLICT_REPORT_NO}勘察报告")
        assert again["ok"] is False
        assert "退回核对" in again["message"]
        assert f"归档记录#{first['entry']['id']}" in again["message"]

    def test_resubmission_intercepts_mixed_in_project(self):
        """归属核对退回后重新提交：拦截先前串入的另一项目"""
        _seed_mixed_in_archive(entry_id=901)
        result = _register_archive(f"{OWNER_PROJECT}卷宗{CONFLICT_REPORT_NO}勘察报告")
        assert result["ok"] is True
        assert "已拦截" in result["message"]
        assert "归档记录#901" in result["message"]
        stale = store.find("data_archive", 901)
        assert stale["status"] == "已退回"
        assert stale["abnormal"] is True
        # 被退回的记录不再阻挡所属项目再次登记
        second = _register_archive(f"{OWNER_PROJECT}卷宗{CONFLICT_REPORT_NO}勘察报告（补充）")
        assert second["ok"] is True

    def test_unconfirmable_report_accepted_with_notice(self):
        """旧报告缺少可确认归属：仍可按原编号收件，回执提示补核"""
        result = _register_archive(f"历史卷宗{OLD_REPORT_NO}勘察报告")
        assert result["ok"] is True
        assert "缺少可确认的所属项目" in result["message"]
        assert OLD_REPORT_NO in result["message"]

    def test_missing_required_fields(self):
        """必填字段缺失时仍按原约定返回"""
        response = client.post("/api/data_archive", json={
            "values": {"归档类型": "勘察报告档案"}
        })
        assert response.status_code == 200
        data = response.json()
        assert data["ok"] is False
        assert "缺少必填字段" in data["message"]
