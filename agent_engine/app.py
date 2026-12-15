"""FastAPI ASGI Application for Task 1 (#1808): Rider Agent Dialog Engine & Policy KB."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

TASK_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = TASK_ROOT.parents[1] if len(TASK_ROOT.parents) >= 2 else TASK_ROOT
for _p in (str(TASK_ROOT), str(REPO_ROOT / "platform")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from rider_contract_v1 import (  # noqa: E402
    AgentMessageRequest,
    AgentMessageResponse,
    AgentSessionCreateRequest,
    AgentSessionCreateResponse,
    create_ops_router,
)

from agent_engine.service import AgentDialogService  # noqa: E402


class PolicyImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc_name: str = Field(..., min_length=2, max_length=128)
    version: str = Field(..., min_length=1, max_length=32)
    city: str = Field(default="shanghai", min_length=2, max_length=64)
    markdown_text: str = Field(..., min_length=4, max_length=50000)


def create_app(service: AgentDialogService | None = None) -> FastAPI:
    svc = service or AgentDialogService()
    app = FastAPI(
        title="骑手招聘 Agent 对话引擎与政策知识库服务",
        version="1.0.0",
        description="严格遵循共用接口契约 v1 的 7 项口语报名对话引擎、PG16 pgvector 混合政策知识库与合规护栏服务。",
    )
    app.state.agent_service = svc
    app.include_router(create_ops_router("rider-agent-kb"))

    @app.post("/api/v1/agent/sessions", response_model=AgentSessionCreateResponse, tags=["agent"])
    def create_session(req: AgentSessionCreateRequest | None = None) -> AgentSessionCreateResponse:
        body = req or AgentSessionCreateRequest()
        sid, tok = svc.create_session(source_channel=body.source_channel, city=body.city)
        return AgentSessionCreateResponse(session_id=sid, candidate_token=tok)

    @app.post("/api/v1/agent/sessions/{session_id}/messages", response_model=AgentMessageResponse, tags=["agent"])
    def post_message(session_id: str, req: AgentMessageRequest) -> AgentMessageResponse:
        try:
            return svc.handle_message(session_id, req.text)
        except KeyError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "SESSION_NOT_FOUND", "message": "会话不存在或已过期"},
            ) from exc

    @app.get("/api/v1/agent/sessions/{session_id}", tags=["agent"])
    def get_session_candidate(session_id: str) -> dict[str, Any]:
        sess = svc.get_session(session_id)
        if sess is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "SESSION_NOT_FOUND", "message": "会话不存在"},
            )
        return {
            "session_id": sess.session_id,
            "dialog_state": sess.dialog_state,
            "candidate": svc.build_candidate_snapshot(sess),
        }

    @app.post("/api/v1/agent/kb/import", tags=["policy_kb"])
    def import_policy_kb(req: PolicyImportRequest) -> dict[str, Any]:
        imported = svc.kb.import_markdown(
            doc_name=req.doc_name, version=req.version, city=req.city, markdown_text=req.markdown_text
        )
        return {"imported_sections": imported, "doc_name": req.doc_name, "version": req.version, "city": req.city}

    @app.get("/api/v1/agent/qa/daily-report", tags=["qa"])
    def get_daily_qa_report() -> dict[str, Any]:
        return svc.daily_qa_report()

    return app


app = create_app()
