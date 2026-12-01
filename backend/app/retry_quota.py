"""重投值班额度：按原始编号记账的尝试配额、值班额度回执与投递提醒联动。

每次尝试申请只在受理时按当时上限取得一次资格；值班更换不重置账本，
迟到的失败回执把执行中的申请结算为已执行，而不是当作从未尝试。
"""

from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services import service_for
from app.store import store

router = APIRouter(prefix="/api/retry-quota", tags=["值班额度"])

# 申请状态：等待资格 → 待开工 → 执行中 → 已执行
WAITING = "等待资格"      # 未从当前限额取得资格，记录等待原因
QUALIFIED = "待开工"      # 已受理并取得资格，尚未收到开工回应
RUNNING = "执行中"        # 已签发，结果尚未返回
SETTLED = "已执行"        # 回执已结算（成功或失败都算已尝试）


class PlanInput(BaseModel):
    reference: str = Field(min_length=1, max_length=100, pattern=r"\S")
    attempt_limit: int = Field(ge=0)


class LimitInput(BaseModel):
    attempt_limit: int = Field(ge=0)


class ApplicationInput(BaseModel):
    node: str = Field(min_length=1, max_length=100, pattern=r"\S")
    shift: str | None = Field(default=None, max_length=100)


class SettleInput(BaseModel):
    result: str = Field(pattern="^(成功|失败)$")


class ConfirmInput(BaseModel):
    seq: int = Field(ge=1)


class RemindInput(BaseModel):
    position: str = Field(min_length=1, max_length=100)
    deadline: str = Field(min_length=1, max_length=100)
    category: str = Field(default="重投待确认", min_length=1, max_length=100)
    owner: str | None = Field(default=None, max_length=100)


@contextmanager
def database():
    path = Path(os.environ.get("RETRY_QUOTA_DB", "runtime/retry_quota.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS plans (reference TEXT PRIMARY KEY, attempt_limit INTEGER NOT NULL, created_at REAL NOT NULL)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS limit_events (id INTEGER PRIMARY KEY AUTOINCREMENT, reference TEXT NOT NULL, old_limit INTEGER, new_limit INTEGER NOT NULL, at REAL NOT NULL)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS applications (id INTEGER PRIMARY KEY AUTOINCREMENT, reference TEXT NOT NULL, seq INTEGER NOT NULL, node TEXT NOT NULL, shift TEXT, state TEXT NOT NULL, result TEXT, qualified_limit INTEGER, qualified_at REAL, issued_at REAL, settled_at REAL, reason TEXT, UNIQUE(reference, seq))"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS quota_receipts (id TEXT PRIMARY KEY, reference TEXT NOT NULL, notice_id INTEGER, created_at REAL NOT NULL, payload TEXT NOT NULL)"
            )
            conn.execute("BEGIN IMMEDIATE")
            yield conn
    finally:
        conn.close()


def iso(moment):
    """把 epoch 秒格式化成可读的时点，空值保持空。"""
    if moment is None:
        return None
    return datetime.fromtimestamp(moment).isoformat(timespec="seconds")


def fetch_plan(conn, reference):
    row = conn.execute(
        "SELECT * FROM plans WHERE reference=?", (reference,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"重投计划 {reference} 未登记值班额度")
    return row


def fetch_application(conn, reference, seq):
    row = conn.execute(
        "SELECT * FROM applications WHERE reference=? AND seq=?", (reference, seq)
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"重投计划 {reference} 没有申请号 {seq}")
    return row


def applications_of(conn, reference):
    return conn.execute(
        "SELECT * FROM applications WHERE reference=? ORDER BY seq", (reference,)
    ).fetchall()


def public_application(row):
    """申请记录：已尝试的那笔始终能回查执行节点与所属计划。"""
    return {
        "申请号": row["seq"],
        "状态": row["state"],
        "结果": row["result"],
        "执行节点": row["node"],
        "班次": row["shift"],
        "资格上限": row["qualified_limit"],
        "资格时点": iso(row["qualified_at"]),
        "签发时点": iso(row["issued_at"]),
        "结算时点": iso(row["settled_at"]),
        "等待原因": row["reason"],
    }


def board_of(conn, plan):
    """值班额度回执看板：已执行、执行中、可用分开，并附限额变更轨迹。"""
    apps = applications_of(conn, plan["reference"])
    count = {state: 0 for state in (SETTLED, RUNNING, QUALIFIED, WAITING)}
    for app in apps:
        count[app["state"]] += 1
    occupied = count[SETTLED] + count[RUNNING] + count[QUALIFIED]
    events = conn.execute(
        "SELECT old_limit, new_limit, at FROM limit_events WHERE reference=? ORDER BY id",
        (plan["reference"],),
    ).fetchall()
    return {
        "原始编号": plan["reference"],
        "当前上限": plan["attempt_limit"],
        "已执行": count[SETTLED],
        "执行中": count[RUNNING],
        "待开工": count[QUALIFIED],
        "等待资格": count[WAITING],
        "可用": max(0, plan["attempt_limit"] - occupied),
        "申请记录": [public_application(app) for app in apps],
        "限额变更": [
            {"旧上限": e["old_limit"], "新上限": e["new_limit"], "时点": iso(e["at"])}
            for e in events
        ],
    }


def sync_plan(reference, *, limit=None, todo=None, pending=None):
    """把限额或待办说明同步回 retry 模块里的原计划记录。"""
    with store.edit("retry"):
        row = next(
            (r for r in store.rows("retry") if str(r.get("原始编号")) == reference),
            None,
        )
        if row is None:
            return False
        if limit is not None:
            row["尝试上限"] = str(limit)
        if todo is not None:
            row["附注"] = f"值班待办：{todo}"
        if pending is not None:
            row["pending"] = pending
        return True


def build_todo(application, board):
    """待办说明：讲清这次尝试取得资格的时点，或仍在等待的原因。"""
    seq = application["seq"]
    if application["state"] == RUNNING:
        return (
            f"申请号{seq}第{seq}次尝试于{iso(application['qualified_at'])}"
            f"按当时上限{application['qualified_limit']}取得资格，已从提醒确认重投并签发，"
            f"当前执行中；当前上限{board['当前上限']}，已执行{board['已执行']}、"
            f"执行中{board['执行中']}、可用{board['可用']}"
        )
    return f"申请号{seq}第{seq}次尝试暂未签发：{application['reason']}"


@router.post("/plans", status_code=201)
def create_plan(item: PlanInput):
    """登记重投计划的值班额度账本；重复登记同限额返回原看板。"""
    with database() as conn:
        conn.execute(
            "INSERT INTO plans(reference, attempt_limit, created_at) VALUES (?,?,?) ON CONFLICT(reference) DO NOTHING",
            (item.reference, item.attempt_limit, time.time()),
        )
        plan = fetch_plan(conn, item.reference)
        if plan["attempt_limit"] != item.attempt_limit:
            raise HTTPException(
                409,
                f"{item.reference} 已登记，当前上限为 {plan['attempt_limit']}，请用限额更正调整",
            )
        return board_of(conn, plan)


@router.get("/{reference}")
def board(reference: str):
    """值班额度回执：两班共用同一份账本，随时核对资格与余量。"""
    with database() as conn:
        return board_of(conn, fetch_plan(conn, reference))


@router.post("/{reference}/limit")
def correct_limit(reference: str, item: LimitInput):
    """限额更正：只影响此后的受理，已取得的资格按当时上限保留。"""
    with database() as conn:
        plan = fetch_plan(conn, reference)
        old = plan["attempt_limit"]
        if old != item.attempt_limit:
            conn.execute(
                "UPDATE plans SET attempt_limit=? WHERE reference=?",
                (item.attempt_limit, reference),
            )
            conn.execute(
                "INSERT INTO limit_events(reference, old_limit, new_limit, at) VALUES (?,?,?,?)",
                (reference, old, item.attempt_limit, time.time()),
            )
        result = board_of(conn, fetch_plan(conn, reference))
    sync_plan(reference, limit=item.attempt_limit)
    return result


@router.post("/{reference}/applications", status_code=201)
def submit_application(reference: str, item: ApplicationInput):
    """受理尝试申请：按受理时的当前上限决定是否取得资格。"""
    with database() as conn:
        plan = fetch_plan(conn, reference)
        board = board_of(conn, plan)
        seq = max((a["申请号"] for a in board["申请记录"]), default=0) + 1
        now = time.time()
        if board["可用"] > 0:
            state, qualified_limit, qualified_at, reason = (
                QUALIFIED, plan["attempt_limit"], now, None,
            )
        else:
            state, qualified_limit, qualified_at = WAITING, None, None
            reason = (
                f"当前限额{plan['attempt_limit']}，已执行{board['已执行']}、"
                f"执行中{board['执行中']}、待开工{board['待开工']}，无可用次数；"
                f"不得按此前限额的旧余量重复领取"
            )
        conn.execute(
            "INSERT INTO applications(reference, seq, node, shift, state, qualified_limit, qualified_at, reason) VALUES (?,?,?,?,?,?,?,?)",
            (reference, seq, item.node, item.shift, state, qualified_limit, qualified_at, reason),
        )
        return public_application(fetch_application(conn, reference, seq))


@router.post("/{reference}/applications/{seq}/issue")
def issue_application(reference: str, seq: int):
    """开工回应：只签发已取得当时资格的申请，超出当时资格的一律拒绝。"""
    with database() as conn:
        fetch_plan(conn, reference)
        row = fetch_application(conn, reference, seq)
        if row["state"] == WAITING:
            raise HTTPException(409, f"申请号{seq}未取得当时资格，不能签发：{row['reason']}")
        if row["state"] != QUALIFIED:
            raise HTTPException(409, f"申请号{seq}已{row['state']}，不能重复签发")
        conn.execute(
            "UPDATE applications SET state=?, issued_at=? WHERE id=?",
            (RUNNING, time.time(), row["id"]),
        )
        return public_application(fetch_application(conn, reference, seq))


@router.post("/{reference}/applications/{seq}/settle")
def settle_application(reference: str, seq: int, item: SettleInput):
    """回执结算：迟到的回执把执行中的申请记为已执行，每笔只结算一次。"""
    with database() as conn:
        fetch_plan(conn, reference)
        row = fetch_application(conn, reference, seq)
        if row["state"] == SETTLED:
            raise HTTPException(409, f"申请号{seq}已按当时适用的结算记为已执行，不能重复结算")
        if row["state"] != RUNNING:
            raise HTTPException(409, f"申请号{seq}尚未签发，回执对应不上执行中的尝试")
        conn.execute(
            "UPDATE applications SET state=?, result=?, settled_at=? WHERE id=?",
            (SETTLED, item.result, time.time(), row["id"]),
        )
        return public_application(fetch_application(conn, reference, seq))


@router.post("/{reference}/confirm")
def confirm_retry(reference: str, item: ConfirmInput):
    """接班人从提醒确认重投：有资格则签发，无资格保持等待，结果同步原计划。"""
    with database() as conn:
        plan = fetch_plan(conn, reference)
        row = fetch_application(conn, reference, item.seq)
        if row["state"] == QUALIFIED:
            conn.execute(
                "UPDATE applications SET state=?, issued_at=? WHERE id=?",
                (RUNNING, time.time(), row["id"]),
            )
        elif row["state"] != WAITING:
            raise HTTPException(409, f"申请号{item.seq}已{row['state']}，不能重复确认重投")
        row = fetch_application(conn, reference, item.seq)
        board = board_of(conn, plan)
        todo = build_todo(row, board)
    synced = sync_plan(reference, todo=todo, pending=True)
    return {
        "ok": True,
        "message": todo,
        "application": public_application(row),
        "board": board,
        "已同步原计划": synced,
    }


@router.post("/{reference}/remind", status_code=201)
def remind(reference: str, item: RemindInput):
    """生成投递提醒，并把当下的值班额度回执作为附件一起登记。"""
    with database() as conn:
        plan = fetch_plan(conn, reference)
        receipt_id = "QRC-" + uuid4().hex[:8].upper()
        payload = {
            "回执编号": receipt_id,
            "生成时刻": iso(time.time()),
            **board_of(conn, plan),
        }
        conn.execute(
            "INSERT INTO quota_receipts(id, reference, created_at, payload) VALUES (?,?,?,?)",
            (receipt_id, reference, time.time(), json.dumps(payload, ensure_ascii=False)),
        )
    notice = service_for("notice")
    summary = (
        f"值班额度回执{receipt_id}（原始编号{reference}）：当前上限{payload['当前上限']}，"
        f"已执行{payload['已执行']}、执行中{payload['执行中']}、"
        f"待开工{payload['待开工']}、可用{payload['可用']}"
    )
    entry, missing = notice.create_entry({
        "异常类别": item.category,
        "接收岗位": item.position,
        "提醒时限": item.deadline,
        "登记编号": receipt_id,
        "负责人": item.owner,
        "附注": summary,
    })
    if missing:
        raise HTTPException(422, detail={"missing": missing})
    with database() as conn:
        conn.execute(
            "UPDATE quota_receipts SET notice_id=? WHERE id=?",
            (entry["id"], receipt_id),
        )
    return {"notice": entry, "receipt": {**payload, "提醒编号": entry["id"]}}


@router.get("/{reference}/receipts/{receipt_id}")
def quota_receipt(reference: str, receipt_id: str):
    """按回执编号取回某次提醒附上的值班额度回执，供两班核对。"""
    with database() as conn:
        row = conn.execute(
            "SELECT notice_id, payload FROM quota_receipts WHERE id=? AND reference=?",
            (receipt_id, reference),
        ).fetchone()
        if row is None:
            raise HTTPException(404, f"值班额度回执 {receipt_id} 不存在")
        return {**json.loads(row["payload"]), "提醒编号": row["notice_id"]}
