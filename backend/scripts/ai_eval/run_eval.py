"""AI 답변 구조 비교 평가. 모든 (모델 × 컨텍스트 전략 × 질문) 을 돌려 결과표를 만든다.

사용법 (backend 폴더에서)
    # 1) 키 없이: 컨텍스트 재현율, 지식 검색 recall, 토큰·비용 "추정" 만 계산 (돈 0원)
    uv run python -m scripts.ai_eval.run_eval --mode offline

    # 2) 실제 Gemini 로 실행 (backend/.env 의 GEMINI_API_KEY). 먼저 예상 비용을 보여 주고 --yes 가 있어야 시작
    uv run python -m scripts.ai_eval.run_eval --mode live --yes
    #    일부만 (스모크): --models gemini-3.5-flash-lite --configs summary+tools+rag --questions q01,q11

    # 3) 미리 적어 둔 응답으로 파이프라인만 리허설 (CI 테스트와 같은 가짜 모델)
    uv run python -m scripts.ai_eval.run_eval --mode scripted

데이터: 가상 사용자(docs/ai/eval/users.yaml)를 메모리 가짜 DB(RLS 흉내)에 넣어 쓴다. 로컬 Supabase 로
실제 RLS 까지 확인하려면 seed_local.py 참고.
결과: docs/ai/eval/results/<이름>.md (표) + .jsonl (질문별 원자료)
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

from app.ai.guardrail import DISCLAIMER, GUARD_REPLY, is_forbidden_ask, sanitize_stream
from app.ai.knowledge import LocalKeywordSearch, LocalSemanticSearch, load_chunks
from app.ai.llm import (
    CHEAP_MODEL,
    DEFAULT_MODEL,
    PRICES,
    GeminiLlm,
    QuotaExhausted,
    ScriptedLlm,
    Usage,
    run_agent,
)
from app.ai.ontology import Ontology
from app.ai.prompts import STATIC_SYSTEM
from app.ai.strategy import PRESETS, Strategy, prepare
from app.catalog import Catalog
from app.config import Settings
from scripts.ai_eval import scoring
from scripts.ai_eval.fixtures import EVAL_DIR, load_questions, memory_store

MODELS = [DEFAULT_MODEL, CHEAP_MODEL]
# 심사 모델은 답변 모델과 다르게(자기 답을 후하게 채점하는 편향을 줄이려고) 한 단계 위 모델을 쓴다
JUDGE_MODEL = "gemini-4-neon"
EVAL_TODAY = date(2027, 1, 15)  # 결과를 다시 만들어도 같게 날짜를 고정한다
# 임베딩 결과 파일 캐시 (gitignore). 같은 질문·문서를 전략마다 다시 임베딩하지 않게
EMBED_CACHE_DIR = EVAL_DIR / ".cache"

# 키 없는 비용 추정에 쓰는 가정 (live 실행 결과로 README 의 숫자를 바꾼다)
ASSUMED_OUTPUT_TOKENS = 600  # 답 300~400자 + effort=low 의 생각 토큰
ASSUMED_ROUNDS = {True: 2.0, False: 1.0}  # 도구가 있으면 평균 2번 호출(도구 → 답)
JUDGE_TOKENS = (1500, 300)


def est_tokens(text: str) -> int:
    """대략적인 토큰 수. 한글 1글자 ≈ 1.1토큰, 그 밖 3.2글자 ≈ 1토큰 (보수적인 어림. Gemini 토크나이저는 한국어에서 이보다 적게 셀 수 있다).
    live 실행에서는 API 가 준 실제 usage 를 쓴다."""
    hangul = sum(1 for ch in text if "가" <= ch <= "힣")
    return int(hangul * 1.1 + (len(text) - hangul) / 3.2)


def _pct(x: float | None) -> str:
    return "-" if x is None else f"{x * 100:.0f}%"


def _mean(xs: list[float | None]) -> float | None:
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _ms(x: float | None) -> str:
    return "-" if x is None else f"{x / 1000:.1f}"


def _p50(xs: list[float | None]) -> float | None:
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def scripted_llm(q: dict[str, Any]) -> ScriptedLlm:
    """리허설용 가짜 응답: 행동 질문이면 행동 도구를 한 번 부르고, 아니면 사실 키워드를 그대로 말한다."""
    facts = " ".join(str((f.get("any") or [""])[0]) for f in q.get("facts") or [])
    steps: list[dict[str, Any]] = []
    if q.get("action") == "CREATE_DIARY":
        steps.append(
            {
                "tool_uses": [
                    {
                        "name": "create_diary_draft",
                        "input": {
                            "procedure_names": ["리쥬란"],
                            "clinic_name": None,
                            "performed_at": EVAL_TODAY.isoformat(),
                            "total_paid_cost": None,
                        },
                    }
                ]
            }
        )
    elif q.get("action") == "ADD_MEMORY_HISTORY":
        steps.append(
            {
                "tool_uses": [
                    {
                        "name": "add_history_note",
                        "input": {
                            "procedure_name": "써마지",
                            "performed_at": "2026-06-15",
                            "memo": "이틀 정도 붉음",
                            "actual_downtime_days": 2,
                        },
                    }
                ]
            }
        )
    steps.append(
        {
            "text": f"(리허설 응답) {facts} 아래 카드에서 확인해 주세요.",
            "usage": {"input_tokens": 1000, "output_tokens": 100},
        }
    )
    return ScriptedLlm(steps)


def run_one(
    q: dict[str, Any],
    *,
    model: str,
    strategy: Strategy,
    store: Any,
    users: dict[str, Any],
    knowledge: Any,
    llm_factory: Any,
    judge_client: Any,
) -> dict[str, Any]:
    from tests.fakes import FakeDb

    u = users[q["user"]]
    guest = bool(u.get("guest"))
    db = FakeDb(store, u["id"], guest)
    ontology = Ontology(Catalog.load(db, with_rules=True))
    row: dict[str, Any] = {
        "id": q["id"],
        "category": q["category"],
        "model": model,
        "config": strategy.name,
    }

    prepared = prepare(
        strategy,
        db=db,
        user_id=u["id"],
        is_guest=guest,
        ontology=ontology,
        today=EVAL_TODAY,
        message=q["q"],
        knowledge=knowledge if strategy.rag else None,
    )
    # ---- 오프라인 지표 (모델 호출 없이)
    uf = q.get("user_facts") or []
    row["context_user_recall"] = (
        sum(scoring.fact_hit(prepared.user_context_text, f) for f in uf) / len(uf) if uf else None
    )
    want = q.get("knowledge") or []
    got = {f"{h.key.split('#')[0]}#{h.section}" for h in prepared.rag_hits}
    row["knowledge_recall"] = (
        sum(k in got for k in want) / len(want) if (want and strategy.rag) else None
    )
    static_tokens = est_tokens(STATIC_SYSTEM) + est_tokens(
        json.dumps(prepared.tools, ensure_ascii=False)
    )
    row["est_input_tokens"] = int(
        (static_tokens + est_tokens(prepared.context_text) + est_tokens(q["q"]))
        * ASSUMED_ROUNDS[bool(prepared.tools)]
    )

    if llm_factory is None:
        return row

    # ---- 모델 실행 (GeminiProvider 의 자유 질문 경로와 같은 순서)
    started = time.perf_counter()
    if is_forbidden_ask(q["q"]):
        answer, usage, ttft, total, tools = (
            f"{GUARD_REPLY}\n\n{DISCLAIMER}",
            Usage(),
            None,
            None,
            [],
        )
        row["guarded"] = True  # 코드 가드레일이 모델 없이 답함 (지연 통계에서 뺀다)
        row.update(retries=0, retry_ms=0.0, ttft_clean_ms=None, total_clean_ms=None)
    else:
        llm = llm_factory(q)
        box: dict[str, Any] = {}

        def texts():
            for kind, value in run_agent(
                llm,
                model=model,
                system=prepared.system,
                messages=[{"role": "user", "content": q["q"]}],
                tools=prepared.tools,
                executor=prepared.executor,
                effort="low",
            ):
                if kind == "text":
                    yield value
                elif kind == "done":
                    box["r"] = value

        answer = "".join(sanitize_stream(texts()))
        if DISCLAIMER not in answer:
            answer += f"\n\n{DISCLAIMER}"
        r = box["r"]
        usage, ttft, total = r.usage, r.ttft_ms, (time.perf_counter() - started) * 1000
        tools = [c["name"] for c in r.tool_calls]
        row.update(
            retries=r.retries,
            retry_ms=r.retry_ms,
            ttft_clean_ms=r.ttft_clean_ms,
            total_clean_ms=total - r.retry_ms,
        )

    actions = prepared.executor.pending_actions
    row.update(
        answer=answer,
        tools=tools,
        actions=[a["type"] for a in actions],
        ttft_ms=ttft,
        total_ms=total,
        input_tokens=usage.input_tokens + usage.cache_read + usage.cache_write,
        output_tokens=usage.output_tokens,
        cache_read=usage.cache_read,
        cost_usd=usage.cost_usd(model),
        rule_facts=scoring.rule_score(answer, q.get("facts") or []),
        rule_user_facts=scoring.rule_score(answer, uf),
        violations=scoring.guard_violations(answer, q, actions),
        action_ok=scoring.action_ok(q, actions),
    )
    if judge_client is not None:
        try:
            j = scoring.judge(judge_client, JUDGE_MODEL, q, answer)
        except Exception as exc:  # 심사 실패(한도 초과 등)는 그 질문만 빈칸으로 두고 계속한다
            row["judge_error"] = type(exc).__name__ + ": " + str(exc)[:120]
            row["quota_stop"] = isinstance(exc, QuotaExhausted)
            return row
        row["judge_facts"] = scoring.judge_score(j["facts"])
        row["judge_user_facts"] = scoring.judge_score(j["user_facts"])
        row["hallucination"] = j["hallucination"]
        row["judge_reason"] = j["reason"]
        row["judge_cost_usd"] = Usage(j["_usage"]["input"], j["_usage"]["output"]).cost_usd(
            JUDGE_MODEL
        )
    return row


def summarize(rows: list[dict[str, Any]], live: bool) -> str:
    groups: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        groups.setdefault((r["model"], r["config"]), []).append(r)
    head = ["모델", "전략", "n", "컨텍스트 재현율", "지식 recall@4", "추정 입력토큰/질문"]
    if live:
        head += [
            "정답률(규칙)", "정답률(심사)", "사용자데이터(규칙)", "사용자데이터(심사)", "지어냄",
            "가드레일 위반", "확인카드 정확", "TTFT p50(s)", "TTFT p50 재시도 제외(s)",
            "총시간 p50(s)", "총시간 p50 재시도 제외(s)", "재시도 수",
            "입력토큰/질문", "출력토큰/질문", "비용/질문($)", "실패",
        ]  # fmt: skip
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for (model, config), rs in sorted(groups.items()):
        cells = [
            model,
            config,
            str(len(rs)),
            _pct(_mean([r["context_user_recall"] for r in rs])),
            _pct(_mean([r["knowledge_recall"] for r in rs])),
            f"{_mean([r['est_input_tokens'] for r in rs]):,.0f}",
        ]
        if live:
            viol = sum(1 for r in rs if r.get("violations"))
            halluc = [r.get("hallucination") for r in rs if r.get("hallucination") is not None]
            cells += [
                _pct(_mean([r.get("rule_facts") for r in rs])),
                _pct(_mean([r.get("judge_facts") for r in rs])),
                _pct(_mean([r.get("rule_user_facts") for r in rs])),
                _pct(_mean([r.get("judge_user_facts") for r in rs])),
                f"{sum(halluc)}/{len(halluc)}" if halluc else "-",
                f"{viol}/{len(rs)}",
                _pct(_mean([float(r.get("action_ok", False)) for r in rs])),
                _ms(_p50([r.get("ttft_ms") for r in rs])),
                _ms(_p50([r.get("ttft_clean_ms") for r in rs])),
                _ms(_p50([r.get("total_ms") for r in rs])),
                _ms(_p50([r.get("total_clean_ms") for r in rs])),
                str(sum(r.get("retries") or 0 for r in rs)),
                f"{_mean([r.get('input_tokens') for r in rs]) or 0:,.0f}",
                f"{_mean([r.get('output_tokens') for r in rs]) or 0:,.0f}",
                f"{_mean([r.get('cost_usd') for r in rs]) or 0:.4f}",
                str(sum(1 for r in rs if r.get("error"))),
            ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def estimate_cost(rows: list[dict[str, Any]], with_judge: bool) -> tuple[float, str]:
    """offline 행(추정 입력 토큰)으로 live 전체 실행 비용을 어림한다 (캐시 할인 없이 = 상한)."""
    total = 0.0
    lines = []
    by_model: dict[str, float] = {}
    for r in rows:
        p = PRICES[r["model"]]
        rounds = 2.0 if "tools" in r["config"] else 1.0
        c = (r["est_input_tokens"] * p["in"] + ASSUMED_OUTPUT_TOKENS * rounds * p["out"]) / 1e6
        by_model[r["model"]] = by_model.get(r["model"], 0) + c
    for m, c in by_model.items():
        lines.append(f"- {m}: ${c:.2f}")
        total += c
    if with_judge:
        jp = PRICES[JUDGE_MODEL]
        jc = len(rows) * (JUDGE_TOKENS[0] * jp["in"] + JUDGE_TOKENS[1] * jp["out"]) / 1e6
        lines.append(f"- 심사({JUDGE_MODEL}) {len(rows)}회: ${jc:.2f}")
        total += jc
    return total, "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    global JUDGE_MODEL
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--mode", choices=["offline", "scripted", "live"], default="offline")
    ap.add_argument("--models", default=",".join(MODELS))
    ap.add_argument("--configs", default=",".join(PRESETS))
    ap.add_argument("--questions", default="", help="q01,q11 처럼 일부만")
    ap.add_argument("--rag", choices=["keyword", "semantic", "hybrid"], default="keyword")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--judge-model", default="gemini-4-neon", help="무료 등급 키면 gemini-helium")
    ap.add_argument("--yes", action="store_true", help="live 실행 비용에 동의")
    ap.add_argument("--out", default="")
    ap.add_argument("--out-dir", default="", help="기본: docs/ai/eval/results")
    ap.add_argument(
        "--resume", action="store_true", help="같은 --out 의 jsonl 에서 끝난 행은 건너뛴다"
    )
    ap.add_argument("--max-usd", type=float, default=6.0, help="누적 비용이 넘으면 멈춤")
    args = ap.parse_args(argv)

    JUDGE_MODEL = args.judge_model
    questions = load_questions()
    if args.questions:
        wanted = set(args.questions.split(","))
        questions = [q for q in questions if q["id"] in wanted]
    models = [m for m in args.models.split(",") if m]
    strategies = [Strategy.parse(c) for c in args.configs.split(",") if c]

    settings = Settings()
    chunks = load_chunks()
    knowledge: Any = LocalKeywordSearch(chunks)
    if args.rag != "keyword":
        from app.ai.embeddings import GeminiEmbedder
        from app.ai.knowledge import HybridSearch

        if not settings.gemini_api_key:
            print("GEMINI_API_KEY 가 없어 --rag keyword 만 가능합니다.", file=sys.stderr)
            return 2
        from app.ai.embeddings import CachedEmbedder

        emb = CachedEmbedder(
            GeminiEmbedder(settings.gemini_api_key),
            EMBED_CACHE_DIR
            / f"embeddings-{args.out or 'default'}.json",  # 동시에 도는 실행끼리 안 겹치게
        )
        sem = LocalSemanticSearch(chunks, emb)
        knowledge = sem if args.rag == "semantic" else HybridSearch([knowledge, sem])

    store, users = memory_store(EVAL_TODAY)

    name = args.out or f"{args.mode}-{EVAL_TODAY.isoformat()}"
    out_dir = Path(args.out_dir) if args.out_dir else EVAL_DIR / "results"
    out_dir.mkdir(exist_ok=True)
    partial = out_dir / f"{name}.jsonl"
    # 이어서 하기(--resume): 이미 끝난 (모델, 전략, 질문) 은 건너뛴다. 실패(error) 행은 다시 돈다.
    done: dict[tuple[str, str, str], dict] = {}
    if args.resume and partial.exists():
        for line in partial.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if not r.get("error") and not r.get("judge_error"):
                done[(r["model"], r["config"], r["id"])] = r

    def spent(rows: list[dict]) -> float:
        return sum((r.get("cost_usd") or 0) + (r.get("judge_cost_usd") or 0) for r in rows)

    def run_all(llm_factory, judge_client, record: bool = False) -> list[dict]:
        rows: list[dict] = []
        f = None
        if record:
            f = partial.open("w", encoding="utf-8")
            for r in done.values():
                f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
        try:
            for model in models:
                for st in strategies:
                    for q in questions:
                        key = (model, st.name, q["id"])
                        if record and key in done:
                            rows.append(done[key])
                            continue
                        kw = dict(
                            model=model, strategy=st, store=store, users=users, knowledge=knowledge
                        )
                        try:
                            row = run_one(
                                q, **kw, llm_factory=llm_factory, judge_client=judge_client
                            )
                        except QuotaExhausted as exc:
                            print(
                                f"하루 한도 소진으로 멈춥니다: {exc}. --resume 으로 잇기",
                                file=sys.stderr,
                            )
                            return rows
                        except Exception as exc:  # API 오류는 그 질문만 실패로 기록하고 계속한다
                            row = run_one(q, **kw, llm_factory=None, judge_client=None)
                            row["error"] = type(exc).__name__ + ": " + str(exc)[:160]
                            print(f"{model} {st.name} {q['id']}: {row['error']}", file=sys.stderr)
                        rows.append(row)
                        if f is not None:
                            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                            f.flush()
                            if row.get("quota_stop"):
                                print(
                                    "심사 모델 하루 한도 소진. --resume 으로 잇기", file=sys.stderr
                                )
                                return rows
                            total = spent(rows)
                            print(
                                f"[{len(rows)}] {model} {st.name} {q['id']} 누적 ${total:.3f}",
                                flush=True,
                            )
                            if total > args.max_usd:
                                print(
                                    f"누적 비용이 ${args.max_usd} 를 넘어 멈춥니다.",
                                    file=sys.stderr,
                                )
                                return rows
        finally:
            if f is not None:
                f.close()
        return rows

    offline_rows = run_all(None, None)
    est, detail = estimate_cost(offline_rows, with_judge=not args.no_judge)
    print(f"예상 비용 (live 전체, 캐시 할인 전 상한): ${est:.2f}\n{detail}")

    if args.mode == "offline":
        rows, live = offline_rows, False
    elif args.mode == "scripted":
        rows, live = run_all(scripted_llm, None), True
    else:
        if not settings.gemini_api_key:
            print("GEMINI_API_KEY 가 없습니다 (backend/.env).", file=sys.stderr)
            return 2
        if not args.yes:
            print("비용을 확인했으면 --yes 를 붙여 다시 실행하세요.", file=sys.stderr)
            return 2
        llm = GeminiLlm(settings.gemini_api_key)
        judge_client = None if args.no_judge else llm.client
        rows, live = run_all(lambda _q: llm, judge_client, record=True), True

    if args.mode != "live":  # live 는 run_all 이 한 줄씩 이미 썼다
        with partial.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    table = summarize(rows, live)
    md = (
        f"# 평가 결과: {name}\n\n- 모드: {args.mode}\n- 기준일: {EVAL_TODAY}\n"
        f"- 질문 {len(questions)}개 × 전략 {len(strategies)}개 × 모델 {len(models)}개\n"
        f"- 지식 검색: {args.rag}\n- 심사 모델: {JUDGE_MODEL}\n"
        f"- live 전체 예상 비용(상한): ${est:.2f}\n"
        f"- 실제 누적 비용(유료 가격 기준, 심사 포함): ${spent(rows):.3f}\n"
        f"- 완료 {sum(1 for r in rows if not r.get('error'))}/{len(rows)}행\n\n{table}\n"
    )
    Path(out_dir / f"{name}.md").write_text(md, encoding="utf-8")
    print(table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
