"""投递批次领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class BatchService(BaseModuleService):
    MODULE = "batch"
    ENTITY = "投递批次"
    OPERATION_TERM = "确认批次"
    ACTION_HOLD = None
    LIST_FIELDS = ["批次编号", "来源端点", "目标队列", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["批次编号", "来源端点", "目标队列"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认批次": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
