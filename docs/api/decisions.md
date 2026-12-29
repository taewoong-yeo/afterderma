# 설계 결정 기록

상태 표시
- **결정됨**: 오너가 확인한 결정. 바꾸려면 이 문서와 openapi.yaml, 마이그레이션을 같이 고칩니다.
- **결정 대기**: 설계자가 기본값으로 정해 둔 것. 오너가 다르게 정하면 바꿉니다. 바꾸기 쉬운 순서로 적었습니다.

## 결정됨 (2026-12-29 오너 확인)

### D-1. 로그인은 Supabase Auth 그대로, 게스트는 "익명 로그인"
- 명세의 `POST /auth/guest`(우리 서버가 24시간 게스트 JWT 발급) 대신, 프론트가 `supabase.auth.signInAnonymously()` 를 부릅니다.
- 게스트 토큰에는 `is_anonymous: true` 가 들어 있습니다. 백엔드는 이 값으로 GUEST 를 판별하고,
  채팅(`/chat/*`, `/quote-reports/*`)과 `/auth/me`, 동의 기록 외에는 `403 GUEST_ACCESS_DENIED` 를 돌려줍니다.
- DB 에서도 RLS restrictive 정책으로 한 번 더 막습니다 (백엔드 버그가 있어도 게스트가 회원 데이터를 못 씀).
- **왜**: 로그인(카카오·구글·이메일)이 이미 Supabase 로 동작합니다. 게스트용 토큰을 우리 서버가 따로 만들면
  백엔드가 두 종류의 JWT 를 검증해야 하고, 로그인할 때 두 사용자를 수동으로 합쳐야 합니다.
- **준비할 것** (Supabase 대시보드):
  - Authentication > Sign In / Providers > **Allow anonymous sign-ins** 켜기
  - 익명 로그인은 IP 당 시간당 30회 제한이 기본입니다. 남용 방지로 **CAPTCHA(Cloudflare Turnstile)** 를 켜는 것을 권장합니다.

### D-2. 게스트 채팅은 서버에 저장하고, 로그인하면 자동으로 회원 것이 됨
- 회원 전환은 `supabase.auth.linkIdentity({ provider: 'kakao' | 'google' })` 로 합니다.
  **user id 가 바뀌지 않으므로** 게스트 때 만든 채팅·견적 리포트가 아무 작업 없이 회원 데이터가 됩니다.
- 전환 직후 프론트는 `refreshSession()` 을 불러야 합니다. 예전 토큰에는 아직 `is_anonymous: true` 가 남아 있습니다.
- **준비할 것**: Authentication > Sign In / Providers > **Enable manual linking** 켜기 (현재 beta 표시).
- **예외 - 이미 가입된 계정으로 로그인하는 경우**: 그 카카오/구글 계정이 이미 다른 회원에 연결돼 있으면 `linkIdentity` 가 실패합니다.
  이때만 `POST /auth/merge-guest` 를 씁니다 (openapi.yaml 설명 참고). 게스트 토큰으로 "그 게스트 본인" 임을 증명받고 채팅/리포트를 옮깁니다.
- **트레이드오프**
  | | linkIdentity (기본) | merge-guest (예외) |
  | --- | --- | --- |
  | 서버 작업 | 없음 | 4개 테이블 user_id 변경 + Storage 파일 이동 + 게스트 삭제 |
  | 실패 가능성 | 거의 없음 | 게스트 토큰 만료(기본 1시간) 전에 불러야 함 |
  | 충돌 | 없음 | 없음 (채팅/리포트는 합치기만 하면 되고 겹치는 데이터가 없음) |
- 게스트는 로그아웃하거나 브라우저 데이터를 지우거나 다른 기기로 가면 그 익명 계정에 다시 들어갈 수 없습니다 (Supabase 익명 로그인의 성질).
  그래서 게스트 데이터는 오래 보관할 이유가 없습니다 → D-8.

### D-3. 이메일 로그인 유지 (세 번째 방법)
- 로그인 링크 방식 그대로. 게스트가 이메일로 전환할 때는 `supabase.auth.updateUser({ email })` → 확인 메일 클릭 → 같은 id 로 회원 전환.
  (`signUp()` 을 부르면 새 사용자가 생겨 병합이 안 되므로 쓰지 않습니다.)

### D-4. 데이터 기능은 실제 DB, AI 기능은 구현 초기에 mock 응답
이번 PR 은 **설계만** 합니다. 구현을 시작할 때 아래처럼 나눕니다.

| 구분 | API | 구현 초기 동작 |
| --- | --- | --- |
| 실제 DB CRUD | Memory(2-x), Calendar(3-x), Diary 생성·조회·정산(5-1,5-2,5-3,5-5), MyPage(6-x), 동의, 알림 | 처음부터 진짜로 저장/조회 |
| AI 가 필요한 것 | 채팅 스트림(4-2), 병원 태그 추출(4-3), Vision 판독(5-4), AICC 분류(7-1, 7-2) | openapi.yaml 의 예시와 **같은 모양의 고정 응답** |

mock 을 만드는 방법 (구현 때 지킬 규칙)
- AI 부분은 인터페이스 하나 뒤에 숨깁니다. 예: `QuoteAnalyzer.analyze(...)`, `VisionJudge.judge(...)`, `ClinicEnvExtractor.extract(...)`, `TriageClassifier.classify(...)`.
  처음에는 `Mock...` 구현을, 공급자가 정해지면 `Llm...` 구현을 끼웁니다. 라우터 코드는 바뀌지 않습니다.
- mock 도 **저장은 진짜로** 합니다 (채팅 메시지, 리포트, 사진, 판독 행). 그래야 화면 흐름 전체를 지금 시험할 수 있습니다.
- mock 결과에는 표시를 남깁니다: `vision_verdicts.model_version = 'mock-v0'`, AICC 는 실제 발송 없이 로그만.
- AICC 분류 mock 은 "위험 단어 목록 일치" 로 합니다. 위험 쪽으로 틀리는 편(에스컬레이션)이 안전합니다.
- 채팅 mock 은 SSE 이벤트를 실제 순서대로(`session_init` → `agent_status` → `ui_quote_report` → `message_delta` → `done`) 흘려보내 프론트가 스트리밍 UI 를 그대로 만들 수 있게 합니다.

### D-17. MVP 범위 (2026-12-29 오너 확인)
- MVP 는 **B 예후 다이어리**와 **C 견적 검증 채팅** 두 기능만. 장기 기억 탭·캘린더·마이페이지·AICC 는 범위 밖.
- AI 는 우선 **mock** (`backend/app/ai/provider.py` 의 `AIProvider` 인터페이스 뒤). mock 결과도 openapi 모양 그대로, 같은 입력엔 같은 결과.
  mock 이라도 DB 의 시술 카탈로그·원리·쿨타임 규칙과 사용자의 실제 이력을 써서 그럴듯하게 만든다.
- **가격 비교 제거**: 지역 평균 시세가 없으므로 `price_analysis.verdict = UNKNOWN`, 화면에는 견적가만 보여 주고 "평균 대비" 는 쓰지 않는다.
- **병원 리뷰 수집 / 환경 태그 제거**: 4-3 은 구현하지 않고 `clinic_env.tags` 는 빈 배열.
- 자세한 구현 설명: [../mvp.md](../mvp.md)

## 결정 대기 (설계자 기본값)

| # | 항목 | 기본값 | 다른 선택지 |
| --- | --- | --- | --- |
| D-5 | API 의 ID 형식 | **UUID 그대로** (`7c9e6679-...`) | 응답에서만 `diary_` 같은 접두어 붙이기 (DB 는 uuid 유지, 변환 코드 필요) |
| D-6 | 백엔드 → DB 접속 방식 | 사용자 요청은 **사용자 토큰으로 접속해 RLS 적용**, AI 결과 저장·웹훅·배치만 service_role | 전부 service_role + 코드에서 `user_id` 필터 (간단하지만 실수 한 번이 유출) |
| D-7 | 일정 충돌 버퍼 | HIGH = 회복 종료일 + 2일, NORMAL = + 0일 | 시술 원리별 버퍼, 사용자 설정 |
| D-8 | 게스트 데이터 보관 | **만든 지 24시간** 지나면 배치가 삭제 | 7일 / 마지막 활동 기준 |
| D-9 | AICC 웹훅 인증 | **HMAC-SHA256 서명 + 타임스탬프** (`X-Webhook-Signature`, `X-Webhook-Timestamp`) | 명세대로 공유 비밀값 헤더(`X-Webhook-Secret`) - 업체가 서명을 지원하지 않을 때만 |
| D-10 | `/clinics/env-extract` 공개 여부 | **서버 내부용** (`X-Service-Secret`) - 채팅이 내부 함수로 직접 호출 | 회원에게 공개 + 강한 rate limit |
| D-11 | 이메일 변경 | **6-2 에서 제외**, 프론트가 `updateUser({email})` (확인 메일 필수) | 백엔드가 Admin API 로 변경 (확인 메일 생략 = 계정 탈취 위험) |
| D-12 | 입력 검증 오류 코드 | **400 `INVALID_PARAMETER`** 로 통일 (FastAPI 기본 422 를 변환). 422 는 `IMAGE_QUALITY_TOO_LOW` 전용 | FastAPI 기본 422 그대로 |
| D-13 | 체크포인트 | D-0, D+1, D+4, D+28 고정 | 시술 원리별로 다르게 (예: 필러 D+14 추가) |
| D-14 | 6-5/6-6 의 DELETE + body | 명세대로 유지 (OpenAPI 3.1, fetch, FastAPI 모두 지원) | `POST /users/me/photos/purge`, `POST /users/me/withdraw` (일부 프록시가 DELETE body 를 버리는 문제 회피) |
| D-15 | 목록 페이지네이션 | `limit` + `cursor` (다음 페이지 토큰) | page 번호 (구현 쉬움, 데이터 추가 시 중복/누락 가능) |
| D-16 | 내보내기(6-4) PDF | 1차 범위 밖, `501 NOT_IMPLEMENTED` | 처음부터 구현 |
