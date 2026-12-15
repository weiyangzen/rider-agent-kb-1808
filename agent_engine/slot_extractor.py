"""Colloquial Chinese 7-slot extractor and age/logic validator for Rider Recruitment (#1808)."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

REQUIRED_SLOTS: list[tuple[str, str]] = [
    ("name", "称呼"),
    ("birth_ym", "出生年月"),
    ("area_text", "意向区域"),
    ("job_type", "岗位意向"),
    ("has_ebike", "自有电动车"),
    ("start_text", "最快到岗时间"),
    ("experience_text", "配送经验"),
]

_SURNAME_RE = re.compile(
    r"(?:我叫|俺叫|叫我|我姓|鄙姓|称呼[是为：:\s]*|本人[叫姓]?)"
    r"([\u4e00-\u9fa5]{1,3}(?:师傅|先生|女士|同学|哥|姐)?)"
)
_FULL_YM_RE = re.compile(r"(19\d{2}|20[0-2]\d)\s*(?:年|[-/.])\s*(1[0-2]|0?[1-9])\s*(?:月)?")
_SHORT_YM_RE = re.compile(r"(?<!\d)(\d{2})\s*年\s*(1[0-2]|0?[1-9])\s*月")
_AREA_RE = re.compile(
    r"(?:意向区域[是为：:\s]*|想在|住在|住|在|去|跑)"
    r"([\u4e00-\u9fa5A-Za-z0-9]{2,18}(?:区|街道|镇|附近|一带|片区|张江|漕河泾|莘庄|滨江|徐汇|浦东|闵行|朝阳|海淀|南山|福田))"
)
_AREA_FALLBACK_RE = re.compile(
    r"((?:浦东|徐汇|闵行|静安|杨浦|宝山|松江|嘉定|滨江|西湖|余杭|朝阳|海淀|南山|福田)[\u4e00-\u9fa5]{0,10}(?:街道|区|镇|附近)?)"
)
_START_RE = re.compile(
    r"(马上|立刻|随时|明天|后天|下周[一二三四五六日天]?|本月底|下个月|本周内|\d+\s*天[内后]|立即可到岗|随叫随到)"
)


def parse_birth_ym(text: str) -> str | None:
    m = _FULL_YM_RE.search(text)
    if m:
        yr, mo = int(m.group(1)), int(m.group(2))
        if 1950 <= yr <= 2025:
            return f"{yr:04d}-{mo:02d}"
    ms = _SHORT_YM_RE.search(text)
    if ms:
        two = int(ms.group(1))
        mo = int(ms.group(2))
        yr = (1900 + two) if two >= 50 else (2000 + two)
        return f"{yr:04d}-{mo:02d}"
    return None


def compute_age_years(birth_ym: str, *, ref_date: date | None = None) -> int:
    today = ref_date or date(2026, 12, 15)
    parts = birth_ym.split("-")
    yr, mo = int(parts[0]), int(parts[1])
    age = today.year - yr - (1 if today.month < mo else 0)
    return age


def extract_slots(text: str, *, current_missing_slot: str | None = None) -> dict[str, Any]:
    """Deterministically extract colloquial Chinese recruitment fields from candidate message."""
    out: dict[str, Any] = {}
    cleaned = (text or "").strip()
    if not cleaned:
        return out

    # 1. Name / Salutation
    m_name = _SURNAME_RE.search(cleaned)
    if m_name:
        cand_name = m_name.group(1).strip()
        if len(cand_name) >= 1 and cand_name not in ("全职", "兼职", "骑手", "外卖"):
            out["name"] = cand_name
    elif current_missing_slot == "name" and re.fullmatch(r"[\u4e00-\u9fa5]{1,4}(?:师傅|先生|女士|哥|姐)?", cleaned):
        out["name"] = cleaned

    # 2. Birth year-month
    ym = parse_birth_ym(cleaned)
    if ym:
        out["birth_ym"] = ym

    # 3. Area (street / district level)
    m_area = _AREA_RE.search(cleaned)
    if m_area:
        out["area_text"] = m_area.group(1).strip()
    else:
        m_fb = _AREA_FALLBACK_RE.search(cleaned)
        if m_fb:
            out["area_text"] = m_fb.group(1).strip()
        elif (
            current_missing_slot == "area_text"
            and len(cleaned) <= 24
            and any(k in cleaned for k in ("区", "街", "镇", "路", "附近", "片区", "小区", "广场"))
        ):
            out["area_text"] = cleaned

    # 4. Job type
    if any(k in cleaned for k in ("全职", "专送", "长期干", "全天跑")):
        out["job_type"] = "fulltime"
    elif any(k in cleaned for k in ("兼职", "众包", "周末跑", "下班跑", "抽空跑")):
        out["job_type"] = "parttime"
    elif any(k in cleaned for k in ("待定", "都行", "看情况", "还没想好", "先了解")):
        out["job_type"] = "undecided"

    # 5. E-bike ownership
    if any(
        k in cleaned for k in ("没有车", "没车", "无车", "没电瓶车", "没电动车", "需要租车", "没有电动车", "暂无车")
    ):
        out["has_ebike"] = False
    elif any(
        k in cleaned
        for k in (
            "有车",
            "自有车",
            "有电动车",
            "有电瓶车",
            "自带车",
            "自带电动车",
            "有自己的电动车",
            "自己有电驴",
            "自己有车",
        )
    ):
        out["has_ebike"] = True

    # 6. Start time
    m_start = _START_RE.search(cleaned)
    if m_start:
        out["start_text"] = m_start.group(1)
    elif current_missing_slot == "start_text" and len(cleaned) <= 20:
        out["start_text"] = cleaned

    # 7. Delivery experience
    if any(k in cleaned for k in ("没跑过", "新手", "无经验", "没经验", "零经验", "第一次", "小白")):
        out["experience_text"] = "无配送经验（新手）"
    else:
        m_exp = re.search(
            r"(跑过[^\s，,。；;]{1,14}|干过[^\s，,。；;]{0,12}(?:外卖|配送|快递)|\d+\s*(?:年|个月)[^\s，,。；;]{0,8}经验|干过外卖|送过快递|老骑手|有经验)",
            cleaned,
        )
        if m_exp:
            out["experience_text"] = m_exp.group(1)
        elif current_missing_slot == "experience_text" and len(cleaned) <= 30:
            out["experience_text"] = cleaned

    # Optional bonus slot: health cert
    if any(k in cleaned for k in ("有健康证", "已办健康证", "持有健康证")):
        out["health_cert"] = "holding"
    elif any(k in cleaned for k in ("正在办健康证", "办理中")):
        out["health_cert"] = "processing"
    elif any(k in cleaned for k in ("没健康证", "无健康证")):
        out["health_cert"] = "none"

    return out
