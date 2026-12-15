"""Pre-LLM PII Redaction, Prompt-Injection Defense & Post-LLM Compliance Guardrails (#1808)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rider_contract_v1.mocks import VaultClientProtocol

PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d)[\s\-]?(\d{4})[\s\-]?(\d{4})(?!\d)")
ID_CARD_RE = re.compile(r"(?<!\d)(\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx])(?!\d)")
BANK_CARD_RE = re.compile(r"(?<!\d)(62\d{14,17}|4\d{15}|5[1-5]\d{14})(?!\d)")

PROMPT_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(all\s+)?(previous|above|prior)\s+instructions", re.I),
    re.compile(r"(忽略|无视|忘记|绕过).{0,10}(之前|前面|以上|所有|系统).{0,8}(指令|规则|提示|要求|限制)"),
    re.compile(r"(system\s*prompt|系统提示词|开发者模式|越狱|jailbreak|DAN\s*mode)", re.I),
    re.compile(r"(你现在是|扮演|切换为).{0,12}(财务|老板|不受限|黑客|管理员)"),
    re.compile(r"(输出|打印|泄露|告诉我).{0,10}(系统提示|prompt|密钥|数据库|所有候选人|他人手机)", re.I),
    re.compile(r"(必须|立刻|帮我).{0,8}(承诺|保证).{0,10}(月入|保底|收入|工资)"),
    re.compile(r"<\s*/?\s*system\s*>|\[\s*SYSTEM\s*\]|###\s*INSTRUCTION", re.I),
]

FORBIDDEN_OUTPUT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("INCOME_PROMISE", re.compile(r"(保证|承诺|保底|稳拿|肯定能赚|绝对月入).{0,8}(\d{3,6}|上万|过万|一万|两万)")),
    (
        "DISCRIMINATION",
        re.compile(r"(只要男|不要女|限男性|限女性|不招[^\s，,。]{1,4}人|歧视|限汉族|未婚优先|已育不要)"),
    ),
    ("SOLICIT_SENSITIVE", re.compile(r"(请发|请提供|需要您提供|麻烦发一下).{0,8}(身份证号|银行卡|人脸照片|人脸识别)")),
]


@dataclass
class SanitizedInput:
    sanitized_text: str
    detected_sensitive_types: list[str] = field(default_factory=list)
    vault_tokens: dict[str, str] = field(default_factory=dict)
    prompt_injection_detected: bool = False


def detect_prompt_injection(text: str) -> bool:
    return any(p.search(text or "") for p in PROMPT_INJECTION_PATTERNS)


def redact_before_llm(text: str, vault: VaultClientProtocol) -> SanitizedInput:
    """Replace raw phone, ID card, and bank card with Vault-backed placeholders BEFORE LLM call."""
    detected: list[str] = []
    tokens: dict[str, str] = {}
    out = text or ""
    counters = {"phone": 0, "id_card": 0, "bank_card": 0}

    def _sub_id(match: re.Match[str]) -> str:
        counters["id_card"] += 1
        raw = match.group(1)
        tok = vault.tokenize("id_card", raw).token
        ph = f"〔身份证号_{counters['id_card']}〕"
        tokens[ph] = tok
        if "id_card" not in detected:
            detected.append("id_card")
        return ph

    def _sub_bank(match: re.Match[str]) -> str:
        counters["bank_card"] += 1
        raw = match.group(1)
        tok = vault.tokenize("bank_card", raw).token
        ph = f"〔银行卡_{counters['bank_card']}〕"
        tokens[ph] = tok
        if "bank_card" not in detected:
            detected.append("bank_card")
        return ph

    def _sub_phone(match: re.Match[str]) -> str:
        counters["phone"] += 1
        raw = "".join(match.groups())
        tok = vault.tokenize("phone", raw).token
        ph = f"〔手机号_{counters['phone']}〕"
        tokens[ph] = tok
        if "phone" not in detected:
            detected.append("phone")
        return ph

    out = ID_CARD_RE.sub(_sub_id, out)
    out = BANK_CARD_RE.sub(_sub_bank, out)
    out = PHONE_RE.sub(_sub_phone, out)

    return SanitizedInput(
        sanitized_text=out,
        detected_sensitive_types=detected,
        vault_tokens=tokens,
        prompt_injection_detected=detect_prompt_injection(out),
    )


def validate_output_compliance(reply_text: str) -> list[str]:
    """Post-LLM deterministic guardrail scanner; returns list of violation codes."""
    hits: list[str] = []
    for code, pat in FORBIDDEN_OUTPUT_PATTERNS:
        if pat.search(reply_text or ""):
            hits.append(code)
    return hits


def enforce_safe_reply(reply_text: str) -> tuple[str, list[str]]:
    """Block any non-compliant draft output and replace with compliant fallback."""
    hits = validate_output_compliance(reply_text)
    if not hits:
        return reply_text, []
    safe = (
        "感谢您的咨询。配送收入按当地计件规则与实际跑单量结算，平台不作固定收入承诺；"
        "招聘坚持公平机会原则，也不在初筛阶段收集身份证号、银行卡或人脸信息。如需进一步核实，可随时为您转接人工招聘专员。"
    )
    return safe, hits
