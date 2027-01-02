"""지식 베이스(RAG) 읽기·검색.

원문은 docs/ai/knowledge/*.md 이고, DB(knowledge_documents / knowledge_chunks)에 적재해서 검색한다.

왜 두 가지 검색을 다 두나? (docs/ai/README.md "RAG 검색 비교")
- 키워드 검색: 질문에 "리쥬란", "D+4", "엠보싱" 처럼 **정확한 단어**가 있으면 강하다. 돈이 안 들고 빠르다.
- 의미 검색(임베딩): "얼굴이 퉁퉁 부었어" 처럼 문서와 **다른 말로** 물어도 찾는다. 임베딩 API 비용이 든다.
- 하이브리드: 두 결과를 순위 기준으로 섞는다(RRF). 한쪽이 놓친 것을 다른 쪽이 보완한다.

이 파일에는
- md 파일 → 조각(Chunk) 으로 자르는 코드 (적재 스크립트와 테스트가 같이 씀)
- DB 없이 도는 메모리 키워드 검색 (테스트, 오프라인 평가용. SQL 함수와 같은 규칙을 흉내 낸다)
- DB 검색(키워드 RPC, 벡터 RPC), 하이브리드 합치기
가 있다.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
KNOWLEDGE_DIR = REPO_ROOT / "docs" / "ai" / "knowledge"

_FRONT = re.compile(r"^---\n(.*?)\n---\n", re.S)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_SOURCE_LINE = re.compile(r"^source:\s*(https://\S+)\s*$", re.M)


@dataclass
class Chunk:
    slug: str  # 문서 id (파일 이름)
    title: str
    principle_code: str | None
    chunk_index: int
    section: str  # "## 원리" 의 "원리"
    content: str
    source_url: str

    @property
    def key(self) -> str:
        return f"{self.slug}#{self.chunk_index}"


@dataclass
class Document:
    slug: str
    title: str
    principle_code: str | None
    procedures: list[str]
    sources: list[str]
    content_hash: str
    chunks: list[Chunk] = field(default_factory=list)


@dataclass
class Hit:
    """검색 결과 1개. 답변에 인용할 때 source_url 을 꼭 같이 쓴다."""

    key: str
    title: str
    section: str
    content: str
    source_url: str
    principle_code: str | None
    score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.key,
            "title": self.title,
            "section": self.section,
            "content": self.content,
            "source_url": self.source_url,
        }


def parse_document(slug: str, text: str) -> Document:
    text = text.replace("\r\n", "\n")
    m = _FRONT.match(text)
    if not m:
        raise ValueError(f"{slug}: 맨 위에 --- 로 감싼 머리말(frontmatter)이 필요합니다")
    meta = yaml.safe_load(m.group(1)) or {}
    body = _COMMENT.sub("", text[m.end() :])
    sources = list(meta.get("sources") or [])
    if not sources:
        raise ValueError(f"{slug}: sources(출처 URL)가 하나 이상 있어야 합니다")
    doc = Document(
        slug=meta.get("id") or slug,
        title=meta["title"],
        principle_code=meta.get("principle_code"),
        procedures=list(meta.get("procedures") or []),
        sources=sources,
        content_hash=hashlib.sha256(text.encode()).hexdigest()[:16],
    )
    # "## 제목" 단위로 자른다. 한 조각 = 한 가지 주제(원리/깊이/부작용/회복/주의/간격) 라서
    # 검색 결과가 주제별로 딱 떨어지고, 출처도 조각마다 붙일 수 있다.
    parts = re.split(r"^##\s+(.+)$", body, flags=re.M)
    for i in range(1, len(parts), 2):
        section = parts[i].strip()
        raw = parts[i + 1].strip()
        src = _SOURCE_LINE.search(raw)
        content = _SOURCE_LINE.sub("", raw).strip()
        if not content:
            continue
        doc.chunks.append(
            Chunk(
                slug=doc.slug,
                title=doc.title,
                principle_code=doc.principle_code,
                chunk_index=len(doc.chunks),
                section=section,
                content=content,
                source_url=src.group(1) if src else sources[0],
            )
        )
    return doc


def load_documents(directory: Path = KNOWLEDGE_DIR) -> list[Document]:
    return [
        parse_document(p.stem, p.read_text(encoding="utf-8"))
        for p in sorted(directory.glob("*.md"))
    ]


def load_chunks(directory: Path = KNOWLEDGE_DIR) -> list[Chunk]:
    return [c for d in load_documents(directory) for c in d.chunks]


# ------------------------------------------------------------------ 검색 인터페이스


class KnowledgeSearch(Protocol):
    name: str

    def search(
        self, query: str, principles: list[str] | None = None, limit: int = 5
    ) -> list[Hit]: ...


_WORD = re.compile(r"[0-9a-z가-힣]+")


def words(text: str) -> list[str]:
    return list(dict.fromkeys(_WORD.findall(text.lower())))


def _trigrams(text: str) -> set[str]:
    # pg_trgm 과 같은 방식: 단어마다 앞 공백 2개, 뒤 공백 1개를 붙여 3글자씩 자른다
    out: set[str] = set()
    for w in _WORD.findall(text.lower()):
        padded = f"  {w} "
        out.update(padded[i : i + 3] for i in range(len(padded) - 2))
    return out


def word_similarity(query: str, text: str) -> float:
    """pg_trgm 의 word_similarity 근사값: 질문 trigram 중 본문에 있는 비율."""
    q = _trigrams(query)
    if not q:
        return 0.0
    return len(q & _trigrams(text)) / len(q)


def _chunk_hit(c: Chunk, score: float) -> Hit:
    return Hit(c.key, c.title, c.section, c.content, c.source_url, c.principle_code, score)


@dataclass
class LocalKeywordSearch:
    """DB 없이 메모리에서 도는 키워드 검색. SQL 함수 search_knowledge_keyword 와 같은 규칙:
    단어 앞부분 일치(OR) 개수 + trigram 유사도. 테스트와 오프라인 평가에서 쓴다."""

    chunks: list[Chunk]
    name: str = "keyword-local"

    def search(self, query, principles=None, limit=5):
        q_words = words(query)
        scored = []
        for c in self.chunks:
            if principles and c.principle_code not in principles:
                continue
            text = f"{c.section} {c.content}"
            c_words = words(text)
            matched = sum(1 for w in q_words if any(cw.startswith(w) for cw in c_words))
            rank = matched / (len(q_words) or 1)
            sim = word_similarity(query, text)
            score = rank + sim
            if matched or sim > 0.3:
                scored.append((score, c.key, c))
        scored.sort(key=lambda t: (-t[0], t[1]))
        return [_chunk_hit(c, s) for s, _, c in scored[:limit]]


@dataclass
class DbKeywordSearch:
    """Supabase RPC search_knowledge_keyword (사용자 토큰으로 부르면 RLS 가 적용된다)."""

    db: Any  # app.supa.Db (rpc 지원)
    name: str = "keyword"

    def search(self, query, principles=None, limit=5):
        rows = self.db.rpc(
            "search_knowledge_keyword",
            {"p_query": query, "p_principles": principles or None, "p_limit": limit},
        )
        return [_row_hit(r) for r in rows]


@dataclass
class DbSemanticSearch:
    """질문을 임베딩한 뒤 RPC match_knowledge_chunks (pgvector 코사인 유사도)."""

    db: Any
    embedder: Any  # app.ai.embeddings.Embedder
    name: str = "semantic"

    def search(self, query, principles=None, limit=5):
        vec = self.embedder.embed([query], input_type="query")[0]
        rows = self.db.rpc(
            "match_knowledge_chunks",
            {"p_embedding": vec, "p_principles": principles or None, "p_limit": limit},
        )
        return [_row_hit(r) for r in rows]


def _row_hit(r: dict) -> Hit:
    return Hit(
        key=str(r.get("document_slug")) + "#" + str(r.get("chunk_id")),
        title=r["title"],
        section=r["section"],
        content=r["content"],
        source_url=r["source_url"],
        principle_code=r.get("principle_code"),
        score=float(r.get("score") or 0),
    )


@dataclass
class HybridSearch:
    """두 검색 결과를 RRF(Reciprocal Rank Fusion) 로 섞는다: 점수 = Σ 1/(60 + 순위).
    서로 단위가 다른 점수(키워드 점수 vs 코사인 유사도)를 직접 더하지 않고 "순위" 만 써서 공평하게 섞는다."""

    searches: list[KnowledgeSearch]
    name: str = "hybrid"

    def search(self, query, principles=None, limit=5):
        fused: dict[tuple[str, str], tuple[float, Hit]] = {}
        for s in self.searches:
            try:
                hits = s.search(query, principles, limit * 2)
            except Exception:  # 임베딩 API 장애 등: 다른 검색 결과로 계속한다
                continue
            for rank, h in enumerate(hits):
                k = (h.title, h.section)
                prev = fused.get(k, (0.0, h))
                fused[k] = (prev[0] + 1 / (60 + rank + 1), prev[1])
        ordered = sorted(fused.values(), key=lambda t: -t[0])[:limit]
        return [Hit(**{**h.__dict__, "score": round(s, 4)}) for s, h in ordered]


@dataclass
class LocalSemanticSearch:
    """메모리 의미 검색 (평가용). 조각 임베딩을 한 번 만들어 두고 코사인 유사도로 찾는다.
    DB 의 match_knowledge_chunks 와 같은 계산이다 (벡터를 정규화했으므로 내적 = 코사인)."""

    chunks: list[Chunk]
    embedder: Any
    name: str = "semantic-local"
    _vecs: list[list[float]] | None = None

    def _index(self) -> list[list[float]]:
        if self._vecs is None:
            self._vecs = self.embedder.embed(
                [c.content for c in self.chunks],
                input_type="document",
                titles=[f"{c.title} - {c.section}" for c in self.chunks],
            )
        return self._vecs

    def search(self, query, principles=None, limit=5):
        vecs = self._index()
        q = self.embedder.embed([query], input_type="query")[0]
        scored = []
        for c, v in zip(self.chunks, vecs, strict=True):
            if principles and c.principle_code not in principles:
                continue
            dot = sum(a * b for a, b in zip(q, v, strict=True))
            na = sum(a * a for a in q) ** 0.5 or 1.0
            nb = sum(b * b for b in v) ** 0.5 or 1.0
            scored.append((dot / (na * nb), c.key, c))
        scored.sort(key=lambda t: (-t[0], t[1]))
        return [_chunk_hit(c, s) for s, _, c in scored[:limit]]
