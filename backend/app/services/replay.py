"""重放申请领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class ReplayService(BaseModuleService):
    MODULE = "replay"
    ENTITY = "重放申请"
    OPERATION_TERM = "核准重放"
    ACTION_HOLD = None
    LIST_FIELDS = ["起始序号", "截止序号", "重放原因", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["起始序号", "截止序号", "重放原因"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"核准重放": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
