"""消费者领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class ConsumerService(BaseModuleService):
    MODULE = "consumer"
    ENTITY = "消费者"
    OPERATION_TERM = "确认消费组"
    ACTION_HOLD = None
    LIST_FIELDS = ["消费组", "执行节点", "在线时限", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["消费组", "执行节点", "在线时限"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认消费组": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
