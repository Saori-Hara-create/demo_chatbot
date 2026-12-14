"""
Tầng 1 (Presentation): Router quản lý chuyển tiếp tư vấn viên (UC-02), Nhận ca (200/409) & Trả lời qua WebSocket.
"""
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


class ClaimRequest(BaseModel):
    agent_name: str = Field(..., min_length=2, max_length=80)


class AgentReplyRequest(BaseModel):
    agent_name: str = Field(..., min_length=2, max_length=80)
    content: str = Field(..., min_length=1, max_length=1500)


def create_handover_router(handover_service, ws_hub) -> APIRouter:
    router = APIRouter(prefix="/api/v1/handover", tags=["Handover & Routing"])

    @router.get("/tickets")
    async def list_tickets():
        return {"tickets": handover_service.list_tickets_with_history()}

    @router.post("/tickets/{ticket_id}/claim")
    async def claim_ticket(ticket_id: int, req: ClaimRequest):
        status_code, payload = handover_service.claim_ticket(ticket_id, req.agent_name)
        if status_code == 200:
            await ws_hub.broadcast("handover_claimed", payload["ticket"])
        return JSONResponse(status_code=status_code, content=payload)

    @router.post("/tickets/{ticket_id}/simulate-race")
    async def simulate_race(ticket_id: int):
        res = handover_service.simulate_concurrent_claim(ticket_id)
        for r in res["results"]:
            if r["status_code"] == 200 and r.get("ticket"):
                await ws_hub.broadcast("handover_claimed", r["ticket"])
        return res

    @router.post("/tickets/{ticket_id}/reply")
    async def agent_reply(ticket_id: int, req: AgentReplyRequest):
        status_code, payload = handover_service.send_agent_reply(ticket_id, req.agent_name, req.content)
        if status_code == 200:
            await ws_hub.broadcast("agent_message", payload)
        return JSONResponse(status_code=status_code, content=payload)

    return router
