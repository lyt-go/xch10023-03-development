"""隔离记录领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class QuarantineService(BaseModuleService):
    MODULE = "quarantine"
    ENTITY = "隔离记录"
    OPERATION_TERM = "转入隔离"
    ACTION_HOLD = None
    LIST_FIELDS = ["拒绝原因", "报文编号", "处置时限", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["拒绝原因", "报文编号", "处置时限"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"转入隔离": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
