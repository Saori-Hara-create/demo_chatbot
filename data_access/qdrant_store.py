"""
Tầng 3 (Data Access): Kết nối máy chủ Qdrant Vector Database thật (qdrant-client).
- Lưu trữ vector ngữ nghĩa 256 chiều (Cosine Similarity) cho các đoạn quy chế tuyển sinh tiếng Việt.
- Hỗ trợ lọc theo năm học qua Qdrant Payload Filter (FieldCondition).
- Tái lập chỉ mục không gián đoạn (Zero-downtime) bằng cơ chế hoán đổi nguyên tử Qdrant Collection Alias.
"""
import hashlib
import math
import re
import threading
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from qdrant_client import QdrantClient
from qdrant_client.models import (
    CreateAlias,
    CreateAliasOperation,
    DeleteAlias,
    DeleteAliasOperation,
    Distance,
    FieldCondition,
    Filter,
    MatchAny,
    PointStruct,
    VectorParams,
)

VECTOR_DIM = 256
ALIAS_NAME = "ictu_knowledge_active"

STOPWORDS = {
    "là", "của", "và", "các", "có", "cho", "em", "hỏi", "về", "ở", "tại", "được",
    "như", "thế", "nào", "bao", "nhiêu", "với", "trên", "trong", "theo", "từ", "đến",
    "một", "những", "này", "đó", "thì", "mà", "khi", "để", "hay", "hoặc", "ạ", "nhé",
    "ơi", "không", "gì", "cần", "làm", "sao", "bị", "vào", "ra", "đi", "tôi",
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
    bigrams_a = [f"{words_a[i]}_{words_a[i+1]}" for i in range(len(words_a) - 1)]
    bigrams_p = [f"{words_p[i]}_{words_p[i+1]}" for i in range(len(words_p) - 1)]
    return words_a + words_p + bigrams_a + bigrams_p


def embed_text_256(text: str) -> List[float]:
    """Chuyển văn bản tiếng Việt thành vector đặc trưng chuẩn hóa L2 (256 chiều) để nạp vào Qdrant."""
    vec = [0.0] * VECTOR_DIM
    toks = tokenize(text)
    if not toks:
        return vec
    for tok in toks:
        weight = 1.6 if "_" in tok else 1.0
        digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % VECTOR_DIM
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


class QdrantVectorStore:
    def __init__(self, qdrant_url: str = "http://127.0.0.1:6333"):
        self.qdrant_url = qdrant_url
        self.client = QdrantClient(url=qdrant_url, timeout=8.0)
        self._swap_lock = threading.Lock()
        self.index_version = 0
        self._active_collection: Optional[str] = None
        self._detect_existing_alias()

    def _detect_existing_alias(self):
        try:
            aliases = self.client.get_aliases().aliases
            for a in aliases:
                if a.alias_name == ALIAS_NAME:
                    self._active_collection = a.collection_name
                    m = re.search(r"_v(\d+)$", a.collection_name)
                    self.index_version = int(m.group(1)) if m else 1
                    break
        except Exception:
            pass

    def rebuild_index_zero_downtime(self, active_docs: List[Dict[str, Any]]) -> int:
        """
        Tạo collection Qdrant mới (ictu_knowledge_vN), nạp toàn bộ vector quy chế,
        sau đó hoán đổi nguyên tử Qdrant Alias (ictu_knowledge_active -> vN) với 0 giây gián đoạn.
        """
        with self._swap_lock:
            next_ver = self.index_version + 1
            new_col = f"ictu_knowledge_v{next_ver}"
            if self.client.collection_exists(new_col):
                self.client.delete_collection(new_col)

            self.client.create_collection(
                collection_name=new_col,
                vectors_config=VectorParams(size=VECTOR_DIM, distance=Distance.COSINE),
            )

            points = []
            for d in active_docs:
                combined = f"{d['title']} {d['article']} {d['content']} {d['year']}"
                points.append(
                    PointStruct(
                        id=int(d["id"]),
                        vector=embed_text_256(combined),
                        payload=dict(d),
                    )
                )
            if points:
                self.client.upsert(collection_name=new_col, points=points, wait=True)

            # Hoán đổi Alias nguyên tử trên Qdrant (Zero-downtime swap)
            ops = []
            if self._active_collection:
                ops.append(DeleteAliasOperation(delete_alias=DeleteAlias(alias_name=ALIAS_NAME)))
            ops.append(
                CreateAliasOperation(
                    create_alias=CreateAlias(collection_name=new_col, alias_name=ALIAS_NAME)
                )
            )
            self.client.update_collection_aliases(change_aliases_operations=ops)

            old_col = self._active_collection
            self._active_collection = new_col
            self.index_version = next_ver

            # Dọn collection phiên bản cũ sau khi alias đã trỏ sang bản mới
            if old_col and old_col != new_col:
                try:
                    self.client.delete_collection(old_col)
                except Exception:
                    pass
            return self.index_version

    def search_top_k(
        self, query: str, top_k: int = 3, year_filter: Optional[int] = None
    ) -> Tuple[List[Dict[str, Any]], float]:
        if self.index_version == 0:
            self._detect_existing_alias()
        if not self._active_collection:
            return [], 0.0

        q_vec = embed_text_256(query)
        if not any(q_vec):
            return [], 0.0

        q_filter = None
        if year_filter:
            q_filter = Filter(
                must=[
                    FieldCondition(
                        key="year",
                        match=MatchAny(any=[year_filter, year_filter - 1]),
                    )
                ]
            )

        res = self.client.query_points(
            collection_name=ALIAS_NAME,
            query=q_vec,
            query_filter=q_filter,
            limit=max(top_k, 5),
            with_payload=True,
        )
        hits = res.points or []
        if not hits:
            return [], 0.0

        low_q = strip_accents(query.lower())
        out_of_scope_hints = [
            "y khoa", "bac si", "duoc si", "luat", "thoi tiet", "bong da",
            "du lich", "khach san", "mat hoc ba", "no ho so", "bao luu",
            "chuyen truong", "quan doi", "cong an", "mien giam thue",
        ]
        oom_penalty = 0.45 if any(h in low_q for h in out_of_scope_hints) else 1.0
        q_unique = set(w for w in re.findall(r"[a-z0-9]+", low_q) if w not in STOPWORDS and len(w) > 1)

        scored = []
        for pt in hits:
            doc = dict(pt.payload or {})
            cosine = max(0.0, float(pt.score or 0.0))
            d_plain = strip_accents(
                f"{doc.get('title', '')} {doc.get('article', '')} {doc.get('content', '')}".lower()
            )
            overlap_ratio = sum(1 for w in q_unique if w in d_plain) / max(len(q_unique), 1)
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
