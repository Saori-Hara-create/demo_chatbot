"""
Shared Contracts — Event Bus bất đồng bộ (mô phỏng Publish sự kiện sang RabbitMQ → Analytics & Audit Service)
và đẩy thông báo WebSocket tới API Gateway mà không làm chậm luồng chat chính.
"""
import asyncio
import httpx
from shared_contracts.service_registry import SERVICE_URLS


async def publish_audit_event(
    event_type: str,
    actor: str,
    summary: str,
    latency_ms: float = 0.0,
    status_code: int = 200,
    is_query: bool = False,
    is_handover: bool = False,
    is_409: bool = False,
):
    payload = {
        "event_type": event_type,
        "actor": actor,
        "summary": summary,
        "latency_ms": latency_ms,
        "status_code": status_code,
        "is_query": is_query,
        "is_handover": is_handover,
        "is_409": is_409,
    }
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            await client.post(f"{SERVICE_URLS['analytics_audit']}/internal/events", json=payload)
    except Exception:
        # Không bao giờ để lỗi ghi Audit Log làm gián đoạn luồng chat chính!
        pass


def fire_and_forget_event(**kwargs):
    """Đẩy sự kiện bất đồng bộ chạy nền (không chặn phản hồi thí sinh)."""
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(publish_audit_event(**kwargs))
    except RuntimeError:
        pass


async def push_ws_event(event_type: str, data: dict):
    """Thông báo tới API Gateway để phát sự kiện WebSocket thời gian thực xuống trình duyệt."""
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            await client.post(
                f"{SERVICE_URLS['api_gateway']}/internal/ws/broadcast",
                json={"event_type": event_type, "data": data},
            )
    except Exception:
        pass
