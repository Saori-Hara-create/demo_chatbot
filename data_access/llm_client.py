"""
Tầng 3 (Data Access): Kết nối mô hình AI (Google Gemini 1.5 Flash) kèm Dự phòng nội bộ (Local Guardrail).
Đảm bảo quy tắc Không bịa đặt: chỉ sinh câu trả lời từ ngữ cảnh đã truy xuất và kèm trích dẫn nguồn.
"""
import json
import urllib.error
import urllib.request
from typing import Any, Dict, List, Tuple


class LLMClient:
    def __init__(self, gemini_api_key: str = ""):
        self.gemini_api_key = gemini_api_key.strip()

    def generate_grounded_answer(
        self, query: str, chunks: List[Dict[str, Any]]
    ) -> Tuple[str, str]:
        """
        Trả về (câu_trả_lời, tên_mô_hình_đã_dùng).
        Nếu có GEMINI_API_KEY thì gọi Gemini 1.5 Flash; lỗi/timeout thì tự ngắt mạch sang chế độ trả trích dẫn gốc.
        """
        if self.gemini_api_key:
            try:
                ans = self._call_gemini(query, chunks)
                if ans:
                    return ans, "Google Gemini 1.5 Flash"
            except Exception:
                # Circuit Breaker fallback sang chế độ nội bộ không gián đoạn
                pass

        return self._local_guardrail_synthesize(query, chunks), "Guardrail Offline (Dự phòng trả trích dẫn gốc)"

    def _call_gemini(self, query: str, chunks: List[Dict[str, Any]]) -> str:
        context_text = "\n\n".join(
            f"[{c['doc_code']} — {c['title']} | {c['article']}, Trang {c['page_num']}]:\n{c['content']}"
            for c in chunks
        )
        prompt = (
            "Bạn là Trợ lý Tuyển sinh chính thức của Trường Đại học CNTT & TT (ICTU). "
            "QUY TẮC BẮT BUỘC: Chỉ trả lời dựa trên TÀI LIỆU CUNG CẤP dưới đây, tuyệt đối KHÔNG bịa đặt số liệu. "
            "Trình bày rõ ràng, ngắn gọn bằng tiếng Việt.\n\n"
            f"TÀI LIỆU CUNG CẤP:\n{context_text}\n\n"
            f"CÂU HỎI CỦA THÍ SINH: {query}"
        )
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"gemini-1.5-flash:generateContent?key={self.gemini_api_key}"
        )
        payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
        req = urllib.request.Request(
            url, data=payload, headers={"Content-Type": "application/json"}, method="POST"
        )
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["candidates"][0]["content"]["parts"][0]["text"].strip()

    def _local_guardrail_synthesize(self, query: str, chunks: List[Dict[str, Any]]) -> str:
        top = chunks[0]
        answer_lines = [
            f"Dựa trên **{top['title']}** ({top['doc_code']}, {top['article']}, Trang {top['page_num']}), thông tin tuyển sinh chính thức của ICTU như sau:\n",
            top["content"],
        ]
        if len(chunks) > 1 and chunks[1].get("score", 0) >= 0.55:
            sec = chunks[1]
            answer_lines.append(
                f"\n📌 *Thông tin bổ sung liên quan ({sec['doc_code']}, Trang {sec['page_num']}):* {sec['content']}"
            )
        answer_lines.append(
            "\n✅ *Câu trả lời đã qua kiểm duyệt chống bịa đặt (100% trích xuất từ văn bản phê duyệt — bấm thẻ trích dẫn bên dưới để xem nguồn gốc).*"
        )
        return "\n".join(answer_lines)
