"""重投计划领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class RetryService(BaseModuleService):
    MODULE = "retry"
    ENTITY = "重投计划"
    OPERATION_TERM = "确认重投"
    ACTION_HOLD = None
    LIST_FIELDS = ["原始编号", "计划时刻", "尝试上限", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["原始编号", "计划时刻", "尝试上限"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认重投": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
