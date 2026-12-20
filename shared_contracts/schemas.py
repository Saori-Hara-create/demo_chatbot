"""
Shared Contracts — Các mô hình dữ liệu trao đổi (DTO / API Contracts) dùng chung giữa 6 Microservices.
"""
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ChatQueryRequest(BaseModel):
    session_id: str = Field(..., min_length=2, max_length=64)
    student_name: str = Field(default="Thí sinh ICTU", max_length=80)
    question: str = Field(..., min_length=1, max_length=1000)
    force_handover: bool = False


class ThresholdUpdateRequest(BaseModel):
    confidence_threshold: float = Field(..., ge=0.1, le=0.95)


class LLMGenerateRequest(BaseModel):
    question: str
    chunks: List[Dict[str, Any]]
    confidence: float


class RecordMessageRequest(BaseModel):
    session_id: str
    student_name: str = "Thí sinh ICTU"
    sender: str
    sender_name: str
    content: str
    citations: List[Dict[str, Any]] = []
    confidence: Optional[float] = None
    source: str = "rag"
    latency_ms: float = 0.0


class CreateTicketRequest(BaseModel):
    session_id: str
    student_name: str
    reason: str
    confidence: float


class ClaimRequest(BaseModel):
    agent_name: str = Field(..., min_length=2, max_length=80)


class AgentReplyRequest(BaseModel):
    agent_name: str = Field(..., min_length=2, max_length=80)
    content: str = Field(..., min_length=1, max_length=1500)


class PublishDocRequest(BaseModel):
    doc_code: str = Field(..., min_length=2, max_length=60)
    title: str = Field(..., min_length=3, max_length=200)
    category: str = Field(..., min_length=2, max_length=40)
    year: int = Field(default=2026, ge=2020, le=2035)
    article: str = Field(default="Điều 1", max_length=120)
    page_num: int = Field(default=1, ge=1, le=500)
    content: str = Field(..., min_length=10, max_length=4000)
    replace_category: bool = False


class PeakSimRequest(BaseModel):
    users: int = Field(default=5000, ge=50, le=20000)


class AuditEventPayload(BaseModel):
    event_type: str
    actor: str
    summary: str
    latency_ms: float = 0.0
    status_code: int = 200
    is_query: bool = False
    is_handover: bool = False
    is_409: bool = False


class WSBroadcastPayload(BaseModel):
    event_type: str
    data: Dict[str, Any]
