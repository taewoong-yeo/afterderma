"""RAG 검색 방식 비교: 키워드 vs 의미(임베딩) vs 하이브리드, 온톨로지 질문 확장 있음/없음.

정답: questions.yaml 의 knowledge (slug#소제목). 지표
- recall@4 : 정답 조각 중 상위 4개 안에 들어온 비율 (모델에게 4개를 넣으므로 4)
- MRR      : 첫 정답이 몇 등인지의 역수 평균 (1등=1, 2등=0.5 …). 높을수록 정답이 위에 온다

    uv run python -m scripts.ai_eval.retrieval_eval          # 키워드만 (키 불필요)
    VOYAGE_API_KEY=... uv run python -m scripts.ai_eval.retrieval_eval   # 의미·하이브리드까지
"""

from __future__ import annotations

from typing import Any

from app.ai.knowledge import HybridSearch, LocalKeywordSearch, LocalSemanticSearch, load_chunks
from app.ai.ontology import Ontology
from app.catalog import Catalog
from app.config import Settings
from scripts.ai_eval.fixtures import EVAL_DIR, load_questions

K = 4


def evaluate(
    search: Any, ontology: Ontology | None, questions: list[dict], hints: bool = True
) -> tuple[float, float]:
    recalls, rr = [], []
    for q in questions:
        want = q["knowledge"]
        query, principles = (q["q"], None)
        if ontology is not None:
            query, principles = ontology.expand_query(q["q"], section_hints=hints)
        hits = search.search(query, principles or None, K)
        keys = [f"{h.key.split('#')[0]}#{h.section}" for h in hits]
        recalls.append(sum(k in keys for k in want) / len(want))
        first = next((i for i, k in enumerate(keys) if k in want), None)
        rr.append(0.0 if first is None else 1 / (first + 1))
    return sum(recalls) / len(recalls), sum(rr) / len(rr)


def main() -> int:
    from tests.fakes import FakeDb, FakeStore

    questions = [q for q in load_questions() if q.get("knowledge")]
    ontology = Ontology(Catalog.load(FakeDb(FakeStore(), None), with_rules=True))
    chunks = load_chunks()
    keyword = LocalKeywordSearch(chunks)
    rows: list[tuple[str, Any, Ontology | None, bool]] = [
        ("키워드", keyword, None, False),
        ("키워드 + 온톨로지(제품→원리·형제)", keyword, ontology, False),
        ("키워드 + 온톨로지 + 의도(소제목)", keyword, ontology, True),
    ]
    settings = Settings()
    if settings.voyage_api_key:
        from app.ai.embeddings import VoyageEmbedder

        sem = LocalSemanticSearch(chunks, VoyageEmbedder(settings.voyage_api_key))
        hybrid = HybridSearch([keyword, sem])
        rows += [
            ("의미(voyage-4)", sem, None, False),
            ("의미 + 온톨로지 + 의도", sem, ontology, True),
            ("하이브리드(RRF)", hybrid, None, False),
            ("하이브리드 + 온톨로지 + 의도", hybrid, ontology, True),
        ]
    lines = [
        f"| 검색 방식 | recall@{K} | MRR |",
        "|---|---|---|",
    ]
    for name, s, ont, hints in rows:
        r, m = evaluate(s, ont, questions, hints)
        lines.append(f"| {name} | {r * 100:.0f}% | {m:.2f} |")
    if not settings.voyage_api_key:
        lines.append("| 의미 / 하이브리드 | VOYAGE_API_KEY 필요 (미측정) | - |")
    table = "\n".join(lines)
    out = EVAL_DIR / "results"
    out.mkdir(exist_ok=True)
    (out / "retrieval.md").write_text(
        f"# 지식 검색 비교 (질문 {len(questions)}개, 조각 {len(chunks)}개)\n\n{table}\n",
        encoding="utf-8",
    )
    print(table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
