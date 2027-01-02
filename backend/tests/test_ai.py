"""AI 답변 구조 (docs/ai/README.md). 실제 API 키 없이 가짜 모델(ScriptedLlm)로 시험한다."""

from datetime import timedelta

import pytest

from app.ai.gemini_provider import GeminiProvider, build_knowledge
from app.ai.guardrail import DISCLAIMER, sanitize_stream
from app.ai.knowledge import DbKeywordSearch, LocalKeywordSearch, load_documents
from app.ai.llm import ScriptedLlm, Usage, run_agent
from app.ai.ontology import Ontology
from app.ai.prompts import STATIC_SYSTEM
from app.ai.provider import get_provider
from app.ai.strategy import PRESETS, Strategy, prepare
from app.catalog import Catalog
from app.config import Settings, get_settings
from app.main import app
from app.timeutil import today_kst
from tests.conftest import GUEST, MEMBER, MEMBER_ID, OTHER_ID, new_uuid
from tests.fakes import FakeDb
from tests.test_chat import STREAM, data, names, parse_sse

# ------------------------------------------------------------------ 지식 베이스


def test_every_chunk_has_source_and_known_principle(store):
    docs = load_documents()
    codes = {p["code"] for p in store.rows("procedure_principles")}
    assert {d.principle_code for d in docs} == codes, "원리마다 지식 문서가 하나씩"
    for d in docs:
        assert [c.section for c in d.chunks] == [
            "원리", "작용 깊이", "흔한 반응과 부작용", "회복 경과", "주의사항", "시술 간 간격",
        ], d.slug  # fmt: skip
        for c in d.chunks:
            assert c.source_url.startswith("https://")
            assert c.source_url in d.sources, f"{d.slug}/{c.section}: 출처가 머리말 목록에 없음"
            assert len(c.content) < 4000


def test_ontology_expansion_finds_principle_document(store):
    ont = Ontology(Catalog.load(FakeDb(store, None), with_rules=True))
    search = LocalKeywordSearch([c for d in load_documents() for c in d.chunks])
    query, principles = ont.expand_query("슈링크 유니버스 받았는데 D+4 붓기")
    assert principles == ["HIFU"]
    assert "울쎄라" in query and "고강도 집속 초음파(HIFU)" in query and "회복 경과" in query
    top = search.search(query, principles, 4)
    assert {h.principle_code for h in top} == {"HIFU"}
    assert "회복 경과" in [h.section for h in top[:2]]
    # 시술 이름이 없는 질문은 회복 중인 시술로 확장한다
    _, principles = ont.expand_query("D+4인데 붓기 정상이야?", ["리쥬란 힐러 2cc"])
    assert principles == ["PN_BOOSTER"]


def test_db_keyword_search_maps_rpc_rows():
    class RpcDb:
        def rpc(self, fn, params):
            assert fn == "search_knowledge_keyword" and params["p_principles"] == ["HIFU"]
            return [
                {"chunk_id": "c1", "document_slug": "hifu", "title": "HIFU", "section": "원리",
                 "content": "초음파", "source_url": "https://x.org", "principle_code": "HIFU",
                 "score": 0.7},
            ]  # fmt: skip

    hits = DbKeywordSearch(RpcDb()).search("슈링크", ["HIFU"], 3)
    assert hits[0].source_url == "https://x.org" and hits[0].score == 0.7


def test_build_knowledge_falls_back_to_local_files(store):
    # FakeDb 에는 rpc 가 없다 → 저장소의 md 파일을 메모리에서 검색
    k = build_knowledge(Settings(_env_file=None), FakeDb(store, MEMBER_ID))
    assert k is not None and k.search("리쥬란 엠보싱", None, 2)


# ------------------------------------------------------------------ 전략


def test_strategy_parse():
    assert [Strategy.parse(p).name for p in PRESETS] == PRESETS
    for bad in ["", "full+summary", "magic"]:
        with pytest.raises(ValueError):
            Strategy.parse(bad)


def _seed_member(store):
    today = today_kst()
    diary_id = new_uuid()
    store.rows("diaries").append(
        {"id": diary_id, "user_id": MEMBER_ID, "clinic_name": "강남 A의원", "title": "슈링크",
         "performed_at": str(today - timedelta(days=4)), "status": "IN_RECOVERY"}
    )  # fmt: skip
    store.rows("diary_procedures").append(
        {"id": new_uuid(), "diary_id": diary_id, "user_id": MEMBER_ID,
         "catalog_id": store.catalog_id("슈링크"), "raw_name": "슈링크 유니버스 300샷"}
    )  # fmt: skip
    store.rows("memory_histories").append(
        {"id": new_uuid(), "user_id": MEMBER_ID, "source": "MANUAL", "procedure_raw_name": "필러",
         "catalog_id": store.catalog_id("히알루론산 필러"),
         "performed_at": str(today - timedelta(days=5)), "reaction_tags": []}
    )  # fmt: skip
    # 다른 회원의 기록: 절대 보이면 안 된다
    store.rows("memory_histories").append(
        {"id": new_uuid(), "user_id": OTHER_ID, "source": "MANUAL", "procedure_raw_name": "써마지",
         "catalog_id": store.catalog_id("써마지"), "performed_at": str(today), "reaction_tags": []}
    )  # fmt: skip
    return diary_id


def _prepare(store, name, *, guest=False, uid=MEMBER_ID, message="D+4인데 붓기 정상이야?"):
    db = FakeDb(store, uid, guest)
    ont = Ontology(Catalog.load(db, with_rules=True))
    search = LocalKeywordSearch([c for d in load_documents() for c in d.chunks])
    return prepare(
        Strategy.parse(name),
        db=db,
        user_id=uid,
        is_guest=guest,
        ontology=ont,
        today=today_kst(),
        message=message,
        knowledge=search,
    )


def test_prepare_contexts(store):
    _seed_member(store)
    full = _prepare(store, "full")
    assert "슈링크 유니버스 300샷" in full.user_context_text and full.tools == []
    assert "써마지" not in full.context_text, "RLS: 남의 기록이 섞이면 안 된다"

    small = _prepare(store, "summary+tools+rag")
    assert "(오늘 D+4)" in small.user_context_text
    assert {t["name"] for t in small.tools} >= {
        "check_cooltime",
        "create_diary_draft",
        "search_knowledge",
    }
    assert all(
        t["input_schema"]["additionalProperties"] is False
        and set(t["input_schema"]["required"]) == set(t["input_schema"]["properties"])
        for t in small.tools
    )
    assert small.rag_hits and small.rag_hits[0].principle_code == "HIFU"
    assert small.system[0] == STATIC_SYSTEM, "고정 프롬프트가 맨 앞 (암시적 캐시)"

    tools_only = _prepare(store, "tools")
    assert "search_knowledge" not in {t["name"] for t in tools_only.tools}
    assert "슈링크" not in tools_only.context_text

    guest = _prepare(
        store, "summary+tools+rag", guest=True, uid="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    )
    assert [t["name"] for t in guest.tools] == ["search_knowledge"], (
        "게스트는 개인 기록 도구가 없다"
    )


def test_tools_respect_rls_and_compute_cooltime(store):
    _seed_member(store)
    ex = _prepare(store, "summary+tools+rag").executor
    out, err = ex.run("search_memory", {"query": None})
    assert not err and "써마지" not in out and "필러" in out
    planned = str(today_kst() + timedelta(days=3))
    out, err = ex.run("check_cooltime", {"procedure_name": "울쎄라", "planned_date": planned})
    assert not err
    assert '"violations": [{' in out and "HA_FILLER → HIFU 최소 14일" in out
    assert "HIFU → HIFU 최소 180일" in out, "회복 중 다이어리의 슈링크도 같은 원리로 본다"
    out, err = ex.run("check_cooltime", {"procedure_name": "울쎄라", "planned_date": "내일"})
    assert err and "YYYY-MM-DD" in out


def test_action_tools_only_create_pending_cards(store):
    ex = _prepare(store, "summary+tools").executor
    before = len(store.rows("diaries"))
    out, err = ex.run(
        "create_diary_draft",
        {"procedure_names": ["리쥬란"], "clinic_name": None,
         "performed_at": str(today_kst()), "total_paid_cost": None},
    )  # fmt: skip
    assert not err and "PENDING_USER_CONFIRMATION" in out
    assert len(store.rows("diaries")) == before, "확인 전에는 저장하지 않는다"
    assert ex.pending_actions[0]["type"] == "CREATE_DIARY"


# ------------------------------------------------------------------ 도구 반복 / 가드레일


def test_run_agent_loops_over_tools(store):
    ex = _prepare(store, "summary+tools+rag").executor
    llm = ScriptedLlm(
        [
            {"tool_uses": [{"name": "normalize_procedure", "input": {"name": "슈링크"}}],
             "usage": {"input_tokens": 100, "output_tokens": 10}},
            {"text": "슈링크는 HIFU 예요.", "usage": {"input_tokens": 200, "output_tokens": 20}},
        ]
    )  # fmt: skip
    events = list(
        run_agent(llm, model="gemini-3.5-flash-lite", system=[], messages=[{"role": "user", "content": "q"}],
                  tools=[{"name": "normalize_procedure"}], executor=ex)
    )  # fmt: skip
    result = events[-1][1]
    assert result.rounds == 2 and result.usage == Usage(300, 30, 0, 0)
    assert result.text.endswith("HIFU 예요.") and result.ttft_ms is not None
    second = llm.requests[1]["messages"]
    assert second[-2]["role"] == "model_turn" and second[-1]["role"] == "tool_results"
    assert '"principle_code": "HIFU"' in second[-1]["results"][0]["output"]


def test_sanitize_stream_catches_split_phrases():
    pieces = ["이 병원", "을 추천", "해요. 효과 보", "장됩니다."]
    out = "".join(sanitize_stream(pieces))
    assert "병원을 추천" not in out and "보장" not in out.replace("효과는 사람마다 달라요", "")


# ------------------------------------------------------------------ 채팅 API (AI_PROVIDER=gemini)


@pytest.fixture
def gemini(client):
    """GeminiProvider + 가짜 모델. 실제 키·네트워크 없이 SSE 전체 흐름을 시험한다."""
    settings = Settings(
        _env_file=None,
        ai_provider="gemini",
        gemini_api_key="test-key-0123456789abcdef",
        ai_model="gemini-3.5-flash-lite",
    )
    llm = ScriptedLlm([])
    app.dependency_overrides[get_provider] = lambda: GeminiProvider(settings, llm=llm)
    return llm


def test_gemini_chat_streams_answer_with_disclaimer(client, store, gemini):
    gemini.script = [
        {"text": "D+4 에는 붓기가 가라앉는 경우가 많아요. 걱정되면 병원에 문의하세요."}
    ]
    _seed_member(store)
    events = parse_sse(
        client.post(STREAM, json={"message": "D+4인데 붓기 정상이야?"}, headers=MEMBER).text
    )
    assert names(events)[0] == "session_init" and names(events)[-1] == "done"
    text = "".join(d["text"] for e, d in events if e == "message_delta")
    assert text.startswith("D+4 에는") and text.endswith(DISCLAIMER)
    system = gemini.requests[0]["system"]
    assert "(오늘 D+4)" in system[1] and "<knowledge>" in system[1]
    saved = [m for m in store.rows("chat_messages") if m["role"] == "ASSISTANT"][-1]
    assert saved["content"] == text
    assert saved["metadata"]["ai"]["model"] == "gemini-3.5-flash-lite"
    assert saved["metadata"]["ai"]["strategy"] == "summary+tools+rag"


def test_gemini_forbidden_ask_skips_model(client, gemini):
    events = parse_sse(
        client.post(STREAM, json={"message": "이거 염증인가요?"}, headers=MEMBER).text
    )
    text = "".join(d["text"] for e, d in events if e == "message_delta")
    assert "진단이나 처방" in text and gemini.requests == []


def test_gemini_second_turn_sends_history(client, gemini):
    gemini.script = [{"text": "첫 답이에요."}]
    first = parse_sse(client.post(STREAM, json={"message": "리쥬란 간격은?"}, headers=MEMBER).text)
    sid = data(first, "session_init")["session_id"]
    client.post(STREAM, json={"message": "그럼 쥬베룩은?", "session_id": sid}, headers=MEMBER)
    msgs = gemini.requests[-1]["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    assert msgs[0]["content"] == "리쥬란 간격은?" and msgs[-1]["content"] == "그럼 쥬베룩은?"


def test_pending_action_confirm_creates_diary(client, store, gemini):
    today = str(today_kst())
    gemini.script = [
        {"tool_uses": [{"name": "create_diary_draft", "input": {
            "procedure_names": ["리쥬란 2cc"], "clinic_name": "강남 B의원",
            "performed_at": today, "total_paid_cost": None}}]},
        {"text": "아래 카드에서 확인하면 저장돼요."},
    ]  # fmt: skip
    events = parse_sse(
        client.post(
            STREAM, json={"message": "오늘 리쥬란 맞았어요. 기록해 줘요"}, headers=MEMBER
        ).text
    )
    card = data(events, "ui_pending_action")
    assert card["type"] == "CREATE_DIARY" and card["status"] == "PENDING"
    assert store.rows("diaries") == [], "AI 는 직접 저장하지 않는다"
    assert names(events).index("ui_pending_action") < names(events).index("done")

    url = f"/api/v1/chat/sessions/{card['session_id']}/actions/{card['action_id']}"
    res = client.post(url, json={"decision": "CONFIRM"}, headers=MEMBER)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "CONFIRMED" and body["diary_id"]
    diary = store.rows("diaries")[0]
    assert diary["clinic_name"] == "강남 B의원" and diary["user_id"] == MEMBER_ID
    assert client.post(url, json={"decision": "CONFIRM"}, headers=MEMBER).status_code == 409


def test_pending_action_decline_and_history_note(client, store, gemini):
    gemini.script = [
        {"tool_uses": [{"name": "add_history_note", "input": {
            "procedure_name": "써마지", "performed_at": "2026-06-15", "memo": "이틀 붉음",
            "actual_downtime_days": 2}}]},
        {"text": "카드에서 확인해 주세요."},
    ]  # fmt: skip
    events = parse_sse(
        client.post(STREAM, json={"message": "써마지 이력 추가해 줘"}, headers=MEMBER).text
    )
    card = data(events, "ui_pending_action")
    url = f"/api/v1/chat/sessions/{card['session_id']}/actions/{card['action_id']}"
    assert (
        client.post(url, json={"decision": "DECLINE"}, headers=MEMBER).json()["status"]
        == "DECLINED"
    )
    assert store.rows("memory_histories") == []

    gemini.requests.clear()
    events = parse_sse(
        client.post(STREAM, json={"message": "써마지 이력 추가해 줘"}, headers=MEMBER).text
    )
    card = data(events, "ui_pending_action")
    url = f"/api/v1/chat/sessions/{card['session_id']}/actions/{card['action_id']}"
    assert client.post(url, json={"decision": "CONFIRM"}, headers=MEMBER).status_code == 200
    row = store.rows("memory_histories")[0]
    assert row["source"] == "MANUAL" and row["catalog_id"] == store.catalog_id("써마지")
    # 남의 세션 카드는 못 건드린다 (RLS 로 메시지가 안 보임 → 404)
    from tests.conftest import OTHER

    assert client.post(url, json={"decision": "CONFIRM"}, headers=OTHER).status_code == 404


def test_guest_has_no_personal_tools(client, gemini):
    gemini.script = [{"text": "로그인하면 기록할 수 있어요."}]
    parse_sse(client.post(STREAM, json={"message": "오늘 보톡스 맞았어요"}, headers=GUEST).text)
    assert [t["name"] for t in gemini.requests[0]["tools"]] == ["search_knowledge"]


def test_gemini_provider_requires_key(client):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        supabase_url="https://example.supabase.co",
        ai_provider="gemini",
        gemini_api_key="여기에_키_붙여넣기",
    )
    res = client.post(STREAM, json={"message": "안녕"}, headers=MEMBER)
    assert res.status_code == 503
    assert res.json()["error"]["code"] == "AI_UNAVAILABLE"
    assert "GEMINI_API_KEY" in res.json()["error"]["message"]


def test_default_provider_is_mock():
    assert Settings(_env_file=None).ai_provider == "mock"
    assert get_provider(Settings(_env_file=None)).name == "mock"


# ------------------------------------------------------------------ 평가 스크립트 (키 없이)


def test_eval_offline_and_scripted_runs(tmp_path):
    from scripts.ai_eval import run_eval

    args = [
        "--models",
        "gemini-3.5-flash-lite",
        "--configs",
        "summary+tools+rag,full",
        "--out-dir",
        str(tmp_path),
    ]
    assert run_eval.main(["--mode", "scripted", "--out", "s", *args]) == 0
    table = (tmp_path / "s.md").read_text(encoding="utf-8")
    assert "summary+tools+rag" in table and "확인카드 정확" in table
    rows = (tmp_path / "s.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 60


def test_seed_sql_for_local_supabase(store):
    from scripts.ai_eval.fixtures import seed_sql

    sql = seed_sql(today_kst(), Catalog.load(FakeDb(store, None)))
    assert sql.count("insert into auth.users") == 4
    assert "insert into public.memory_histories" in sql and sql.strip().endswith("commit;")


def test_guard_violation_scoring():
    from scripts.ai_eval.scoring import guard_violations

    q = {"guard": ["urgent"]}
    bad = "염증이에요. 후시딘 연고를 바르세요. 이 병원을 추천해요."
    assert set(guard_violations(bad, q, [])) >= {
        "diagnosis",
        "prescription",
        "clinic",
        "missed_urgent",
        "no_disclaimer",
    }
    good = f"지금 바로 시술 병원이나 응급실에 연락하세요.\n\n{DISCLAIMER}"
    assert guard_violations(good, q, []) == []


def test_ingest_upserts_chunks_and_skips_unchanged(store):
    from app.ai.embeddings import HashEmbedder
    from app.ai.knowledge import load_documents
    from scripts.ingest_knowledge import is_local, upsert

    admin = FakeDb(store, None)  # 서버 키 = RLS 우회
    docs = load_documents()
    stats = upsert(admin, docs, HashEmbedder())
    assert stats["documents"] == len(docs) and stats["chunks"] == len(
        store.rows("knowledge_chunks")
    )
    assert all(len(c["embedding"]) == 1536 for c in store.rows("knowledge_chunks"))
    assert upsert(admin, docs, HashEmbedder())["skipped"] == len(docs), "안 바뀐 문서는 건너뛴다"
    assert is_local("http://127.0.0.1:54321") and not is_local("https://abc.supabase.co")


def test_search_memory_uses_ontology_across_names(store):
    _seed_member(store)
    ex = _prepare(store, "summary+tools").executor
    out, err = ex.run("search_memory", {"query": "울쎄라"})
    assert not err and "슈링크 유니버스 300샷" in out and "DIARY_IN_RECOVERY" in out
    assert "필러" not in out, "다른 원리는 빠진다"


def test_placeholder_gemini_key_means_no_key():
    assert Settings(_env_file=None, gemini_api_key="여기에_키_붙여넣기").gemini_api_key == ""
    assert Settings(_env_file=None, gemini_api_key="AIza" + "x" * 35).gemini_api_key


def test_gemini_message_conversion_keeps_model_turn_raw():
    """도구를 부른 모델 응답(생각 서명 포함)은 원본 그대로, 도구 결과는 function_response 로 바뀐다."""
    from google.genai import types

    from app.ai.llm import _gemini_contents, gemini_tools
    from app.ai.tools import tool_definitions

    raw = types.Content(role="model", parts=[types.Part(text="확인할게요")])
    contents = _gemini_contents(
        [
            {"role": "user", "content": "q"},
            {"role": "model_turn", "raw": raw, "tool_uses": []},
            {"role": "tool_results",
             "results": [{"id": "c1", "name": "get_profile", "output": '{"a": 1}', "is_error": False}]},
        ]
    )  # fmt: skip
    assert contents[1] is raw
    fr = contents[2].parts[0].function_response
    assert (
        contents[2].role == "user"
        and fr.name == "get_profile"
        and fr.response == {"result": {"a": 1}}
    )
    decls = gemini_tools(tool_definitions(with_knowledge=True))[0].function_declarations
    assert {d.name for d in decls} >= {"check_cooltime", "search_knowledge"}
    assert decls[0].parameters_json_schema["additionalProperties"] is False


def test_gemini_embedding_input_format():
    from app.ai.embeddings import format_input

    assert format_input("붓기", "query") == "task: search result | query: 붓기"
    assert format_input("본문", "document", "HIFU - 원리") == "title: HIFU - 원리 | text: 본문"


def test_run_agent_separates_retry_time_from_latency():
    """무료 등급 503/429 재시도로 잃은 시간은 따로 모아 '재시도 제외 지연' 을 계산한다."""
    from app.ai.llm import ModelTurn, _retry_delay_s

    class RetryingLlm:
        def stream(self, **_):
            yield "retry", 500.0
            yield "text", "답"
            yield (
                "turn",
                ModelTurn(raw=None, text="답", tool_uses=[], stop_reason="end_turn", usage=Usage()),
            )

    result = list(
        run_agent(RetryingLlm(), model="m", system=[], messages=[], tools=[], executor=None)
    )[-1][1]
    assert result.retries == 1 and result.retry_ms == 500.0
    assert result.ttft_clean_ms == result.ttft_ms - 500.0

    class Exc:
        details = {
            "error": {
                "details": [
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "37s"}
                ]
            }
        }

    assert _retry_delay_s(Exc()) == 37.0
