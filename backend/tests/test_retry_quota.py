"""值班额度回执：R8 跨班次的限额、资格与迟到回执核对。"""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

# store 单例在首次导入时按 WORKBENCH_DB 建库，必须先于任何 app 导入指向临时目录。
_TMP = tempfile.mkdtemp(prefix="retry-quota-test-")
os.environ["WORKBENCH_DB"] = str(Path(_TMP) / "workbench.sqlite3")

from fastapi import HTTPException

from app.retry_quota import (
    ApplicationInput,
    ConfirmInput,
    LimitInput,
    PlanInput,
    RemindInput,
    SettleInput,
    board,
    confirm_retry,
    correct_limit,
    create_plan,
    issue_application,
    quota_receipt,
    remind,
    settle_application,
    submit_application,
)
from app.services import service_for
from app.store import store


def make_retry_entry(reference, limit):
    """在 retry 模块登记原计划，模拟值班人手上的重投计划。"""
    entry, missing = service_for("retry").create_entry({
        "原始编号": reference,
        "计划时刻": "2026-12-01 09:00",
        "尝试上限": str(limit),
    })
    assert not missing
    return entry


def retry_entry(reference):
    return next(
        row for row in store.rows("retry") if str(row.get("原始编号")) == reference
    )


class RetryQuotaTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(
            patch.dict(os.environ, {"RETRY_QUOTA_DB": str(Path(temp) / "quota.db")})
        )

    def test_r8_handover_narrative(self):
        make_retry_entry("R8", 3)
        create_plan(PlanInput(reference="R8", attempt_limit=3))

        # 上一班：一笔已执行、一笔执行中。
        first = submit_application("R8", ApplicationInput(node="node-01", shift="上一班"))
        self.assertEqual((first["申请号"], first["状态"], first["资格上限"]), (1, "待开工", 3))
        issue_application("R8", 1)
        done = settle_application("R8", 1, SettleInput(result="失败"))
        self.assertEqual((done["状态"], done["结果"]), ("已执行", "失败"))
        second = submit_application("R8", ApplicationInput(node="node-01", shift="上一班"))
        issue_application("R8", 2)
        live = board("R8")
        self.assertEqual((live["已执行"], live["执行中"], live["可用"]), (1, 1, 1))
        # 已尝试但结果未知的那笔能回查节点和计划。
        running = next(r for r in live["申请记录"] if r["申请号"] == 2)
        self.assertEqual((running["状态"], running["执行节点"]), ("执行中", "node-01"))
        self.assertEqual(live["原始编号"], "R8")

        # 上限还是 3 时，接班人提交第三次尝试的受理请求，尚未收到开工回应。
        third = submit_application("R8", ApplicationInput(node="node-02", shift="接班人"))
        self.assertEqual((third["申请号"], third["状态"]), (3, "待开工"))
        self.assertEqual(third["资格上限"], 3)
        self.assertIsNotNone(third["资格时点"])
        # 配额按原始编号记账：接班人的第一笔就用完了余量，换班不占新的一套。
        self.assertEqual(board("R8")["可用"], 0)

        # 投递提醒附上值班额度回执。
        reminder = remind("R8", RemindInput(position="值班台", deadline="2026-12-01 18:00"))
        receipt = reminder["receipt"]
        self.assertEqual(
            (receipt["已执行"], receipt["执行中"], receipt["待开工"], receipt["可用"]),
            (1, 1, 1, 0),
        )
        notice = reminder["notice"]
        self.assertEqual(notice["登记编号"], receipt["回执编号"])
        self.assertIn("值班额度回执", notice["附注"])
        fetched = quota_receipt("R8", receipt["回执编号"])
        self.assertEqual(fetched["当前上限"], 3)
        self.assertEqual(fetched["提醒编号"], notice["id"])

        # 接班人从提醒确认重投（第 3 个申请号），签发结果同步到原计划。
        confirmed = confirm_retry("R8", ConfirmInput(seq=3))
        self.assertEqual(confirmed["application"]["状态"], "执行中")
        self.assertTrue(confirmed["已同步原计划"])
        self.assertIn("申请号3", confirmed["message"])
        self.assertIn("当时上限3", confirmed["message"])
        plan_row = retry_entry("R8")
        self.assertIn("申请号3第3次尝试于", plan_row["附注"])
        self.assertTrue(plan_row["pending"])

        # 第三笔尚未返回时，限额更正为 2。
        corrected = correct_limit("R8", LimitInput(attempt_limit=2))
        self.assertEqual(corrected["当前上限"], 2)
        self.assertEqual(corrected["限额变更"][-1]["旧上限"], 3)
        self.assertEqual(retry_entry("R8")["尝试上限"], "2")

        # 上一班的旧回执迟到：第二笔结算为失败，而不是当作从未尝试。
        late = settle_application("R8", 2, SettleInput(result="失败"))
        self.assertEqual((late["状态"], late["结果"], late["执行节点"]), ("已执行", "失败", "node-01"))
        with self.assertRaises(HTTPException) as duplicate:
            settle_application("R8", 2, SettleInput(result="成功"))
        self.assertEqual(duplicate.exception.status_code, 409)

        # 重新查询原计划的申请记录：第三笔的资格时点与当时上限仍可核对。
        after = board("R8")
        self.assertEqual((after["已执行"], after["执行中"], after["可用"]), (2, 1, 0))
        record = next(r for r in after["申请记录"] if r["申请号"] == 3)
        self.assertEqual((record["状态"], record["资格上限"]), ("执行中", 3))
        self.assertIsNotNone(record["资格时点"])

        # 此后新请求不能按旧余量再领一次，也不能签发超出当时资格的尝试。
        fourth = submit_application("R8", ApplicationInput(node="node-02", shift="接班人"))
        self.assertEqual(fourth["状态"], "等待资格")
        self.assertIn("旧余量", fourth["等待原因"])
        with self.assertRaises(HTTPException) as overdraw:
            issue_application("R8", 4)
        self.assertEqual(overdraw.exception.status_code, 409)

    def test_waiting_explains_reason_and_plan_todo(self):
        make_retry_entry("R9", 1)
        create_plan(PlanInput(reference="R9", attempt_limit=1))
        submit_application("R9", ApplicationInput(node="node-01"))
        issue_application("R9", 1)

        # 没有可用次数时，申请只能等待；确认重投把等待原因同步到原计划待办。
        waiting = submit_application("R9", ApplicationInput(node="node-02"))
        self.assertEqual(waiting["状态"], "等待资格")
        self.assertIsNone(waiting["资格上限"])
        synced = confirm_retry("R9", ConfirmInput(seq=2))
        self.assertEqual(synced["application"]["状态"], "等待资格")
        self.assertIn("暂未签发", synced["message"])
        self.assertIn("当前限额1", retry_entry("R9")["附注"])

        # 等待中的申请不能被签发；限额放宽后新申请按新限额取得资格。
        with self.assertRaises(HTTPException):
            issue_application("R9", 2)
        correct_limit("R9", LimitInput(attempt_limit=2))
        third = submit_application("R9", ApplicationInput(node="node-02"))
        self.assertEqual((third["状态"], third["资格上限"]), ("待开工", 2))

    def test_plan_registration_and_lookup_guards(self):
        with self.assertRaises(HTTPException) as missing:
            board("R404")
        self.assertEqual(missing.exception.status_code, 404)
        with self.assertRaises(HTTPException):
            submit_application("R404", ApplicationInput(node="node-01"))
        with self.assertRaises(HTTPException):
            quota_receipt("R404", "QRC-00000000")

        created = create_plan(PlanInput(reference="R10", attempt_limit=2))
        self.assertEqual((created["当前上限"], created["可用"]), (2, 2))
        again = create_plan(PlanInput(reference="R10", attempt_limit=2))
        self.assertEqual(again["当前上限"], 2)
        with self.assertRaises(HTTPException) as conflict:
            create_plan(PlanInput(reference="R10", attempt_limit=5))
        self.assertEqual(conflict.exception.status_code, 409)

        # 未签发的申请没有执行中的尝试，回执对应不上。
        submit_application("R10", ApplicationInput(node="node-01"))
        with self.assertRaises(HTTPException) as early:
            settle_application("R10", 1, SettleInput(result="成功"))
        self.assertEqual(early.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
