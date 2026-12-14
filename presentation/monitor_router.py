"""
Tầng 1 (Presentation): Router Giám sát SLO (Prometheus/Grafana), Mô phỏng HPA (UC-05) & Nhật ký tập trung.
"""
from fastapi import APIRouter
from pydantic import BaseModel, Field


class PeakSimRequest(BaseModel):
    users: int = Field(default=5000, ge=50, le=20000)


def create_monitor_router(monitor_service, db) -> APIRouter:
    router = APIRouter(prefix="/api/v1/monitor", tags=["Monitoring & HPA"])

    @router.get("/metrics")
    async def get_metrics():
        return monitor_service.get_metrics()

    @router.post("/simulate-peak")
    async def simulate_peak(req: PeakSimRequest):
        return monitor_service.simulate_peak_load(req.users)

    @router.get("/audit-logs")
    async def get_audit_logs():
        return {"logs": db.list_audit_logs(limit=40)}

    return router
