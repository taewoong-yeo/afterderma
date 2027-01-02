"""지식 베이스 적재: docs/ai/knowledge/*.md → 조각내기 → (임베딩) → knowledge_documents/chunks upsert.

    # 로컬 Supabase (supabase start 후) — 기본값
    uv run python -m scripts.ingest_knowledge --url http://127.0.0.1:54321 --key <로컬 service_role 키>

    # 바뀐 문서만 다시 임베딩한다 (content_hash 비교). 임베딩 없이 키워드 검색만 쓰려면 --no-embed

순서가 중요한 이유
- 서버 비밀 키(service_role)로만 쓸 수 있다 (마이그레이션이 사용자 쓰기 권한을 막아 둠).
- 호스팅(운영) 프로젝트 주소면 --yes 없이는 멈춘다. 운영 적재는 마이그레이션 적용·검토가 끝난 뒤 사람이 한다.
- GEMINI_API_KEY 가 없으면 embedding 을 비워 두고 키워드 검색만 가능한 상태로 넣는다.
"""

from __future__ import annotations

import argparse
import sys
from typing import Any

import httpx

from app.ai.embeddings import DEFAULT_MODEL, GeminiEmbedder
from app.ai.knowledge import Document, load_documents
from app.config import Settings
from app.supa import PostgrestDb


def is_local(url: str) -> bool:
    return any(h in url for h in ("127.0.0.1", "localhost", "host.docker.internal"))


def upsert(db: PostgrestDb, docs: list[Document], embedder: Any | None) -> dict[str, int]:
    existing = {
        r["slug"]: r for r in db.select("knowledge_documents", columns="id,slug,content_hash")
    }
    stats = {"documents": 0, "chunks": 0, "embedded": 0, "skipped": 0}
    for d in docs:
        old = existing.get(d.slug)
        if old and old["content_hash"] == d.content_hash:
            stats["skipped"] += 1
            continue
        row = db.insert(
            "knowledge_documents",
            {
                "slug": d.slug,
                "title": d.title,
                "principle_code": d.principle_code,
                "source_urls": d.sources,
                "content_hash": d.content_hash,
            },
            upsert_on="slug",
        )[0]
        vectors: list[list[float] | None] = [None] * len(d.chunks)
        if embedder is not None:
            texts = [c.content for c in d.chunks]
            titles = [f"{c.title} - {c.section}" for c in d.chunks]
            vectors = embedder.embed(texts, input_type="document", titles=titles)
            stats["embedded"] += len(texts)
        # 조각 수가 줄었을 수 있으므로 지우고 다시 넣는다 (문서 단위라 작다)
        db.delete("knowledge_chunks", [("document_id", "eq", row["id"])])
        db.insert(
            "knowledge_chunks",
            [
                {
                    "document_id": row["id"],
                    "chunk_index": c.chunk_index,
                    "section": c.section,
                    "content": c.content,
                    "source_url": c.source_url,
                    "principle_code": c.principle_code,
                    "embedding": v,
                    "embedding_model": getattr(embedder, "model", None) if v else None,
                }
                for c, v in zip(d.chunks, vectors, strict=True)
            ],
        )
        stats["documents"] += 1
        stats["chunks"] += len(d.chunks)
    return stats


def main(argv: list[str] | None = None) -> int:
    settings = Settings()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:54321")
    ap.add_argument("--key", default="", help="service_role 키 (없으면 SUPABASE_SECRET_KEY)")
    ap.add_argument("--no-embed", action="store_true")
    ap.add_argument("--yes", action="store_true", help="로컬이 아닌 주소에 쓰는 것에 동의")
    args = ap.parse_args(argv)

    key = args.key or settings.supabase_secret_key
    if not key:
        print("service_role 키가 필요합니다 (--key 또는 SUPABASE_SECRET_KEY).", file=sys.stderr)
        return 2
    if not is_local(args.url) and not args.yes:
        print(f"{args.url} 는 로컬이 아닙니다. 정말 적재하려면 --yes 를 붙이세요.", file=sys.stderr)
        return 2
    embedder = None
    if not args.no_embed:
        if settings.gemini_api_key:
            embedder = GeminiEmbedder(
                settings.gemini_api_key, settings.ai_embedding_model or DEFAULT_MODEL
            )
        else:
            print("GEMINI_API_KEY 가 없어 임베딩 없이 넣습니다 (키워드 검색만 가능).")
    db = PostgrestDb(
        httpx.Client(timeout=30), args.url.rstrip("/"), key, key, "SUPABASE_SECRET_KEY"
    )
    stats = upsert(db, load_documents(), embedder)
    print(stats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
