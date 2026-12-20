"""
Shared Contracts — Danh bạ địa chỉ (Service Discovery / Registry) của 6 Microservices độc lập.
Hỗ trợ chạy cục bộ (127.0.0.1:8000..8005) và chạy trên Docker Compose (tên service trong mạng ictu-net).
"""
import os

SERVICE_URLS = {
    "api_gateway":      os.getenv("API_GATEWAY_URL",      "http://127.0.0.1:8000"),
    "rag_engine":       os.getenv("RAG_ENGINE_URL",       "http://127.0.0.1:8001"),
    "llm_guardrail":    os.getenv("LLM_GUARDRAIL_URL",    "http://127.0.0.1:8002"),
    "handover_service": os.getenv("HANDOVER_SERVICE_URL", "http://127.0.0.1:8003"),
    "knowledge_cms":    os.getenv("KNOWLEDGE_CMS_URL",    "http://127.0.0.1:8004"),
    "analytics_audit":  os.getenv("ANALYTICS_AUDIT_URL",  "http://127.0.0.1:8005"),
}

SERVICE_META = [
    {"id": 1, "key": "api_gateway",      "name": "API Gateway & Auth (Nginx)",     "port": 8000, "module": "services.api_gateway.app:app"},
    {"id": 2, "key": "rag_engine",       "name": "RAG Search & Vector Engine",     "port": 8001, "module": "services.rag_engine.app:app"},
    {"id": 3, "key": "llm_guardrail",    "name": "LLM Response & Guardrail",       "port": 8002, "module": "services.llm_guardrail.app:app"},
    {"id": 4, "key": "handover_service", "name": "Handover & Routing Service",     "port": 8003, "module": "services.handover_service.app:app"},
    {"id": 5, "key": "knowledge_cms",    "name": "Knowledge Management CMS",       "port": 8004, "module": "services.knowledge_cms.app:app"},
    {"id": 6, "key": "analytics_audit",  "name": "Analytics & Audit Service",      "port": 8005, "module": "services.analytics_audit.app:app"},
]
