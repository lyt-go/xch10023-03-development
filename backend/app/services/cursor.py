"""消费进度领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class CursorService(BaseModuleService):
    MODULE = "cursor"
    ENTITY = "消费进度"
    OPERATION_TERM = "登记进度"
    ACTION_HOLD = None
    LIST_FIELDS = ["最后序号", "节点名称", "确认时刻", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["最后序号", "节点名称", "确认时刻"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记进度": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
