# MVP 구현 안내 (B 예후 다이어리 + C 견적 검증 채팅)

> 오너 결정 (2026-12-29): MVP 는 **예후 다이어리**와 **견적 검증 채팅** 두 기능만 만듭니다.
> 장기 기억 탭, 캘린더, 마이페이지, AICC 는 범위 밖입니다 (아래 "범위 밖" 참고).
> API 의 기준은 [api/openapi.yaml](api/openapi.yaml) 입니다. 이 문서는 "어떻게, 왜 그렇게 만들었나"를 설명합니다.

## 1. 한눈에 보기

| 기능 | API | 화면 |
| --- | --- | --- |
| 로그인 상태 | `GET /api/v1/auth/me` (게스트 허용) | 헤더 (상담 / 다이어리 탭, 게스트 표시) |
| 동의 기록 | `GET/POST /api/v1/users/me/consents` (게스트 허용) | 첫 얼굴 사진 전 별도 동의 화면 |
| 다이어리 목록 5-1 | `GET /api/v1/diaries?status=ALL\|IN_RECOVERY\|SETTLED` | `/diary` 전체 · 회복중 · 정산완료 칩 |
| 다이어리 생성 5-2 | `POST /api/v1/diaries` (직접 입력 또는 `draft_report_id`) | `/diary/new` |
| 다이어리 상세 5-3 | `GET /api/v1/diaries/{id}` | `/diary/{id}` 전/후 슬라이더 + 체크포인트 |
| 경과 사진 5-4 | `POST /api/v1/diaries/{id}/checkups` (multipart) | `/diary/{id}/checkup/{0\|1\|4\|28}` 고스트 카메라 / 앨범 |
| D+28 정산 5-5 | `POST /api/v1/diaries/{id}/settle` | 상세 화면 아래 정산 폼 → 영수증 카드 |
| 견적서 첨부 4-1 | `POST /api/v1/chat/attachments` (게스트 허용) | 채팅 입력창의 클립 버튼 |
| 견적 채팅 4-2 | `POST /api/v1/chat/stream` (SSE, 게스트 허용) | `/` 상담 화면 (상태 줄, 역질문 칩, 리포트 카드) |
| 채팅 다시 보기 | `GET /api/v1/chat/sessions`, `GET /api/v1/chat/sessions/{id}/messages` | 새로고침·로그인 전환 후 지난 대화 복원 |
| 리포트 다시 보기 | `GET /api/v1/quote-reports/{id}` | 복원한 대화의 리포트 카드 |

`/health` 는 그대로 있고, 예전 `/me` 는 `/api/v1/auth/me` 로 옮겼습니다 (응답 모양도 openapi 의 `Me`).

## 2. 서버 구조와 이유

```
backend/app/
├── main.py          FastAPI 앱, CORS, 라우터 연결 (/api/v1)
├── errors.py        공통 오류 형식 + request_id
├── auth.py          JWT 검증, CurrentUser, 게스트 차단(member_user)
├── supa.py          Supabase DB(PostgREST) / Storage 호출 (httpx)
├── images.py        업로드 검사 + EXIF 제거 + webp 변환
├── ratelimit.py     DB 행 개수로 세는 요청 한도
├── catalog.py       시술 카탈로그 매핑 (procedure_catalog / principles / cooltime_rules)
├── ai/provider.py   AI 인터페이스 + MockProvider
├── ai/quote_mock.py  견적 채팅 mock 두뇌 (슬롯 뽑기, 층 분포, 기억·쿨타임·일정 대조)
├── ai/guardrail.py  의료법 가드레일 (금지 질문 감지, 출력 문장 필터, 면책 문구)
└── routers/         me.py (auth/me, 동의), diaries.py, chat.py
```

### 2-1. DB 는 "사용자 토큰"으로 부른다 (RLS 적용)
- 백엔드는 브라우저가 보낸 Supabase access token 을 그대로 들고 PostgREST 를 부릅니다.
  그래서 DB 의 RLS 정책(`auth.uid() = user_id`, 게스트 차단)이 **그대로** 적용됩니다.
- **왜**: 서버 키(service role)로 모든 걸 하면 코드에서 `user_id` 조건을 한 번만 빠뜨려도 남의 데이터가 나갑니다.
  사용자 토큰을 쓰면 코드에 실수가 있어도 DB 가 막아 줍니다 (decisions.md D-6).
- **서버 키(`SUPABASE_SECRET_KEY`)를 쓰는 곳은 세 군데뿐**입니다. 모두 마이그레이션에서 "사용자 쓰기 정책이 없는" 곳입니다.
  1. Storage 업로드 (`face-photos/{user_id}/...`) - EXIF 제거·용량 검사를 서버가 해야 해서 사용자 업로드 정책을 열지 않았습니다.
  2. `vision_verdicts` 저장 - AI 결과를 사용자가 고칠 수 없어야 합니다.
  3. `skin_preferences.personal_recovery_factor` 갱신 - 사용자에게 이 컬럼 update 권한이 없습니다.
- 서명 URL(10분)은 사용자 토큰으로 만듭니다. Storage 정책이 "첫 폴더 = 내 id" 일 때만 서명해 주므로 남의 사진은 서명되지 않습니다.

### 2-2. 공통 오류 형식
모든 오류는 `{"error": {"code", "message", "field", "timestamp", "request_id"}}` 입니다.
- `request_id` 는 응답 헤더 `X-Request-ID` 에도 있습니다. 사용자가 오류를 알려 주면 서버 로그에서 같은 요청을 찾습니다.
- FastAPI 기본 422(입력 오류)는 `400 INVALID_PARAMETER` 로 바꿉니다 (D-12). 422 는 `IMAGE_QUALITY_TOO_LOW` 전용입니다.
- 토큰 만료는 `401 TOKEN_EXPIRED`, 나머지 토큰 문제는 `401 UNAUTHORIZED`.

### 2-3. 게스트 차단과 동의
- 게스트 = Supabase 익명 로그인. 토큰의 `is_anonymous: true` 면 다이어리 API 는 `403 GUEST_ACCESS_DENIED`.
  DB 에도 restrictive 정책이 있어 이중으로 막힙니다.
- 얼굴 사진 업로드는 `FACE_PHOTO` 와 `SENSITIVE_HEALTH` 의 **가장 최근 기록이 둘 다 동의**여야 합니다. 아니면 `403 CONSENT_REQUIRED`.
  동의 기록은 고치지 않고 쌓기만 하므로, 철회하면(`granted: false` 추가) 바로 다시 막힙니다.

### 2-4. 경과 사진 (5-4) 처리 순서
1. 동의 → 다이어리 존재(남의 것이면 404) → 정산 여부(409 `DIARY_ALREADY_SETTLED`) → 한도(30장/시간, 429 + `Retry-After`)
2. 파일 검사: 형식(415), 크기 10MB(413), Pillow 로 실제로 열어 보기(가짜 확장자 415), 너무 작으면 422
3. EXIF 제거 + webp 변환 → 서버 키로 `face-photos/{user_id}/{diary_id}/{checkup_id}.webp` 업로드
4. `diary_checkups` 저장(사용자 토큰) → mock 판독(`model_version: mock-v0`) → `vision_verdicts` 저장(서버 키)
- **왜 한도를 DB 로 세나**: Vercel 서버리스는 요청마다 다른 인스턴스일 수 있어 메모리 카운터가 공유되지 않습니다. 이미 행이 남는 테이블을 세면 Redis 없이 정확합니다.

### 2-5. D+28 정산 (5-5) 계산
- 월 비용 = 총 결제액 ÷ 기대 유지 개월 (반올림, 결제액 없으면 `null`)
- 샷당 단가 = 모든 시술에 샷 수가 있으면 총 결제액 ÷ 총 샷 수, 아니면 "샷 수와 가격이 둘 다 있는 시술" 의 가격 합 ÷ 샷 수 합
- 효율 한 줄 = 같은 원리(예: HIFU)의 지난 정산 다이어리와 월 비용 비교 ("지난 슈링크 대비 월 비용 25% 낮음")
- 개인 회복 계수 = 평균(실제 다운타임 ÷ 그 원리의 평균 다운타임), 0.3~3.0
- 같은 내용을 `memory_histories`(source=DIARY) 에 1건 만듭니다(다이어리당 1건, upsert). 두 번 누르면 409.

### 2-6. AI 는 인터페이스 뒤의 mock
- `app/ai/provider.py` 의 `AIProvider` 만 라우터가 압니다. 지금은 `MockProvider` 가 같은 입력에 항상 같은 답을 냅니다.
- 실제 공급자가 정해지면 같은 메서드를 가진 클래스를 만들고 `get_provider()` 가 그것을 돌려주게 바꾸면 됩니다.
- 판독 문구는 "기록" 과 "일반 관리 수칙" 만 말합니다 (진단·처방·효과 보장 표현 금지, review.md R-2).

### 2-7. 견적 채팅 (4-2) 한 턴
SSE 이벤트 순서: `session_init` → `agent_status`* → (`slot_elicitation` 으로 끝나거나) `ui_quote_report` → `message_delta`* → `done`.
실패하면 `error` 이벤트로 끝납니다 (스트림이 시작된 뒤에는 HTTP 상태를 바꿀 수 없어서).
1. **역질문(슬롯 채우기)**: 시술 항목 → 병원 이름(건너뛰기 가능) → 견적가(건너뛰기 가능) → 시술 예정일 순서로 빠진 것을 묻습니다.
   한 문장에 다 있으면("강남 A의원 울쎄라 300샷 + 쥬베룩 2바이알 180만원") 바로 리포트로 갑니다.
   지금까지 모은 값은 ASSISTANT 메시지의 `metadata.slots` 에 저장해서 다음 턴이 이어받습니다.
2. **리포트**는 DB 의 실제 참조 데이터로 만듭니다.
   - 층 분포: `procedure_catalog` → `procedure_principles.skin_layer`, `typical_depth_mm`. 같은 원리가 둘 이상이면 `has_redundant_overlap`.
   - 장기 기억 경고: 회원의 `memory_histories` 중 같은 원리. 쿨타임: `cooltime_rules` 와 지난 시술일(이력 + 회복 중 다이어리).
   - 다운타임 충돌: 회원의 `schedules` 와 원리별 최대 다운타임 × 개인 회복 계수 (+ 중요 일정은 2일 버퍼, D-7).
   - **가격 비교 없음**: `price_analysis.verdict = UNKNOWN`, `regional_avg_sum = null`. 화면은 견적가만 보여 줍니다.
   - **병원 환경 태그 없음**: `clinic_env.tags = []` (4-3 크롤링 미구현).
   - 게스트는 장기 기억/일정이 없어서 경고가 빈 배열이고, "로그인하면 비교해 드려요" 안내가 붙습니다.
3. **견적서 OCR mock**: 실제 글자 인식 없이, 사진마다 정해진 예시 견적서 3개 중 하나를 "읽은" 것으로 합니다 (`mock-ocr-v0`). 결과는 `chat_attachments.ocr_result` 에 저장합니다.
4. **가드레일**: 진단·처방·약·병원 추천·"염증인가요?" 같은 질문은 리포트 대신 안내 문구로 답합니다. 내보내는 문장도 금지 표현 필터를 한 번 더 거치고, 리포트에는 항상 면책 문구(`disclaimer`)가 들어갑니다.
5. **한도**: 게스트 20턴/일, 회원 100턴/일 (USER 메시지 수). 첨부는 게스트 10장/시간, 회원 30장/시간.
6. **리포트 → 다이어리**: 리포트를 저장할 때 시술 항목(이름·용량·샷 수·가격)을 `payload._meta` 에 함께 넣어 두고(응답에서는 뺌),
   `POST /diaries {draft_report_id}` 가 그걸로 다이어리를 만듭니다. 결제액을 안 보내면 견적가를 씁니다.

## 3. 화면 구조와 이유

- **라우터**: 화면이 몇 개뿐이라 라이브러리 없이 `src/lib/router.ts` (history API) 로 만들었습니다. Vercel rewrite 덕분에 `/diary/...` 새로고침도 됩니다.
- **게스트**: 첫 화면 로그인 창을 닫으면 `signInAnonymously()` 로 익명 로그인합니다. 새로고침해도 같은 게스트로 이어집니다.
- **게스트 → 회원**: 카카오/구글은 `linkIdentity` (같은 user id 유지 → 게스트 때 채팅이 그대로 내 것).
  실패하면(manual linking 꺼짐) `signInWithOAuth` 로 일반 로그인. "이미 다른 계정에 연결됨(identity_already_exists)" 으로 돌아오면 그 계정으로 로그인합니다.
  이메일은 `updateUser({ email })`, 이미 가입된 이메일이면 로그인 메일.
  연결 직후 토큰에 `is_anonymous: true` 가 남아 있으면 `refreshSession()` 을 부릅니다 (안 부르면 서버가 403).
- **사진 줄이기**: 올리기 전에 브라우저에서 긴 변 1600px JPEG 로 줄입니다.
  **이유: Vercel 서버 함수는 요청 본문이 4.5MB 를 넘으면 받지 못합니다** (서버의 10MB 한도보다 먼저 걸림).
- **고스트 카메라**: `getUserMedia` 로 전면 카메라를 열고 D-0 사진을 흐리게(투명도 조절 가능) 겹칩니다.
  **MVP 는 얼굴 랜드마크(MediaPipe 등)를 쓰지 않습니다.** `alignment_meta.landmark_match_score` 는 자리표시값입니다
  (카메라+고스트 0.9, 카메라만 0.7, 앨범 0.6, `yaw_diff_deg` 0). 계산식은 `src/diary/alignment.ts` 한 곳에 있습니다.
- **전/후 슬라이더**: 아무 두 체크포인트나 골라 겹치고 손잡이를 끌어 비교합니다. 손잡이는 `<input type="range">` 라 키보드로도 움직입니다.
- **동의 화면**: 민감정보, 얼굴 사진을 **각각** 체크해야 진행됩니다. 국외 이전 안내는 자리표시 문구입니다 (지금은 mock 이라 해외로 나가지 않음).
- **채팅 스트림 읽기**: 브라우저 `EventSource` 는 POST 와 Authorization 헤더를 못 써서, `fetch` + `ReadableStream` 으로 직접 읽습니다 (`src/lib/sse.ts`).
- **채팅 복원**: 세션 id 를 `sessionStorage` 에 두고, 새로고침하거나 카카오/구글 연결로 다녀오면 `GET .../messages` 로 다시 그립니다.
  `linkIdentity` 는 user id 가 그대로라서, 게스트 때 대화가 로그인 후에도 그대로 보입니다.
- **"이 견적으로 예후 다이어리 시작하기"**: 게스트면 로그인 창(이유 문구 포함), 회원이면 시술일·실제 결제액만 확인하고 다이어리를 만든 뒤 상세로 이동합니다.

## 4. 테스트

| 종류 | 위치 | 내용 |
| --- | --- | --- |
| pytest | `backend/tests/` | 인증·만료, 게스트 차단, 남의 다이어리 404(RLS), 동의 필요, 429, 413/415/422, EXIF 제거, 정산 계산, SSE 이벤트 순서, 역질문 5턴, 기억·쿨타임·일정 대조, 가드레일, 첨부 OCR |
| 가짜 Supabase | `backend/tests/fakes.py` | 메모리 DB 가 **마이그레이션의 RLS 정책을 흉내** 냅니다. 사용자 토큰으로 서버 전용 테이블에 쓰면 테스트가 실패합니다 |
| Vitest | `frontend/src/**/*.test.tsx` | 목록 필터, 슬라이더, 정산 폼, 동의 화면, 업로드·429, 익명 로그인/linkIdentity, SSE 파서, 채팅 스트리밍·칩·오류·복원, 리포트 카드 |
| Playwright | `frontend/e2e/` | 백엔드를 가로챈(mock) 화면 흐름 + `docs/screenshots/` 캡처 (데스크톱 + 모바일) |

## 5. 오너가 할 일

### Vercel 환경 변수 (백엔드 `afterderma-api`)
| 이름 | 값 | 비밀 |
| --- | --- | --- |
| `SUPABASE_PUBLISHABLE_KEY` | `sb_publishable_...` (프론트와 같은 값) | 아니요 |
| `SUPABASE_SECRET_KEY` | `sb_secret_...` 또는 Legacy `service_role` | 🔒 예 (Sensitive 로) |

프론트(`afterderma`)는 새 환경 변수가 없습니다. 넣은 뒤에는 **Redeploy** 해야 적용됩니다.
넣은 값이 맞는지는 `https://afterderma-api.vercel.app/health/supabase` 로 확인합니다 (`"status": "ok"` 면 정상, `invalid` 면 값이 틀림, `missing` 이면 비어 있음. 키 값은 보여 주지 않음).

### Supabase 대시보드 스위치
1. **Authentication > Sign In / Providers 의 Anonymous sign-ins(익명 로그인)** 켜기 - 게스트 둘러보기(익명 로그인)에 필요.
   꺼져 있으면 창을 닫아도 "게스트 둘러보기가 아직 열려 있지 않아요" 안내가 나옵니다.
   IP 당 시간당 30회 기본 한도가 있고, 남용 방지로 CAPTCHA(Turnstile) 를 권장합니다 (Supabase 문서).
2. **Authentication > Sign In / Providers 의 Manual linking(수동 연결, beta)** 켜기 (화면 문구는 "Enable manual linking" / "Allow manual linking") - 게스트가 카카오/구글로 전환할 때 `linkIdentity` 에 필요.
   꺼져 있으면 일반 로그인으로 넘어가서, 게스트 때 채팅이 새 계정으로 옮겨지지 않습니다. 이메일 전환에는 필요 없습니다.

### 새 마이그레이션
- PR A(다이어리), PR B(채팅) 모두 **새 마이그레이션이 없습니다.** 이미 적용된 `20261229000000_init.sql` 의 테이블·정책·버킷만 씁니다.

## 6. 알려진 한계 (MVP)
- PostgREST 는 여러 테이블을 한 트랜잭션으로 묶지 못합니다. 다이어리 생성 중간에 실패하면 만든 다이어리를 지워(cascade) 되돌립니다.
- 목록 `next_cursor` 는 offset 방식입니다 (수십 건 규모라 충분, 바꿔도 프론트 영향 없음).
- 정산은 D+28 이전에도 할 수 있습니다 (화면에 "D+28 이후 권장" 안내, 되돌리기 없음 - review.md Q-8 기본값).
- 게스트가 "이미 가입된" 카카오/구글 계정으로 로그인하면 게스트 때 채팅은 옮겨지지 않습니다 (`POST /auth/merge-guest` 는 MVP 범위 밖).
- 채팅 mock 은 문장 규칙으로 슬롯을 뽑아서, 카탈로그(13개 시술)에 없는 시술명은 알아듣지 못합니다. LLM 공급자를 붙이면 `AIProvider.chat_turn` 만 바꾸면 됩니다.
- mock 은 응답이 금방 끝나서 15초 keep-alive 주석은 보내지 않습니다. 실제 LLM 을 붙일 때 추가합니다.
- Vercel Python 함수가 응답을 모아서 보내면 글자가 한 번에 나타날 수 있습니다(동작은 같음). 시험 배포에서 확인이 필요합니다.

## 7. 범위 밖 (이번에 만들지 않음)
장기 기억 탭(2-x), 캘린더(3-x), 마이페이지(6-1~6-6), 알림 목록, AICC(7-x), 병원 리뷰 수집/환경 태그(4-3), 지역 평균 시세 비교.
