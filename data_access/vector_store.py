"""
Tầng 3 (Data Access): Mô phỏng Qdrant Vector Database.
- Tìm kiếm ngữ nghĩa Top-k theo TF-IDF + Cosine Similarity tiếng Việt (có hỗ trợ không dấu & lọc năm học).
- Cập nhật chỉ mục chạy ngầm không gián đoạn (Zero-downtime index swap).
"""
import math
import re
import threading
import unicodedata
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple


STOPWORDS = {
    "là", "của", "và", "các", "có", "cho", "em", "hỏi", "về", "ở", "tại", "được",
    "như", "thế", "nào", "bao", "nhiêu", "với", "trên", "trong", "theo", "từ", "đến",
    "một", "những", "này", "đó", "thì", "mà", "khi", "để", "hay", "hoặc", "ạ", "nhé",
    "ơi", "không", "có", "gì", "cần", "làm", "sao", "bị", "vào", "ra", "đi", "tôi",
    "la", "cua", "va", "cac", "co", "cho", "hoi", "ve", "duoc", "nhu", "the", "nao",
    "bao", "nhieu", "voi", "tren", "trong", "theo", "tu", "den", "mot", "nhung", "thi",
}

SYNONYM_MAP = {
    "cntt": "công nghệ thông tin cntt",
    "ktpm": "kỹ thuật phần mềm ktpm",
    "khmt": "khoa học máy tính khmt",
    "attt": "an toàn thông tin attt",
    "ttđpt": "truyền thông đa phương tiện ttđpt",
    "ttdpt": "truyền thông đa phương tiện ttđpt",
    "ai": "trí tuệ nhân tạo ai",
    "tiền học": "học phí tín chỉ",
    "tien hoc": "học phí tín chỉ",
    "học phí": "học phí tín chỉ đồng",
    "điểm chuẩn": "điểm chuẩn trúng tuyển",
    "diem chuan": "điểm chuẩn trúng tuyển",
    "trúng tuyển": "điểm chuẩn trúng tuyển",
    "ielts": "ielts chứng chỉ ngoại ngữ quy đổi",
    "học bạ": "học bạ phương thức xét tuyển",
    "nhập học": "nhập học hồ sơ giấy báo",
    "học bổng": "học bổng thủ khoa khuyến khích",
    "ktx": "ký túc xá ktx",
    "ký túc xá": "ký túc xá ktx",
}


def strip_accents(s: str) -> str:
    s = s.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def tokenize(text: str) -> List[str]:
    low = unicodedata.normalize("NFC", text.lower())
    for k, v in SYNONYM_MAP.items():
        if k in low:
            low = low + " " + v
    accented_tokens = re.findall(r"[a-zà-ỹ0-9]+", low)
    plain_tokens = re.findall(r"[a-z0-9]+", strip_accents(low))

    words_a = [w for w in accented_tokens if w not in STOPWORDS and len(w) > 1]
    words_p = [w for w in plain_tokens if w not in STOPWORDS and len(w) > 1]

    # Tạo thêm 2-gram để khớp chính xác cụm từ tiếng Việt như "điểm chuẩn", "học phí", "nhập học"
    bigrams_a = [f"{words_a[i]}_{words_a[i+1]}" for i in range(len(words_a) - 1)]
    bigrams_p = [f"{words_p[i]}_{words_p[i+1]}" for i in range(len(words_p) - 1)]
    return words_a + words_p + bigrams_a + bigrams_p


class _VectorIndex:
    def __init__(self, docs: List[Dict[str, Any]]):
        self.docs = docs
        self.doc_tfs: List[Counter] = []
        df: Counter = Counter()
        for d in docs:
            combined = f"{d['title']} {d['article']} {d['content']} {d['year']}"
            toks = tokenize(combined)
            tf = Counter(toks)
            self.doc_tfs.append(tf)
            for term in tf.keys():
                df[term] += 1
        n = max(len(docs), 1)
        self.idf: Dict[str, float] = {
            term: math.log((n + 1) / (freq + 1)) + 1.0 for term, freq in df.items()
        }
        self.doc_vecs: List[Dict[str, float]] = []
        self.doc_norms: List[float] = []
        for tf in self.doc_tfs:
            vec = {term: cnt * self.idf.get(term, 1.0) for term, cnt in tf.items()}
            norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
            self.doc_vecs.append(vec)
            self.doc_norms.append(norm)


class VectorStoreSimulator:
    def __init__(self):
        self._swap_lock = threading.Lock()
        self._active_index = _VectorIndex([])
        self.index_version = 0

    def rebuild_index_zero_downtime(self, active_docs: List[Dict[str, Any]]) -> int:
        """
        Tạo bản chỉ mục mới ở luồng nền, xong 100% mới hoán đổi tham chiếu nguyên tử
        để không chặn luồng đọc của thí sinh (0 giây gián đoạn).
        """
        new_index = _VectorIndex(active_docs)
        with self._swap_lock:
            self._active_index = new_index
            self.index_version += 1
            return self.index_version

    def search_top_k(
        self, query: str, top_k: int = 3, year_filter: Optional[int] = None
    ) -> Tuple[List[Dict[str, Any]], float]:
        idx = self._active_index
        if not idx.docs:
            return [], 0.0

        q_toks = tokenize(query)
        if not q_toks:
            return [], 0.0

        q_tf = Counter(q_toks)
        q_vec = {t: cnt * idx.idf.get(t, 1.2) for t, cnt in q_tf.items()}
        q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

        # Kiểm tra câu hỏi có chứa tên ngành/chủ đề ngoài phạm vi ICTU (ví dụ Y khoa, Luật, Thời tiết, Mất học bạ)
        low_q = strip_accents(query.lower())
        out_of_scope_hints = [
            "y khoa", "bac si", "duoc si", "luat", "thoi tiet", "bong da",
            "du lich", "khach san", "mat hoc ba", "no ho so", "bao luu",
            "chuyen truong", "quan doi", "cong an", "mien giam thue",
        ]
        oom_penalty = 0.45 if any(h in low_q for h in out_of_scope_hints) else 1.0

        scored = []
        for i, doc in enumerate(idx.docs):
            if year_filter and doc["year"] not in (year_filter, year_filter - 1):
                continue
            d_vec = idx.doc_vecs[i]
            dot = sum(w * d_vec.get(t, 0.0) for t, w in q_vec.items())
            cosine = dot / (q_norm * idx.doc_norms[i])

            # Độ phủ từ khóa thực tế của câu hỏi trên văn bản
            q_unique = set(w for w in re.findall(r"[a-z0-9]+", low_q) if w not in STOPWORDS and len(w) > 1)
            d_plain = strip_accents((doc["title"] + " " + doc["article"] + " " + doc["content"]).lower())
            overlap_ratio = (
                sum(1 for w in q_unique if w in d_plain) / max(len(q_unique), 1)
            )

            # Điểm tin cậy tổng hợp (chuẩn hóa về [0, 0.98])
            raw_score = min(0.98, (cosine * 1.45 + overlap_ratio * 0.55) * oom_penalty)
            scored.append((raw_score, doc))

        scored.sort(key=lambda x: x[0], reverse=True)
        top_results = []
        for sc, doc in scored[:top_k]:
            if sc > 0.12:
                item = dict(doc)
                item["score"] = round(sc, 2)
                top_results.append(item)

        best_score = round(scored[0][0], 2) if scored else 0.0
        return top_results, best_score
