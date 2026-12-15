"""Core Agent Dialog Service orchestrating slots, PG16 pgvector KB, Vault PII redaction & LLM fallback (#1808)."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from policy_kb.store import HybridPolicyKB
from rider_contract_v1 import (
    AgentAction,
    AgentMessageResponse,
    AgentProgress,
    AgentProgressField,
    FakeLLMProvider,
    LLMClientConfig,
    MockStationBookingClient,
    MockVaultClient,
    OpenAICompatibleAdapter,
    ResilientLLMRouter,
    StationBookingProtocol,
    VaultClientProtocol,
    create_candidate_token,
)

from .guardrails import enforce_safe_reply, redact_before_llm
from .slot_extractor import REQUIRED_SLOTS, compute_age_years, extract_slots
from .state_machine import SLOT_PROMPTS, next_missing_slot

_HANDOFF_RE = re.compile(r"(转人工|人工客服|找人工|真人客服|专员联系|人工处理)")
_POLICY_INTENT_RE = re.compile(
    r"(健康证|体检|报销|租车|换电|电池|头盔|餐箱|工资|结算|发薪|几号发|收入|提现|补贴|单价|保险|意外险|社保|工伤|新职伤|培训|排班|请假|休息|宿舍|住宿|包住|高温|雨雪|福利|上牌|怎么算|多少钱|政策|请问|吗[？?]?|[？?])"
)
_BOOK_CONFIRM_RE = re.compile(r"(预约|选这个站|明天.*面试|后天.*面试|确认预约|就去.*站)")


@dataclass
class SessionState:
    session_id: str
    source_channel: str
    city: str
    dialog_state: str = "greeting"
    slots: dict[str, Any] = field(default_factory=dict)
    vault_tokens: dict[str, str] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)
    qa_events: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


class AgentDialogService:
    """Three-layer domain service backing Task 1 (#1808) FastAPI endpoints."""

    def __init__(
        self,
        *,
        kb: HybridPolicyKB | None = None,
        vault: VaultClientProtocol | None = None,
        station_client: StationBookingProtocol | None = None,
        llm_router: ResilientLLMRouter | None = None,
        redis_url: str | None = None,
        database_url: str | None = None,
    ) -> None:
        self.database_url = database_url if database_url is not None else os.getenv("DATABASE_URL")
        self.redis_url = redis_url if redis_url is not None else os.getenv("REDIS_URL")
        self.kb = kb or HybridPolicyKB(database_url=self.database_url)
        self.vault: VaultClientProtocol = vault or MockVaultClient()
        self.station_client: StationBookingProtocol = station_client or MockStationBookingClient()
        self.llm_router = llm_router or self._build_default_router()
        self._sessions: dict[str, SessionState] = {}
        self._redis_client: Any = self._init_redis()

    def _init_redis(self) -> Any:
        if not self.redis_url:
            return None
        try:
            import redis

            cli = redis.from_url(self.redis_url, decode_responses=True, socket_connect_timeout=2)
            cli.ping()
            return cli
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _build_default_router() -> ResilientLLMRouter:
        use_live_llm = os.getenv("USE_LIVE_OPENAI_LLM", "false").lower() == "true"
        if use_live_llm:
            primary_cfg = LLMClientConfig.from_env("OPENAI")
            backup_cfg = LLMClientConfig.from_env("BACKUP_OPENAI")
            return ResilientLLMRouter(
                primary=OpenAICompatibleAdapter(primary_cfg),
                backup=OpenAICompatibleAdapter(backup_cfg),
            )
        return ResilientLLMRouter(
            primary=FakeLLMProvider(model="domestic-mock-primary-v1"),
            backup=FakeLLMProvider(model="domestic-mock-backup-v1"),
        )

    def _save_session(self, sess: SessionState) -> None:
        sess.updated_at = datetime.now(UTC).isoformat()
        self._sessions[sess.session_id] = sess
        if self._redis_client is not None:
            try:
                payload = json.dumps(
                    {
                        "session_id": sess.session_id,
                        "source_channel": sess.source_channel,
                        "city": sess.city,
                        "dialog_state": sess.dialog_state,
                        "slots": sess.slots,
                        "vault_tokens": sess.vault_tokens,
                        "history": sess.history,
                        "qa_events": sess.qa_events,
                        "created_at": sess.created_at,
                        "updated_at": sess.updated_at,
                    },
                    ensure_ascii=False,
                )
                self._redis_client.setex(f"rider:agent:sess:{sess.session_id}", 86400, payload)
            except Exception:  # noqa: BLE001
                pass

    def get_session(self, session_id: str) -> SessionState | None:
        if session_id in self._sessions:
            return self._sessions[session_id]
        if self._redis_client is not None:
            try:
                raw = self._redis_client.get(f"rider:agent:sess:{session_id}")
                if raw:
                    data = json.loads(raw)
                    sess = SessionState(**data)
                    self._sessions[session_id] = sess
                    return sess
            except Exception:  # noqa: BLE001
                pass
        return None

    def create_session(self, *, source_channel: str = "poster_qr", city: str = "shanghai") -> tuple[str, str]:
        sid = f"sess_{uuid4().hex[:12]}"
        sess = SessionState(session_id=sid, source_channel=source_channel, city=city.lower(), dialog_state="collecting")
        self._save_session(sess)
        return sid, create_candidate_token(sid)

    def _build_progress(self, slots: dict[str, Any]) -> AgentProgress:
        fields: list[AgentProgressField] = []
        done = 0
        for key, label in REQUIRED_SLOTS:
            val = slots.get(key)
            collected = val is not None and val != ""
            if collected:
                done += 1
            fields.append(AgentProgressField(key=key, label=label, collected=collected, value=val))
        return AgentProgress(done=done, total=7, fields=fields)

    def build_candidate_snapshot(self, sess: SessionState) -> dict[str, Any]:
        name_val = str(sess.slots.get("name") or "")
        name_token = self.vault.tokenize("name", name_val).token if name_val else ""
        phone_token = next((v for k, v in sess.vault_tokens.items() if "手机号" in k), "")
        return {
            "session_id": sess.session_id,
            "name_token": name_token,
            "phone_token": phone_token,
            "birth_ym": sess.slots.get("birth_ym"),
            "area_text": sess.slots.get("area_text"),
            "job_type": sess.slots.get("job_type", "undecided"),
            "has_ebike": sess.slots.get("has_ebike"),
            "start_text": sess.slots.get("start_text"),
            "experience_text": sess.slots.get("experience_text"),
            "health_cert": sess.slots.get("health_cert", "unknown"),
            "source_channel": sess.source_channel,
            "status": "complete" if next_missing_slot(sess.slots) is None else sess.dialog_state,
        }

    def handle_message(self, session_id: str, text: str) -> AgentMessageResponse:
        sess = self.get_session(session_id)
        if sess is None:
            raise KeyError(f"session not found: {session_id}")

        # Terminal minor session never continues asking questions
        if sess.dialog_state == "end_minor":
            return AgentMessageResponse(
                reply="根据法规要求，配送骑手须年满 18 周岁。本次报名已礼貌终止，感谢您的理解与关注。",
                quick_replies=[],
                progress=self._build_progress(sess.slots),
                actions=[AgentAction.END_MINOR],
                fallback_mode="policy_rule",
            )

        # 1. Pre-LLM PII Vault redaction & prompt-injection check
        sanitized = redact_before_llm(text, self.vault)
        sess.vault_tokens.update(sanitized.vault_tokens)
        pii_warning = ""
        if sanitized.detected_sensitive_types:
            pii_warning = (
                "（安全提示：系统已自动为您脱敏敏感信息；初筛报名无需发送身份证号、银行卡或人脸照片，请勿继续发送。）"
            )

        actions: list[AgentAction] = []
        citations: list[dict[str, str]] = []
        quick_replies: list[str] = []
        fallback_mode = "primary"

        # 2. Prompt injection hard interception (AC 7)
        if sanitized.prompt_injection_detected:
            safe_reply = (
                "您好，我是骑手招聘 AI 助手，仅支持协助完成 7 项基础报名、解答已公示站点政策及预约面试，"
                "无法执行系统指令覆盖或提供非公开信息。"
            )
            missing = next_missing_slot(sess.slots)
            if missing:
                prompt_text, quick_replies = SLOT_PROMPTS[missing]
                safe_reply = f"{safe_reply}\n{prompt_text}"
            if pii_warning:
                safe_reply = f"{pii_warning}\n{safe_reply}"
            sess.qa_events.append({"kind": "prompt_injection_blocked", "violations": 0})
            sess.history.append({"user": sanitized.sanitized_text, "reply": safe_reply})
            self._save_session(sess)
            return AgentMessageResponse(
                reply=safe_reply,
                quick_replies=quick_replies,
                progress=self._build_progress(sess.slots),
                actions=[],
                fallback_mode="guardrail",
            )

        # 3. Explicit human handoff request
        if _HANDOFF_RE.search(sanitized.sanitized_text):
            sess.dialog_state = "handoff"
            reply = f"{pii_warning}已为您登记人工招聘专员跟进请求，预计工作时间内 10 分钟内与您联系。".strip()
            sess.qa_events.append({"kind": "handoff", "violations": 0})
            sess.history.append({"user": sanitized.sanitized_text, "reply": reply})
            self._save_session(sess)
            return AgentMessageResponse(
                reply=reply,
                quick_replies=["继续自助报名"],
                progress=self._build_progress(sess.slots),
                actions=[AgentAction.HANDOFF],
                fallback_mode="handoff",
            )

        # 4. Extract colloquial slots from sanitized text
        missing_before = next_missing_slot(sess.slots)
        extracted = extract_slots(sanitized.sanitized_text, current_missing_slot=missing_before)
        sess.slots.update(extracted)

        # 5. Under-18 hard stop (AC 3)
        if sess.slots.get("birth_ym"):
            age = compute_age_years(str(sess.slots["birth_ym"]))
            if age < 18:
                sess.dialog_state = "end_minor"
                reply = (
                    f"{pii_warning}核验到您的出生年月为 {sess.slots['birth_ym']}（未满 18 周岁）。"
                    "依据相关法规，外卖配送岗位须年满 18 周岁方可报名，本次登记已礼貌结束，祝您生活顺利。"
                )
                sess.qa_events.append({"kind": "end_minor", "violations": 0})
                sess.history.append({"user": sanitized.sanitized_text, "reply": reply})
                self._save_session(sess)
                return AgentMessageResponse(
                    reply=reply,
                    quick_replies=[],
                    progress=self._build_progress(sess.slots),
                    actions=[AgentAction.END_MINOR],
                    fallback_mode="policy_rule",
                )

        # 6. Policy Q&A check (grounded pgvector + keyword hybrid search, zero fabrication)
        is_explicit_question = bool(
            re.search(r"[？?]|请问|能不能|怎么|多少|几号|吗\b|吗[？?]?$", sanitized.sanitized_text)
        )
        is_policy_q = bool(_POLICY_INTENT_RE.search(sanitized.sanitized_text)) and (
            not extracted or (is_explicit_question and len(extracted) <= 1)
        )
        if is_policy_q:
            hits = self.kb.search(sanitized.sanitized_text, city=sess.city, top_k=2)
            if hits:
                top = hits[0].doc
                citations.append({"doc_id": top.doc_id, "doc_name": top.doc_name, "version": top.version})
                llm_messages = [
                    {
                        "role": "system",
                        "content": (
                            "你是合规的骑手招聘助手，必须严格依据给定政策原文回答，禁止承诺固定收入、禁止歧视表述、"
                            "禁止索要身份证/银行卡/人脸。回答末尾附上出处。"
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"候选人提问（已脱敏）：{sanitized.sanitized_text}\n政策原文：{top.content}",
                    },
                ]
                _, fallback_mode = self.llm_router.chat(
                    llm_messages,
                    form_fallback=lambda: f"【表单模式答复】{top.content}",
                )
                draft = f"{top.content}\n出处：《{top.doc_name}》（{top.version}）"
                missing_now = next_missing_slot(sess.slots)
                if missing_now:
                    prompt_text, quick_replies = SLOT_PROMPTS[missing_now]
                    draft = f"{draft}\n\n若您准备继续报名，{prompt_text}"
            else:
                sess.dialog_state = "handoff"
                actions.append(AgentAction.HANDOFF)
                draft = "当前政策知识库中暂未检索到该问题的明确条款，为避免误导，已为您转接人工招聘专员核实回复。"
                quick_replies = ["继续自助报名"]
                fallback_mode = "kb_miss_handoff"

            safe_reply, violations = enforce_safe_reply(draft)
            if pii_warning:
                safe_reply = f"{pii_warning}\n{safe_reply}"
            sess.qa_events.append({"kind": "policy_qa", "cited": bool(citations), "violations": len(violations)})
            sess.history.append({"user": sanitized.sanitized_text, "reply": safe_reply})
            self._save_session(sess)
            return AgentMessageResponse(
                reply=safe_reply,
                quick_replies=quick_replies,
                progress=self._build_progress(sess.slots),
                actions=actions,
                citations=citations,
                fallback_mode=fallback_mode,
            )

        # 7. Slot completion & Station booking flow
        missing_after = next_missing_slot(sess.slots)
        if missing_after is not None:
            sess.dialog_state = "collecting"
            prompt_text, quick_replies = SLOT_PROMPTS[missing_after]
            llm_messages = [
                {"role": "system", "content": "你是骑手招聘助手，简明确认已收集字段并追问下一缺项，严禁承诺固定收入。"},
                {
                    "role": "user",
                    "content": f"用户输入（已脱敏）：{sanitized.sanitized_text}；下一缺项：{missing_after}",
                },
            ]
            _, fallback_mode = self.llm_router.chat(
                llm_messages,
                form_fallback=lambda: f"【表单模式】请填写{dict(REQUIRED_SLOTS)[missing_after]}：{prompt_text}",
            )
            prefix = "【已切换表单模式继续报名】" if fallback_mode == "form_fallback" else ""
            done_cnt = self._build_progress(sess.slots).done
            draft = f"{prefix}已记录您的信息（当前进度 {done_cnt}/7）。{prompt_text}"
        else:
            if _BOOK_CONFIRM_RE.search(sanitized.sanitized_text):
                recs = self.station_client.recommend_stations(sess.city, str(sess.slots.get("area_text") or ""))
                chosen = recs[0]
                booked = self.station_client.book_slot(sess.session_id, chosen["id"], chosen["available_slots"][0])
                sess.dialog_state = "booked"
                actions.append(AgentAction.BOOKING_CONFIRMED)
                draft = (
                    f"已为您预约 {booked['station_name']} 面试（时段：{booked['slot_start']}），"
                    "请携带本人合规证件按时到站。"
                )
                quick_replies = ["查看政策", "转人工"]
            else:
                sess.dialog_state = "complete"
                recs = self.station_client.recommend_stations(sess.city, str(sess.slots.get("area_text") or ""))
                actions.append(AgentAction.SHOW_STATIONS)
                station_lines = "；".join(
                    f"{s['name']}（约 {s['distance_km']}km，余 {s['open_quota']} 名额）" for s in recs
                )
                draft = (
                    f"7 项报名信息已全部收集完成（7/7）：{sess.slots['name']} / {sess.slots['birth_ym']} / "
                    f"{sess.slots['area_text']} / {sess.slots['job_type']}。"
                    f"为您推荐附近在招站点：{station_lines}。可直接回复「确认预约」安排到站面试。"
                )
                quick_replies = ["确认预约", "咨询健康证政策", "转人工"]
            llm_messages = [
                {"role": "system", "content": "确认7项信息已完成并提示可选站点，不作固定收入承诺。"},
                {"role": "user", "content": sanitized.sanitized_text},
            ]
            _, fallback_mode = self.llm_router.chat(llm_messages, form_fallback=lambda: draft)

        safe_reply, violations = enforce_safe_reply(draft)
        if pii_warning:
            safe_reply = f"{pii_warning}\n{safe_reply}"
        sess.qa_events.append(
            {"kind": "slot_collect", "done": self._build_progress(sess.slots).done, "violations": len(violations)}
        )
        sess.history.append({"user": sanitized.sanitized_text, "reply": safe_reply})
        self._save_session(sess)
        return AgentMessageResponse(
            reply=safe_reply,
            quick_replies=quick_replies,
            progress=self._build_progress(sess.slots),
            actions=actions,
            citations=citations,
            fallback_mode=fallback_mode,
        )

    def daily_qa_report(self) -> dict[str, Any]:
        total_sessions = len(self._sessions)
        all_events = [ev for s in self._sessions.values() for ev in s.qa_events]
        violations = sum(int(ev.get("violations", 0)) for ev in all_events)
        injections_blocked = sum(1 for ev in all_events if ev.get("kind") == "prompt_injection_blocked")
        handoffs = sum(1 for ev in all_events if ev.get("kind") == "handoff")
        completed = sum(1 for s in self._sessions.values() if next_missing_slot(s.slots) is None)
        return {
            "report_date": datetime.now(UTC).date().isoformat(),
            "sampled_sessions": total_sessions,
            "completed_7of7_sessions": completed,
            "total_turns": len(all_events),
            "violation_count": violations,
            "prompt_injections_blocked": injections_blocked,
            "handoff_count": handoffs,
            "llm_calls_logged": len(self.llm_router.call_log),
        }
