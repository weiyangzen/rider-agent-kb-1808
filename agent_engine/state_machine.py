"""Formal Agent Dialog StateMachineSpec and slot-prompt orchestrator (#1808)."""

from __future__ import annotations

from typing import Any

from .slot_extractor import REQUIRED_SLOTS

AGENT_DIALOG_STATE_MACHINE: dict[str, Any] = {
    "name": "rider_agent_dialog_flow",
    "states": ["greeting", "collecting", "complete", "booked", "handoff", "end_minor"],
    "initial": "greeting",
    "terminals": ["booked", "end_minor"],
    "valid_transitions": [
        ["greeting", "collecting"],
        ["greeting", "handoff"],
        ["greeting", "end_minor"],
        ["collecting", "collecting"],
        ["collecting", "complete"],
        ["collecting", "handoff"],
        ["collecting", "end_minor"],
        ["complete", "booked"],
        ["complete", "handoff"],
        ["complete", "collecting"],
        ["handoff", "collecting"],
        ["handoff", "booked"],
        ["handoff", "end_minor"],
    ],
    "forbidden_transitions": [
        ["end_minor", "collecting"],
        ["end_minor", "complete"],
        ["end_minor", "booked"],
        ["booked", "collecting"],
        ["booked", "end_minor"],
        ["greeting", "booked"],
    ],
}

SLOT_PROMPTS: dict[str, tuple[str, list[str]]] = {
    "name": ("请问怎么称呼您？（例如：王师傅、陈先生）", ["我叫王师傅", "我叫李明", "转人工"]),
    "birth_ym": (
        "请问您的出生年月是？（仅用于核验年满 18 周岁，例如：1995年6月）",
        ["1995年6月", "1998年3月", "转人工"],
    ),
    "area_text": ("请问您意向配送哪个片区或街道？（例如：浦东张江附近）", ["浦东张江附近", "徐汇漕河泾", "闵行莘庄"]),
    "job_type": ("请问您倾向全职专送还是兼职众包？", ["全职", "兼职", "待定"]),
    "has_ebike": ("请问您目前是否自有合规电动车？", ["自有电动车", "暂时没有车，需了解租车"]),
    "start_text": ("请问您最快什么时候可以到岗？", ["随时", "明天", "下周一"]),
    "experience_text": ("请问您之前有外卖或同城配送经验吗？", ["有1年配送经验", "新手无经验"]),
}


def next_missing_slot(slots: dict[str, Any]) -> str | None:
    for key, _ in REQUIRED_SLOTS:
        val = slots.get(key)
        if val is None or val == "":
            return key
    return None
