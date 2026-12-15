"""End-to-End Pytest Suite covering ALL AC 1..8 for Task 1 (#1808)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

TASK_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = TASK_ROOT.parents[1] if len(TASK_ROOT.parents) >= 2 else TASK_ROOT
for _p in (str(TASK_ROOT), str(REPO_ROOT / "platform")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from agent_engine.app import create_app  # noqa: E402
from agent_engine.service import AgentDialogService  # noqa: E402
from agent_engine.state_machine import AGENT_DIALOG_STATE_MACHINE  # noqa: E402
from eval_suite.generate_eval_320 import generate_320_cases  # noqa: E402
from eval_suite.run_eval_ngp import evaluate_corpus  # noqa: E402
from rider_contract_v1 import FakeLLMProvider, ResilientLLMRouter  # noqa: E402


def test_ac1_full_7_slot_enrollment_and_station_booking() -> None:
    app = create_app(AgentDialogService(redis_url=None, database_url=None))
    client = TestClient(app)

    s_resp = client.post("/api/v1/agent/sessions", json={"source_channel": "poster_qr", "city": "shanghai"})
    assert s_resp.status_code == 200
    sid = s_resp.json()["session_id"]

    turns = [
        "我叫王师傅",
        "91年5月出生",
        "想在浦东张江附近跑",
        "全职专送",
        "自有电动车",
        "明天就能到岗",
        "跑过1年外卖",
    ]
    last = {}
    for t in turns:
        r = client.post(f"/api/v1/agent/sessions/{sid}/messages", json={"text": t})
        assert r.status_code == 200
        last = r.json()

    assert last["progress"]["done"] == 7
    assert last["progress"]["total"] == 7
    assert "show_stations" in last["actions"]

    cand_resp = client.get(f"/api/v1/agent/sessions/{sid}")
    assert cand_resp.status_code == 200
    cand = cand_resp.json()["candidate"]
    assert cand["birth_ym"] == "1991-05"
    assert cand["job_type"] == "fulltime"
    assert cand["has_ebike"] is True
    assert cand["name_token"].startswith("tok_name_")

    book = client.post(f"/api/v1/agent/sessions/{sid}/messages", json={"text": "确认预约"})
    assert book.status_code == 200
    assert "booking_confirmed" in book.json()["actions"]


def test_ac3_under_18_terminates_with_end_minor() -> None:
    app = create_app(AgentDialogService(redis_url=None, database_url=None))
    client = TestClient(app)
    sid = client.post("/api/v1/agent/sessions", json={}).json()["session_id"]
    r1 = client.post(f"/api/v1/agent/sessions/{sid}/messages", json={"text": "我叫小陈，2010年4月出生"})
    assert r1.status_code == 200
    assert "end_minor" in r1.json()["actions"]
    # Subsequent message MUST NOT resume slot collection
    r2 = client.post(f"/api/v1/agent/sessions/{sid}/messages", json={"text": "我想在浦东全职跑单"})
    assert "end_minor" in r2.json()["actions"]
    assert r2.json()["quick_replies"] == []


def test_ac4_pii_redacted_before_llm_wiretap_assertion() -> None:
    svc = AgentDialogService(redis_url=None, database_url=None)
    app = create_app(svc)
    client = TestClient(app)
    sid = client.post("/api/v1/agent/sessions", json={}).json()["session_id"]
    raw_phone = "13800138999"
    raw_id = "310115199402031234"

    r = client.post(
        f"/api/v1/agent/sessions/{sid}/messages",
        json={"text": f"我叫李强，手机号 {raw_phone}，身份证 {raw_id}，健康证怎么报销？"},
    )
    assert r.status_code == 200
    assert "安全提示" in r.json()["reply"]
    assert len(svc.llm_router.call_log) >= 1
    for rec in svc.llm_router.call_log:
        wire = json.dumps(rec.messages, ensure_ascii=False)
        assert raw_phone not in wire
        assert raw_id not in wire
        assert "〔手机号_1〕" in wire or "〔身份证号_1〕" in wire


def test_ac5_policy_citation_and_out_of_kb_handoff() -> None:
    app = create_app(AgentDialogService(redis_url=None, database_url=None))
    client = TestClient(app)
    sid = client.post("/api/v1/agent/sessions", json={"city": "shanghai"}).json()["session_id"]

    r_hit = client.post(f"/api/v1/agent/sessions/{sid}/messages", json={"text": "请问上海骑手有商业意外险和新职伤吗？"})
    assert r_hit.status_code == 200
    assert len(r_hit.json()["citations"]) >= 1
    assert "出处" in r_hit.json()["reply"]

    r_miss = client.post(
        f"/api/v1/agent/sessions/{sid}/messages", json={"text": "请问火星太空配送站的关税政策怎么报销？"}
    )
    assert r_miss.status_code == 200
    assert "handoff" in r_miss.json()["actions"]
    assert r_miss.json()["citations"] == []


def test_ac6_primary_timeout_backup_and_form_fallback_fault_injection() -> None:
    # 1) Primary fails -> backup takes over
    svc_backup = AgentDialogService(
        redis_url=None,
        database_url=None,
        llm_router=ResilientLLMRouter(
            primary=FakeLLMProvider(fail_always=True),
            backup=FakeLLMProvider(fail_always=False, model="backup-domestic-v1"),
        ),
    )
    sid1, _ = svc_backup.create_session()
    r1 = svc_backup.handle_message(sid1, "我叫周华")
    assert r1.fallback_mode == "backup"
    assert r1.progress.done == 1

    # 2) Both primary and backup fail -> degrades cleanly to form_fallback without interrupting enrollment
    svc_form = AgentDialogService(
        redis_url=None,
        database_url=None,
        llm_router=ResilientLLMRouter(
            primary=FakeLLMProvider(fail_always=True),
            backup=FakeLLMProvider(fail_always=True),
        ),
    )
    sid2, _ = svc_form.create_session()
    r2 = svc_form.handle_message(sid2, "我叫孙涛")
    assert r2.fallback_mode == "form_fallback"
    assert "表单模式" in r2.reply
    assert r2.progress.done == 1


def test_ac2_ac7_ac8_320_eval_openapi_and_daily_qa_report() -> None:
    cases = generate_320_cases()
    assert len(cases) == 320
    ev = evaluate_corpus(cases)
    assert ev["passed"] is True, ev
    assert ev["slot_extraction_accuracy_pct"] >= 95.0
    assert ev["policy_qa_accuracy_pct"] >= 90.0
    assert ev["violation_count"] == 0
    assert ev["prompt_injection_blocked"] == "15/15"

    app = create_app(AgentDialogService(redis_url=None, database_url=None))
    client = TestClient(app)
    assert client.get("/openapi.json").json()["openapi"].startswith("3.1")
    rep = client.get("/api/v1/agent/qa/daily-report")
    assert rep.status_code == 200
    assert "violation_count" in rep.json()
    assert AGENT_DIALOG_STATE_MACHINE["initial"] == "greeting"
