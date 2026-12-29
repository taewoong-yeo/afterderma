# AfterDerma API 명세 v1

> v0(오너 작성, 2026-12-09 ~ 12-16)을 같은 구조로 다시 쓴 문서입니다. 내용은 [openapi.yaml](openapi.yaml)(기준 문서, `0.1.0-design`)과 똑같이 맞췄습니다.
> 원문: [spec-v0-original.md](spec-v0-original.md) · 바뀐 이유: **[spec-changes.md](spec-changes.md)** · 결정 기록: [decisions.md](decisions.md) · 위험과 질문: [review.md](review.md)

와이어프레임 & SB (Figma, 비공개): https://www.figma.com/design/xamev1eAsyNhJ4QZ3Obym5/Untitled?node-id=0-1&p=f&t=IaAEefI5BKigeO4o-0

> **v0 → v1 무엇이 바뀌었나**
>
> - **로그인 API 2개 삭제.** 게스트 토큰(1-1)과 소셜 로그인(1-2)은 Supabase Auth 가 처리하고, 우리 서버는 토큰 검증만 합니다 (A-1, A-2, B-3).
> - **게스트 → 회원 전환은 대부분 자동.** `linkIdentity` 는 user id 가 그대로라 병합할 것이 없고, 이미 가입된 계정으로 로그인한 예외만 `POST /auth/merge-guest` 를 씁니다 (A-3).
> - **모든 ID 는 UUID**, 사진·프로필 이미지는 비공개 버킷 + Supabase 10분 서명 URL (B-4, B-5).
> - **오류 코드 6개 → 18개**, 오류 본문에 `request_id` 추가. 채팅 SSE 에 `error` 이벤트, 역질문 칩 모양, 의료 면책 문구 `disclaimer` 추가 (B-10, B-11).
> - **서버 간 호출 보안.** AICC 웹훅은 HMAC 서명 + 타임스탬프, 해피콜 트리거와 병원 태그 추출은 `X-Service-Secret` 서버 내부용 (B-12).
> - **이메일 로그인 유지**, 프로필 수정(6-2)에서 이메일은 빠짐 (A-5, B-9).
> - **새로 제안한 API 9개** (일정 수정, 채팅 이어보기, 리포트 다시 보기, 동의, 알림 등). 전체 26 − 2 + 9 = **33개** (B-1, C).
> - **AI 가 필요한 API 5개는 구현 초기에 같은 모양의 고정 응답(mock)** (A-6).
>
> 각 항목이 **왜** 바뀌었는지는 [spec-changes.md](spec-changes.md) 에 있습니다.

**표시 읽는 법**

| 표시 | 뜻 |
|---|---|
| ✏️ 변경 (B-4) | v0 에서 바뀐 부분. 괄호 안은 [spec-changes.md](spec-changes.md) 의 항목 번호 (`D-n` 은 [decisions.md](decisions.md)) |
| 🆕 제안 (C) | v0 에 없던 API 나 필드. 새로 제안한 것 (spec-changes.md C) |
| 🗑️ 삭제 (A-1) | v0 에 있었지만 v1 에서 없어진 API |
| ✏️ 변경 (미기재) | openapi.yaml 에는 반영돼 있지만 spec-changes.md 에 항목이 없는 변경. 맨 아래 [부록](#부록-spec-changesmd-에-아직-없는-변경) 에 모아 둠 |
| 🤖 mock | AI 가 필요한 API. 구현 초기에는 같은 모양의 고정 응답 (A-6, openapi `x-ai-stub: true`) |

---

## 0. 공통 규격

- **Base URL** ✏️ 변경 (B-6)
  - 로컬: `http://localhost:8000/api/v1`
  - 운영: `https://api.afterderma.io/api/v1` (도메인 미확정, review.md Q-13)
- **날짜/시간**: 날짜는 `YYYY-MM-DD` (Asia/Seoul 기준 달력 날짜), 시각은 `+09:00` 오프셋이 붙은 ISO 8601 (`2026-12-15T22:00:00+09:00`).
- **ID**: 모든 ID 는 UUID 문자열 (`7c9e6679-7425-40de-944b-e07fc1f90ae7`). `usr_7721` 같은 접두어 ID 는 쓰지 않습니다. ✏️ 변경 (B-4)
- **인증 헤더** ✏️ 변경 (A-1, A-2, B-3, B-12)
  - 일반/게스트 API: `Authorization: Bearer {SUPABASE_ACCESS_TOKEN}`
    - 토큰은 **Supabase Auth 가 발급**합니다. 우리 API 는 토큰을 발급하지 않고, ES256 서명을 `{SUPABASE_URL}/auth/v1/.well-known/jwks.json` 공개키로 검증만 합니다 (`aud=authenticated`, `iss={SUPABASE_URL}/auth/v1`).
    - 게스트 = Supabase 익명 로그인 (`signInAnonymously`). 토큰의 `is_anonymous: true` 로 판별합니다.
    - 게스트는 표의 **(GUEST 허용)** API 만 쓸 수 있습니다: `/auth/me`, `/chat/*`, `/quote-reports/*`, `/users/me/consents`. 나머지는 `403 GUEST_ACCESS_DENIED`.
  - 크론/관리자 전용 (7-1, 4-3): `X-Service-Secret: {SERVICE_SECRET}` — 브라우저 코드에 절대 넣지 않음.
  - AICC 인바운드 웹훅 (7-2): `X-Webhook-Signature` + `X-Webhook-Timestamp` (HMAC-SHA256 서명, 7-2 상세 참고). v0 의 `X-Webhook-Secret` 고정값 헤더는 쓰지 않습니다 (D-9).
- **민감 이미지 보안** ✏️ 변경 (B-5)
  - 얼굴 경과 사진(D-0 ~ D+28), 견적서 첨부, 프로필 이미지 모두 Supabase Storage **비공개 버킷**에 저장.
  - 응답에는 `createSignedUrl(path, 600)` 로 만든 **10분 만료 서명 URL** 만 줍니다 (v0 의 "Presigned URL"). 공개 CDN 주소는 쓰지 않습니다.
  - 서명 URL 은 로그에 남기지 않습니다. 예시의 `https://{project}.supabase.co/storage/v1/object/sign/...` 는 모양만 보여 주는 값입니다.
- **민감정보 별도 동의** 🆕 제안 (C) — 건강 정보(`SENSITIVE_HEALTH`) 동의 없이 2-1 을, 얼굴 사진(`FACE_PHOTO`) 동의 없이 5-4 를 부르면 `403 CONSENT_REQUIRED` (review.md R-1).
- **목록 페이지네이션** ✏️ 변경 (D-15) — `limit` (1~50, 기본 20) + `cursor` (이전 응답의 `next_cursor`, 처음엔 비움). 다음 페이지가 없으면 `next_cursor: null`.
- **공통 에러 포맷** ✏️ 변경 (B-10: `request_id` 추가)

```json
{
  "error": {
    "code": "GUEST_ACCESS_DENIED",
    "message": "시술 이력 저장 및 예후 관리는 소셜 로그인 후 이용 가능합니다.",
    "field": null,
    "timestamp": "2026-12-15T22:00:00+09:00",
    "request_id": "8d2f1b9e"
  }
}
```

| 필드 | 설명 |
|---|---|
| code | 아래 표의 오류 코드 |
| message | 사용자에게 그대로 보여 줄 수 있는 한국어 문장 |
| field | 문제가 된 입력 필드 (없으면 `null`) |
| timestamp | 오류 발생 시각 |
| request_id | 서버 로그와 맞춰 보기 위한 id 🆕 (B-10) |

**에러 코드 (18개)** ✏️ 변경 (B-10: 6개 → 18개)

| HTTP | code | 조건 | |
|---|---|---|---|
| 400 | INVALID_PARAMETER | 필수 값 누락, 형식 오류, 허용 범위 초과. 입력 검증 오류는 모두 400 으로 통일 (D-12) | |
| 400 | GUEST_TOKEN_INVALID | 1-4 에 보낸 게스트 토큰이 게스트 토큰이 아니거나 만료됨 | 🆕 |
| 401 | UNAUTHORIZED | 토큰 없음 | 🆕 |
| 401 | TOKEN_EXPIRED | 만료되었거나 위조된 JWT | |
| 403 | GUEST_ACCESS_DENIED | 게스트 토큰으로 회원 전용 API 호출 | |
| 403 | CONSENT_REQUIRED | 필요한 별도 동의(`SENSITIVE_HEALTH`, `FACE_PHOTO`)가 없음 | 🆕 |
| 403 | FORBIDDEN | 서비스 비밀값 또는 웹훅 서명이 틀림 | 🆕 |
| 404 | RESOURCE_NOT_FOUND | 없거나 본인 소유가 아님 (남의 것인지 여부는 알려주지 않음) | |
| 409 | DIARY_ALREADY_SETTLED | 이미 정산된 다이어리에 다시 정산 등 | 🆕 |
| 409 | HISTORY_MANAGED_BY_DIARY | 다이어리에서 온 이력(`source: DIARY`)을 2-3 으로 삭제하려 함 | 🆕 |
| 413 | PAYLOAD_TOO_LARGE | 파일이 너무 큼 (첨부·경과 사진 10MB, 프로필 5MB) | 🆕 |
| 415 | UNSUPPORTED_MEDIA_TYPE | JPG/PNG/WEBP 가 아닌 파일 | 🆕 |
| 422 | IMAGE_QUALITY_TOO_LOW | 얼굴 랜드마크 식별 불가 (어둡거나 흔들림) | |
| 429 | RATE_LIMITED | 요청 한도 초과. `Retry-After` 헤더(초)를 함께 줌 | 🆕 |
| 500 | INTERNAL_ERROR | 서버 내부 오류 (openapi.yaml 에 응답 정의는 아직 없음) | 🆕 |
| 501 | NOT_IMPLEMENTED | 아직 구현 전 (6-4 `format=pdf`) | 🆕 |
| 502 | EXTERNAL_CRAWL_TIMEOUT | 병원 리뷰 수집 타임아웃 + 캐시도 없음 | |
| — | AI_UNAVAILABLE | AI 공급자 오류. 채팅 SSE `error` 이벤트의 `code` 로 사용 (HTTP 상태는 openapi.yaml 에 정의 없음) | 🆕 |

---

## 1. 전체 엔드포인트 요약표 (총 33개) ✏️ 변경 (B-1)

v0 표는 실제로 26개였습니다 ("22개" 는 이전 숫자). v1 = 26 − 2(삭제) + 9(제안) = **33개**.
🆕 API 의 번호(1-4, 3-5, 4-4 ~ 4-6, 6-7 ~ 6-10)는 이 문서에서 붙인 것이고, openapi.yaml 에는 `x-spec-id` 없이 `x-status: proposed` 로만 표시돼 있습니다.

| 도메인 | 번호 | Method | URI | 화면 매핑 및 역할 | 통신 포맷 |
|---|---|---|---|---|---|
| Auth | 1-1 | ~~POST~~ | ~~/auth/guest~~ | 🗑️ 삭제 (A-1) — 게스트는 프론트가 Supabase 익명 로그인(`signInAnonymously`)으로 시작 | — |
| Auth | 1-2 | ~~POST~~ | ~~/auth/oauth/{provider}~~ | 🗑️ 삭제 (A-2) — 카카오/구글/이메일 로그인과 토큰 발급·갱신은 Supabase Auth 가 처리 | — |
| Auth | 1-3 | GET | /auth/me | 초기 진입/새로고침: 권한(GUEST/MEMBER), 온보딩 여부, 홈 라운지(02/M03) 배너 **(GUEST 허용)** | JSON |
| Auth | 1-4 | POST | /auth/merge-guest | 🆕 제안 (C, A-3) 이미 가입된 계정으로 로그인해 user id 가 바뀐 경우에만 게스트 채팅·리포트 이전 | JSON |
| Memory | 2-1 | POST | /users/memories | 온보딩 문진(PC01/M01~02) + "+ 과거 경험 추가" 버튼(PC03/M03) 공용 등록 | JSON |
| Memory | 2-2 | GET | /users/memories | 장기 기억 탭(PC02/M04-A) 주의 원리·쿨타임·누적 이력 | JSON |
| Memory | 2-3 | DELETE | /users/memories/histories/{history_id} | 직접 추가한 과거 이력 1건 삭제 (주의 원리·쿨타임은 조회 때 계산) | JSON |
| Calendar | 3-1 | GET | /schedules | 월간 그리드(PC02/M04) 일정 + 다운타임 막대 + 촬영 마커 | JSON |
| Calendar | 3-2 | GET | /schedules/conflict-check | 일정 추가 팝업(PC09/M10) 충돌 실시간 미리보기 | JSON |
| Calendar | 3-3 | POST | /schedules | 중요 일정 저장 | JSON |
| Calendar | 3-4 | DELETE | /schedules/{schedule_id} | 일정 삭제 | JSON |
| Calendar | 3-5 | PATCH | /schedules/{schedule_id} | 🆕 제안 (C) 일정 수정 (일정 팝업 PC09/M10) | JSON |
| Agent Chat | 4-1 | POST | /chat/attachments | ✏️ 변경 (B-2) 견적서 사진 사전 업로드 **(GUEST 허용)** | Multipart |
| Agent Chat | 4-2 | POST | /chat/stream | ✏️ 변경 (B-2) 견적 검증 챗(01/03/M04) 멀티턴, 이미지, 역질문, 리포트 스트리밍 **(GUEST 허용)** 🤖 mock | SSE |
| Agent Chat | 4-3 | POST | /clinics/env-extract | ✏️ 변경 (B-12) **서버 내부용.** 병원 리뷰 수집 + 운영 환경 태그 추출 🤖 mock | JSON |
| Agent Chat | 4-4 | GET | /chat/sessions | 🆕 제안 (C) 내 채팅 목록 (새로고침 후 이어보기) **(GUEST 허용)** | JSON |
| Agent Chat | 4-5 | GET | /chat/sessions/{session_id}/messages | 🆕 제안 (C) 채팅 메시지 다시 불러오기 **(GUEST 허용)** | JSON |
| Agent Chat | 4-6 | GET | /quote-reports/{report_id} | 🆕 제안 (C) 견적 리포트 다시 보기 (홈 배너 "최근 검증 견적") **(GUEST 허용)** | JSON |
| Vision&Diary | 5-1 | GET | /diaries | 다이어리 목록(04/M05) 필터(전체/회복중/정산완료) + 칩 카운트 | JSON |
| Vision&Diary | 5-2 | POST | /diaries | 채팅 리포트 연동 또는 직접 입력으로 다이어리 생성 | JSON |
| Vision&Diary | 5-3 | GET | /diaries/{diary_id} | 예후 상세(05/M06) 전/후 슬라이더 + 일자별 Vision 판독 | JSON |
| Vision&Diary | 5-4 | POST | /diaries/{diary_id}/checkups | 고스트 카메라(07/M07) 정렬 메타 + 경과 사진 + Vision 판독 🤖 mock | Multipart |
| Vision&Diary | 5-5 | POST | /diaries/{diary_id}/settle | D+28 ROI 정산 + 장기 기억 반영 | JSON |
| MyPage | 6-1 | GET | /users/me/settings | 마이페이지(PC08/M09) 통합 조회 | JSON |
| MyPage | 6-2 | PATCH | /users/me/profile | 프로필 수정(PC10/M11) 닉네임·이미지만 ✏️ 변경 (B-9) | Multipart |
| MyPage | 6-3 | PATCH | /users/me/preferences | 피부 성향 + 알림 토글 | JSON |
| MyPage | 6-4 | GET | /users/me/export | 전체 텍스트 기록 내보내기 (json, pdf 는 501) | JSON/Binary |
| MyPage | 6-5 | DELETE | /users/me/photos | 얼굴 사진만 일괄 영구 파기 | JSON |
| MyPage | 6-6 | DELETE | /users/me | 회원 탈퇴 + 전 데이터 즉시 파기 | JSON |
| MyPage | 6-7 | GET | /users/me/consents | 🆕 제안 (C) 내 동의 현황 **(GUEST 허용)** | JSON |
| MyPage | 6-8 | POST | /users/me/consents | 🆕 제안 (C) 동의/철회 기록 (온보딩 문진 전, 첫 촬영 전) **(GUEST 허용)** | JSON |
| MyPage | 6-9 | GET | /notifications | 🆕 제안 (C) 알림 목록 (`unread_notification_count` 의 짝, 화면 미정) | JSON |
| MyPage | 6-10 | POST | /notifications/read | 🆕 제안 (C) 알림 읽음 처리 | JSON |
| AICC | 7-1 | POST | /aicc/outbound-trigger | D+1/D+3/D+7 해피콜 발송 트리거 (크론/관리자, `X-Service-Secret`) ✏️ 변경 (B-12) 🤖 mock | JSON |
| AICC | 7-2 | POST | /aicc/inbound-webhook | 환자 답장 Triage + 병원 에스컬레이션 (HMAC 서명) ✏️ 변경 (B-12) 🤖 mock | Webhook |

---

## 2. 도메인별 상세

예시 JSON 은 openapi.yaml 의 스키마와 필드 예시값으로 만든 것입니다 (1-3 은 openapi.yaml 예시 그대로). 같은 대상에는 문서 전체에서 같은 UUID 를 씁니다.

| 예시 UUID | 대상 |
|---|---|
| `7c9e6679-7425-40de-944b-e07fc1f90ae7` | 회원 태웅 (user_id) |
| `9b2f0c1e-1111-4a5b-9c3d-000000000009` | 게스트 (user_id) |
| `1b4e28ba-2fa1-11d2-883f-0016d3cca427` | 다이어리 "울쎄라 300샷 + 쥬베룩 볼륨" (diary_id) |
| `3f2504e0-4f89-41d3-9a0c-0305e82c3301` | 강남 A의원 견적 리포트 (report_id) |
| `6fa459ea-ee8a-3ca4-894e-db77e160355e` | 청담 B클리닉 견적 리포트 (report_id) |
| `16fd2706-8baf-433b-82eb-8c7fada847da` | 채팅 세션 (session_id) |
| `a3bb189e-8bf9-4888-9912-ace4e6543002` | 과거 이력 "슈링크" (history_id) |
| `c56a4180-65aa-42ec-a945-5fd21dec0538` | 일정 "친구 결혼식 참석" (schedule_id) |

### 1. Auth

#### ~~1-1 POST /auth/guest~~ 🗑️ 삭제 (A-1)
- **대체**: 프론트가 `supabase.auth.signInAnonymously()` 를 부릅니다. Supabase 가 회원과 같은 모양의 토큰을 주고, 토큰의 `is_anonymous: true` 로 게스트를 판별합니다.
- v0 의 `guest_session_id: "gsess_99102a"` 는 없어졌습니다 (B-4). 게스트 채팅·리포트·첨부는 익명 사용자 id 로 서버에 저장되고, 만든 지 24시간이 지나면 배치가 지웁니다 (A-4, D-8).

#### ~~1-2 POST /auth/oauth/{provider}~~ 🗑️ 삭제 (A-2)
- **대체**: 게스트였으면 `supabase.auth.linkIdentity({ provider: 'kakao' | 'google' })`, 처음부터 로그인이면 `signInWithOAuth`. 이메일은 로그인 링크 (A-5). 토큰 발급·갱신은 Supabase 가 합니다.
- `linkIdentity` 는 **user id 가 그대로**라 게스트 데이터가 자동으로 회원 것이 됩니다 (A-3). 전환 직후 `refreshSession()` 을 불러야 `is_anonymous` 가 풀립니다.
- v0 의 `guest_data_merged` 병합 기능은 예외 경우만 1-4 로 옮겼습니다.

#### 1-3 GET /auth/me (GUEST 허용)
**Method / URI**: `GET /auth/me`

**설명**: 첫 진입/새로고침 때 호출합니다. 회원 여부, 온보딩 여부, 홈 라운지(02/M03) 배너용 진행 중 다이어리 요약 + 최근 검증 견적 1건.
게스트면 `user_type: GUEST` 이고 개인화 필드는 `null` 입니다. ✏️ 변경 (A-1: 게스트도 같은 API 로 판별)

**Request**: 없음 (Bearer 토큰만)

**Response 200** — 회원 ✏️ 변경 (B-4: UUID, B-5: 프로필 이미지는 서명 URL 또는 null)
```json
{
  "user_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
  "user_type": "MEMBER",
  "nickname": "태웅",
  "profile_image_url": null,
  "is_onboarded": true,
  "unread_notification_count": 1,
  "active_diary_banner": {
    "diary_id": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
    "clinic_name": "강남 A의원",
    "title": "울쎄라 300샷 + 쥬베룩 볼륨",
    "day_offset": 4,
    "today_checkpoint_due": true,
    "checkpoint_label": "D+4 엠보싱 소실 확인 촬영일"
  },
  "recent_quote_summary": {
    "report_id": "6fa459ea-ee8a-3ca4-894e-db77e160355e",
    "clinic_name": "청담 B클리닉",
    "summary": "올리지오 + 리쥬란 · 평균 시세 적정"
  }
}
```

**Response 200** — 게스트 🆕 (A-1)
```json
{
  "user_id": "9b2f0c1e-1111-4a5b-9c3d-000000000009",
  "user_type": "GUEST",
  "nickname": null,
  "profile_image_url": null,
  "is_onboarded": false,
  "unread_notification_count": 0,
  "active_diary_banner": null,
  "recent_quote_summary": null
}
```

**오류**: 401

#### 1-4 POST /auth/merge-guest 🆕 제안 (C, A-3)
**Method / URI**: `POST /auth/merge-guest`

**설명**: **대부분은 부를 필요가 없습니다.** 게스트가 **이미 가입된** 카카오/구글 계정으로 로그인해서 user id 가 바뀐 경우에만 씁니다.
1. 프론트가 `linkIdentity` 를 시도 → "이미 다른 계정에 연결된 identity" 오류
2. 로그인 전환 **전에** 게스트 세션을 `refreshSession()` 해서 새 게스트 access token 을 보관
3. 기존 계정으로 로그인 → 이 API 를 회원 토큰으로 인증 + body 에 게스트 토큰을 넣어 호출
4. 서버가 게스트 토큰을 검증(서명, 만료, `is_anonymous=true`)해 "그 게스트 본인" 임을 확인한 뒤 채팅 세션/메시지/첨부/견적 리포트의 `user_id` 를 회원 id 로 바꾸고 게스트 사용자를 삭제

v0 처럼 게스트 id 만 받아서 옮기면 남의 데이터를 가져갈 수 있으므로, 반드시 게스트 **토큰**으로 증명받습니다.

**Request** (JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| guest_access_token | String | Y | 만료 전 (기본 1시간) | 게스트(익명) 세션의 access token |

**Response 200**
```json
{
  "merged_chat_session_count": 2,
  "merged_quote_report_count": 1,
  "guest_user_deleted": true
}
```

**오류**: 400 `GUEST_TOKEN_INVALID`, 401, 403 (게스트 토큰으로 호출)

---

### 2. Memory

#### 2-1 POST /users/memories (온보딩 + 과거 경험 추가 공용)
**Method / URI**: `POST /users/memories`

**설명**: 시술명(`procedure_raw_name`)을 표준 카탈로그(`procedure_catalog` 의 이름/별칭)에 매핑하고, 저장 후 다시 계산한 **장기 기억 전체**를 돌려줍니다. 온보딩 화면에서 처음 부르면 `is_onboarded` 가 true 가 됩니다.
매핑은 처음엔 문자열 일치로 하고, 실패하면 `catalog_name: null` 로 저장합니다 (LLM 매핑은 나중에).
건강 정보 별도 동의(`SENSITIVE_HEALTH`)가 없으면 `403 CONSENT_REQUIRED`. 🆕 (C, B-10)

**Request** (JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| skin_concerns | Array&lt;String&gt; | N | 최대 3개, 중복 불가, 각 `#` + 1~20자 | 피부 고민 (예 `["#탄력·처짐","#모공·결"]`) |
| pain_sensitivity | String | N | `LOW` \| `MEDIUM` \| `HIGH` | 통증 민감도 |
| past_histories | Array&lt;Object&gt; | Y | 0~20개 | "받아본 시술 없음" 이면 `[]` |
| └ procedure_raw_name | String | Y | 1~50자 | 사용자가 쓴 시술명 (예 "슈링크", "인모드 FX") |
| └ performed_at | String (date) | Y | YYYY-MM-DD, 오늘 또는 과거 | "3개월 전쯤" 칩은 프론트가 날짜로 바꿔서 보냄 |
| └ shot_or_volume | String | N | 최대 30자 | "300샷", "이중턱+심부볼" |
| └ cost | Integer | N | ≥ 0 | 비용 (원) |
| └ actual_downtime_days | Integer | N | 0~60 | 실제 다운타임 (개인 회복 계수 산출) |
| └ satisfaction_score | Integer | N | 1~5 | 만족도 |
| └ reaction_tags | Array&lt;String&gt; | N | 최대 10개, 각 `#` + 1~20자 | `["#볼패임느낌","#통증심함"]` |
| └ memo | String | N | 최대 300자 | 메모 |

**Response 201** ✏️ 변경 (B-4: `memory_profile_id` 삭제, B-7: `updated_recovery_factor` → `personal_recovery_factor`, B-8: `caused_by_history` 문자열 → `caused_by` 객체) · `histories` 포함 ✏️ 변경 (미기재)
```json
{
  "saved_count": 1,
  "personal_recovery_factor": 1.15,
  "caution_principles": [
    {
      "principle_code": "HIFU",
      "principle_name": "고강도 집속 초음파(HIFU)",
      "caused_by": {
        "history_id": "a3bb189e-8bf9-4888-9912-ace4e6543002",
        "procedure_name": "슈링크",
        "performed_at": "2026-05-10"
      },
      "satisfaction_score": 2,
      "tags": ["#볼패임느낌", "#통증심함"],
      "related_devices": ["울쎄라", "슈링크", "리니어지", "브이로"]
    }
  ],
  "active_cooltimes": [
    {
      "principle_code": "BOTULINUM_TOXIN",
      "procedure_name": "스킨보톡스",
      "last_performed_at": "2026-10-15",
      "elapsed_days": 61,
      "min_interval_days": 90,
      "available_from": "2027-01-13",
      "remaining_days": 29
    }
  ],
  "histories": [
    {
      "history_id": "a3bb189e-8bf9-4888-9912-ace4e6543002",
      "source": "MANUAL",
      "diary_id": null,
      "diary_status": null,
      "procedure_raw_name": "슈링크",
      "catalog_name": "슈링크 유니버스",
      "principle_code": "HIFU",
      "performed_at": "2026-05-10",
      "shot_or_volume": "300샷",
      "cost": 390000,
      "actual_downtime_days": 2,
      "satisfaction_score": 2,
      "reaction_tags": ["#볼패임느낌", "#통증심함"],
      "memo": null
    }
  ]
}
```

| 응답 필드 | 설명 |
|---|---|
| saved_count | POST 응답에서만. 이번에 저장한 건수 |
| personal_recovery_factor | 0.3~3.0. 1.00 = 평균 회복 속도, 클수록 회복이 느림 |
| caution_principles[].caused_by | 이 주의 원리를 만든 이력 (눌러서 해당 이력으로 이동) ✏️ (B-8) |
| histories[].source | `MANUAL` (직접 추가) \| `DIARY` (다이어리 정산에서 자동 생성) ✏️ 변경 (미기재) |
| histories[].diary_status | `IN_RECOVERY` \| `SETTLED` \| null |
| histories[].catalog_name | 표준 이름 매핑 결과 (실패 시 null) |

**오류**: 400, 401, 403 (`GUEST_ACCESS_DENIED` / `CONSENT_REQUIRED`)

#### 2-2 GET /users/memories
**Method / URI**: `GET /users/memories?sort=latest|satisfaction`

**설명**: 장기 기억 탭. 2-1 응답과 같은 모양(`saved_count` 만 없음): `personal_recovery_factor`, `caution_principles`, `active_cooltimes`, `histories`(진행 중 다이어리 + 정산 완료 다이어리 + 직접 추가 과거 경험 통합).

**Request** (Query)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| sort | String | N | `latest` \| `satisfaction`, 기본 `latest` | 이력 정렬 |

**Response 200**: 2-1 Response 에서 `saved_count` 를 뺀 모양.

**오류**: 401, 403

#### 2-3 DELETE /users/memories/histories/{history_id}
**Method / URI**: `DELETE /users/memories/histories/{history_id}`

**설명**: 과거 이력 1건 삭제. `source: MANUAL` 이력만 삭제할 수 있습니다. 다이어리에서 온 이력(`source: DIARY`)은 다이어리 쪽에서 관리하므로 `409 HISTORY_MANAGED_BY_DIARY` 🆕 (B-10, review.md Q-9).
주의 원리/쿨타임은 저장값이 아니라 조회 때 계산하므로 v0 의 "재계산" 작업이 따로 없습니다.

**Request** (Path)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| history_id | String (uuid) | Y | UUID | 삭제할 이력 |

**Response 204** (본문 없음)

**오류**: 401, 403, 404, 409

---

### 3. Calendar

#### 3-1 GET /schedules
**Method / URI**: `GET /schedules?from=2026-12-01&to=2026-12-31`

**설명**: 월간 그리드. ① 개인 일정 칩(`schedules`) ② 다운타임 가로 막대(`downtime_spans`) ③ 촬영 마커(`checkup_markers`).

**Request** (Query)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| from | String (date) | Y | YYYY-MM-DD | 시작일 |
| to | String (date) | Y | YYYY-MM-DD, 포함(inclusive), `from` 부터 최대 62일 | 종료일 |

**Response 200** ✏️ 변경 (B-13: `month` → `from`/`to`) · 촬영 마커에 `checkpoint_id`, `day_offset` 추가 ✏️ 변경 (미기재)
```json
{
  "from": "2026-12-01",
  "to": "2026-12-31",
  "schedules": [
    {
      "schedule_id": "c56a4180-65aa-42ec-a945-5fd21dec0538",
      "title": "친구 결혼식 참석",
      "event_date": "2026-12-19",
      "importance": "HIGH",
      "memo": "신부 대기실 단체 사진 촬영",
      "is_conflict_with_active_recovery": false
    }
  ],
  "downtime_spans": [
    {
      "diary_id": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
      "label": "엠보싱·붓기 다운타임 (울쎄라+쥬베룩)",
      "start_date": "2026-12-09",
      "end_date": "2026-12-13"
    }
  ],
  "checkup_markers": [
    {
      "diary_id": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
      "checkpoint_id": "e7a1c2d4-0001-4c5e-8f00-1b4e28ba0001",
      "date": "2026-12-10",
      "day_offset": 1,
      "label": "D+1 촬영",
      "completed": true
    },
    {
      "diary_id": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
      "checkpoint_id": "e7a1c2d4-0004-4c5e-8f00-1b4e28ba0004",
      "date": "2026-12-13",
      "day_offset": 4,
      "label": "D+4 촬영",
      "completed": false
    }
  ]
}
```

**오류**: 400, 401, 403

#### 3-2 GET /schedules/conflict-check
**Method / URI**: `GET /schedules/conflict-check?date=2026-12-19&importance=HIGH`

**설명**: 일정 추가 팝업의 실시간 충돌 미리보기. 진행 중 다이어리의 다운타임 종료일 + 버퍼(HIGH = 2일, NORMAL = 0일, D-7)와 겹치는지 계산합니다. DB 에 저장하지 않는 읽기 전용 계산입니다.

**Request** (Query)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| date | String (date) | Y | YYYY-MM-DD | 넣으려는 일정 날짜 |
| importance | String | Y | `HIGH` \| `NORMAL` | 일정 중요도 (버퍼 결정) |

**Response 200**
```json
{
  "target_date": "2026-12-19",
  "is_conflict": false,
  "active_recovery_end_date": "2026-12-13",
  "buffer_days_applied": 2,
  "preview_message": "진행 중 시술 회복일(12/13 종료)과 충돌 없음"
}
```
`active_recovery_end_date` 는 진행 중 다이어리가 없으면 `null`.

**오류**: 400, 401, 403

#### 3-3 POST /schedules
**Method / URI**: `POST /schedules`

**설명**: 중요 일정 저장. 응답에 충돌 여부가 포함됩니다.

**Request** (JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| title | String | Y | 1~40자 | 일정 제목 (예 "친구 결혼식 참석") |
| event_date | String (date) | Y | YYYY-MM-DD | 일정 날짜 |
| importance | String | Y | `HIGH` \| `NORMAL` | 중요도 |
| memo | String \| null | N | 최대 150자 | 메모 |

**Response 201** (일정 전체 모양)
```json
{
  "schedule_id": "c56a4180-65aa-42ec-a945-5fd21dec0538",
  "title": "친구 결혼식 참석",
  "event_date": "2026-12-19",
  "importance": "HIGH",
  "memo": "신부 대기실 단체 사진 촬영",
  "is_conflict_with_active_recovery": false
}
```

**오류**: 400, 401, 403

#### 3-4 DELETE /schedules/{schedule_id}
**Method / URI**: `DELETE /schedules/{schedule_id}`

**Request** (Path): `schedule_id` (String uuid, Y)

**Response 204** (본문 없음)

**오류**: 401, 403, 404

#### 3-5 PATCH /schedules/{schedule_id} 🆕 제안 (C)
**Method / URI**: `PATCH /schedules/{schedule_id}`

**설명**: 일정 수정. v0 에는 수정 수단이 없어서 지우고 다시 만들어야 했습니다. openapi.yaml 설명은 "보낸 필드만 바꿉니다 (부분 수정)" 입니다.

**Request** (Path `schedule_id` + JSON) — 3-3 과 같은 필드

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| title | String | Y* | 1~40자 | 일정 제목 |
| event_date | String (date) | Y* | YYYY-MM-DD | 일정 날짜 |
| importance | String | Y* | `HIGH` \| `NORMAL` | 중요도 |
| memo | String \| null | N | 최대 150자 | 메모 |

\* ⚠️ openapi.yaml 은 3-3 과 같은 스키마(`ScheduleInput`)를 그대로 써서 세 필드가 **필수**로 되어 있습니다. 설명(부분 수정)과 맞지 않으므로 둘 중 하나를 고쳐야 합니다.

**Response 200**: 3-3 Response 와 같은 모양 (수정된 일정).

**오류**: 400, 401, 403, 404

---

### 4. Agent Chat

#### 4-1 POST /chat/attachments (GUEST 허용) ✏️ 변경 (B-2: 요약표 번호를 상세 기준으로 통일)
**Method / URI**: `POST /chat/attachments` (multipart/form-data)

**설명**: 견적서 사진 사전 업로드. 서버가 EXIF(위치정보 등)를 지우고 webp 로 바꿔 `chat-attachments/{user_id}/{id}.webp` 에 저장합니다. OCR 은 4-2 에서 `attachment_id` 를 받았을 때 수행합니다.
요청 한도: 게스트 10회/시간, 회원 30회/시간 🆕 (B-10, review.md R-6).

**Request** (Multipart)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| file | File | Y | JPG / PNG / WEBP, 10MB 이하 | 견적서 사진 |

**Response 201** ✏️ 변경 (B-4, B-5) · `expires_at` 추가 ✏️ 변경 (미기재)
```json
{
  "attachment_id": "0b7e3a62-5d0c-4f1e-9a43-2c8d7b6e1f10",
  "preview_url": "https://{project}.supabase.co/storage/v1/object/sign/chat-attachments/7c9e6679-7425-40de-944b-e07fc1f90ae7/0b7e3a62-5d0c-4f1e-9a43-2c8d7b6e1f10.webp?token=...",
  "expires_at": "2026-12-15T22:10:00+09:00"
}
```
`expires_at` 의 의미는 openapi.yaml 에 설명이 없습니다 (서명 URL 만료 시각으로 보임).

**오류**: 400, 401, 413, 415, 429

#### 4-2 POST /chat/stream (SSE, GUEST 허용) 🤖 mock ✏️ 변경 (B-2)
**Method / URI**: `POST /chat/stream` (`Accept: text/event-stream`)

**설명**: 견적 검증 에이전트 채팅. 응답은 `text/event-stream` 입니다. 브라우저 `EventSource` 는 POST 를 못 하므로 프론트는 `fetch()` + `ReadableStream` (또는 `@microsoft/fetch-event-source`)으로 읽습니다.
- 이벤트 순서(한 턴): `session_init` → `agent_status`* → (`slot_elicitation` 으로 끝나거나) → `ui_quote_report`? → `message_delta`* → `done`. 실패 시 어디서든 `error` 후 종료.
- 15초마다 `: keep-alive` 주석 줄을 보내 프록시가 연결을 끊지 않게 합니다.
- 게스트는 장기 기억/일정이 없으므로 `memory_warnings`, `schedule_and_cooltime` 의 배열이 비어 있습니다.
- 요청 한도: 게스트 20턴/일, 회원 100턴/일 (LLM 비용 보호).
- **구현 초기(mock)**: LLM 없이 아래 예시 리포트를 이벤트 순서대로 흘려보냅니다. 세션/메시지/리포트 저장은 실제 DB 에 합니다 (A-6).

**Request** (JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| session_id | String (uuid) \| null | N | UUID | 없으면 새 세션 |
| message | String | Y | 1~2000자 | 사용자 메시지 (칩을 눌렀으면 칩 라벨) |
| attachment_id | String (uuid) \| null | N | UUID | 4-1 로 올린 견적서 사진 (OCR 로 시술명/가격 추출) |
| planned_procedure_date | String (date) \| null | N | YYYY-MM-DD | 없으면 오늘 기준으로 다운타임 시뮬레이션 |
| quick_reply_value | String \| null | N | 최대 100자 | `slot_elicitation` 칩을 눌렀을 때 그 칩의 `value` 🆕 (B-11) |

**SSE 이벤트 7종** ✏️ 변경 (B-11: 6종 → 7종). 각 이벤트의 `data:` 는 JSON 한 줄입니다.
```
event: session_init
data: {"session_id":"16fd2706-8baf-433b-82eb-8c7fada847da","turn_index":1}

event: message_delta
data: {"text":"이 견적은 "}
```

| event | data | 설명 |
|---|---|---|
| session_init | `{session_id, turn_index}` | 세션 시작. `turn_index` ≥ 1 |
| agent_status | `{step, display_text}` | 진행 상황. `step`: `READING_ATTACHMENT` \| `MAPPING_PROCEDURES` \| `CRAWLING_CLINIC_ENV` \| `CHECKING_MEMORY` \| `CHECKING_SCHEDULE` \| `WRITING_REPORT` ✏️ 변경 (미기재: step 값 목록 확정) |
| slot_elicitation | `{slot, question, options:[{label, value}], allow_free_text}` | 정보 부족 시 역질문 Quick Reply 칩. `slot`: `CLINIC_NAME` \| `PROCEDURE_ITEMS` \| `QUOTED_PRICE` \| `PLANNED_DATE` \| `SHOT_OR_VOLUME`, `options` 최대 6개 ✏️ 변경 (B-11) |
| ui_quote_report | 견적 리포트 (아래) | PC 03 우측 패널 / M04 인라인 카드 |
| message_delta | `{text}` | 법적 가드레일(진단/처방 표현 차단)을 통과한 자연어 브리핑 토큰 조각 |
| done | `{session_id, draft_report_id}` | `draft_report_id` 가 있으면 [이 견적으로 예후 다이어리 시작하기] 버튼 (게스트는 로그인 유도). 없으면 `null` |
| error | `{code, message}` | 🆕 (B-11) 스트림 중 실패. `code` 는 공통 에러 코드 (예 `AI_UNAVAILABLE`) |

`agent_status` 예시:
```json
{"step": "CRAWLING_CLINIC_ENV", "display_text": "강남 A의원 운영 환경 키워드 및 시술 계보 대조 중..."}
```

`slot_elicitation` 예시:
```json
{
  "slot": "PLANNED_DATE",
  "question": "시술 예정일이 언제인가요?",
  "options": [{"label": "이번 주 토요일", "value": "2026-12-19"}],
  "allow_free_text": true
}
```

`ui_quote_report` 예시 (4-6 응답과 같은 모양)
✏️ 변경 (B-4: UUID, B-8: `matched_history_id`, B-11: `disclaimer`) · `report_id` 외에 `session_id`, `created_at` 추가, `depth: "4.5mm"` → `depth_mm: 4.5`, `downtime_conflicts[].schedule_id` 추가 ✏️ 변경 (미기재)
```json
{
  "report_id": "3f2504e0-4f89-41d3-9a0c-0305e82c3301",
  "session_id": "16fd2706-8baf-433b-82eb-8c7fada847da",
  "created_at": "2026-12-15T21:58:00+09:00",
  "clinic_env": {
    "clinic_name": "강남 A의원",
    "tags": ["#1인관리실", "#원장직접시술"],
    "price_verdict_label": "평균 대비 -8.5%"
  },
  "layer_distribution": {
    "has_redundant_overlap": false,
    "epidermis": [{"name": "스킨보톡스", "depth_mm": 0.5, "principle": "더모톡신"}],
    "dermis": [{"name": "쥬베룩 볼륨", "depth_mm": 2.0, "principle": "콜라겐 부스터"}],
    "smas": [{"name": "울쎄라 300샷", "depth_mm": 4.5, "principle": "초음파 HIFU"}]
  },
  "price_analysis": {
    "quoted_price": 1400000,
    "regional_avg_sum": 1530000,
    "diff_rate_percent": -8.5,
    "verdict": "REASONABLE"
  },
  "memory_warnings": [
    {
      "target_item": "울쎄라",
      "matched_history_id": "a3bb189e-8bf9-4888-9912-ace4e6543002",
      "matched_past_item": "슈링크 (2026-05)",
      "shared_principle": "초음파(HIFU)",
      "past_tags": ["#볼패임느낌", "#통증심함"]
    }
  ],
  "schedule_and_cooltime": {
    "downtime_conflicts": [
      {
        "schedule_id": "c56a4180-65aa-42ec-a945-5fd21dec0538",
        "schedule_title": "친구 결혼식 참석",
        "schedule_date": "2026-12-19",
        "causing_item": "쥬베룩 볼륨",
        "expected_downtime": "평균 3~4일 (엠보싱)",
        "risk_level": "CAUTION"
      }
    ],
    "cooltime_violations": [
      {
        "target_item": "스킨보톡스",
        "elapsed_days": 59,
        "recommended_min_days": 90,
        "available_from": "2027-01-13"
      }
    ]
  },
  "disclaimer": "본 정보는 의학적 진단이나 처방이 아니며, 시술 결정은 반드시 의료진과 상담하세요."
}
```

| 리포트 필드 | 값 |
|---|---|
| price_analysis.verdict | `CHEAP` \| `REASONABLE` \| `EXPENSIVE` \| `UNKNOWN` ✏️ 변경 (미기재: v0 예시는 `REASONABLE` 만, `UNKNOWN` 은 시세 데이터가 없을 때 - review.md Q-4) |
| price_analysis 의 금액·비율 | 모르면 `null` |
| downtime_conflicts[].risk_level | `SAFE` \| `CAUTION` \| `HIGH_RISK` ✏️ 변경 (미기재) |
| clinic_env.clinic_name | 모르면 `null` |
| disclaimer | 화면 하단 고정 문구 (의료법 가드레일, review.md R-2) 🆕 (B-11) |

`done` 예시:
```json
{"session_id": "16fd2706-8baf-433b-82eb-8c7fada847da", "draft_report_id": "3f2504e0-4f89-41d3-9a0c-0305e82c3301"}
```

**오류** (스트림 시작 전): 400, 401, 404, 429

#### 4-3 POST /clinics/env-extract (서버 내부용) 🤖 mock ✏️ 변경 (B-12, D-10)
**Method / URI**: `POST /clinics/env-extract` · 인증: `X-Service-Secret` (Bearer 아님)

**설명**: 병원 리뷰 수집 + 운영 환경 태그 추출. 채팅 파이프라인이 내부 함수로 직접 부르므로 **브라우저에 공개하지 않습니다** (크롤링 남용 방지). HTTP 로는 관리자/배치가 캐시를 미리 채울 때만 부릅니다.
캐시(`clinic_env_caches`)가 유효하면(`expires_at` 이전) 수집하지 않고 캐시를 돌려줍니다. 의료법 위반 소지(효과 보장, 비교 광고 등) 문장은 버리고 태그만 7일 캐시합니다.
**구현 초기(mock)**: 수집하지 않고 고정 태그를 돌려줍니다. 수집 방식은 법적 검토 후 결정 (review.md R-3, Q-3).

**Request** (JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| clinic_name | String | Y | 1~60자 | 병원 이름 (예 "강남 A의원") |
| region_hint | String | N | 최대 40자 | 지역 힌트 (예 "강남구") |
| force_refresh | Boolean | N | 기본 false | 캐시를 무시하고 다시 수집 ✏️ 변경 (미기재) |

**Response 200** ✏️ 변경 (미기재: v0 는 설명만 있었고 v1 에서 모양 확정)
```json
{
  "clinic_id": "5e2b7c10-9a3d-4f6b-8c21-0d4e6f8a9b01",
  "clinic_name": "강남 A의원",
  "tags": ["#1인관리실", "#원장직접시술"],
  "discarded_sentence_count": 3,
  "from_cache": false,
  "expires_at": "2026-12-22T22:00:00+09:00"
}
```
`discarded_sentence_count` = 버린 문장 수, `expires_at` = 캐시 만료 (수집 후 7일).

**오류**: 400, 403 `FORBIDDEN`, 502 `EXTERNAL_CRAWL_TIMEOUT`

#### 4-4 GET /chat/sessions (GUEST 허용) 🆕 제안 (C)
**Method / URI**: `GET /chat/sessions?limit=20&cursor=`

**설명**: 내 채팅 목록. 새로고침하거나 로그인한 뒤 게스트 때 대화를 다시 볼 수단이 v0 에 없었습니다.

**Request** (Query)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| limit | Integer | N | 1~50, 기본 20 | 페이지 크기 |
| cursor | String | N | | 이전 응답의 `next_cursor` |

**Response 200**
```json
{
  "items": [
    {
      "session_id": "16fd2706-8baf-433b-82eb-8c7fada847da",
      "title": "강남 A의원 울쎄라 + 쥬베룩 견적",
      "last_message_at": "2026-12-15T21:58:30+09:00",
      "latest_report_id": "3f2504e0-4f89-41d3-9a0c-0305e82c3301"
    }
  ],
  "next_cursor": null
}
```
`title`, `latest_report_id` 는 없으면 `null`.

**오류**: 401

#### 4-5 GET /chat/sessions/{session_id}/messages (GUEST 허용) 🆕 제안 (C)
**Method / URI**: `GET /chat/sessions/{session_id}/messages`

**설명**: 채팅 메시지 다시 불러오기 (`turn_index` 오름차순).

**Request** (Path): `session_id` (String uuid, Y)

**Response 200**
```json
{
  "session_id": "16fd2706-8baf-433b-82eb-8c7fada847da",
  "messages": [
    {
      "message_id": "8a1d3e55-2b7c-4f90-a1e2-3c4d5e6f7a01",
      "turn_index": 1,
      "role": "USER",
      "content": "강남 A의원에서 울쎄라 300샷 + 쥬베룩 볼륨 140만원 견적 받았어요",
      "attachment_preview_url": "https://{project}.supabase.co/storage/v1/object/sign/chat-attachments/...?token=...",
      "report_id": null,
      "created_at": "2026-12-15T21:57:10+09:00"
    },
    {
      "message_id": "8a1d3e55-2b7c-4f90-a1e2-3c4d5e6f7a02",
      "turn_index": 1,
      "role": "ASSISTANT",
      "content": "이 견적은 지역 평균 대비 8.5% 낮은 편입니다. ...",
      "attachment_preview_url": null,
      "report_id": "3f2504e0-4f89-41d3-9a0c-0305e82c3301",
      "created_at": "2026-12-15T21:58:00+09:00"
    }
  ]
}
```
`role`: `USER` \| `ASSISTANT`.

**오류**: 401, 404

#### 4-6 GET /quote-reports/{report_id} (GUEST 허용) 🆕 제안 (C)
**Method / URI**: `GET /quote-reports/{report_id}`

**설명**: 견적 리포트 다시 보기. 홈 배너의 "최근 검증 견적"(1-3 `recent_quote_summary`)을 눌렀을 때 씁니다.

**Request** (Path): `report_id` (String uuid, Y)

**Response 200**: 4-2 `ui_quote_report` 와 같은 모양.

**오류**: 401, 404

---

### 5. Vision&Diary

#### 5-1 GET /diaries
**Method / URI**: `GET /diaries?status=ALL|IN_RECOVERY|SETTLED&limit=20&cursor=`

**설명**: 다이어리 목록. 필터 칩 카운트, 카드별 D-0/최신 썸네일(서명 URL), 완화율, 가성비 요약.

**Request** (Query)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| status | String | N | `ALL` \| `IN_RECOVERY` \| `SETTLED`, 기본 `ALL` | 필터 |
| limit | Integer | N | 1~50, 기본 20 | 페이지 크기 ✏️ 변경 (D-15) |
| cursor | String | N | | 이전 응답의 `next_cursor` ✏️ 변경 (D-15) |

**Response 200** ✏️ 변경 (미기재: v0 는 설명만 있었고 v1 에서 모양 확정)
```json
{
  "counts": {"ALL": 3, "IN_RECOVERY": 1, "SETTLED": 2},
  "items": [
    {
      "diary_id": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
      "title": "울쎄라 300샷 + 쥬베룩 볼륨",
      "clinic_name": "강남 A의원",
      "performed_at": "2026-12-09",
      "status": "IN_RECOVERY",
      "day_offset": 4,
      "thumbnails": {
        "d0_url": "https://{project}.supabase.co/storage/v1/object/sign/...d0.webp?token=...",
        "latest_url": "https://{project}.supabase.co/storage/v1/object/sign/...d1.webp?token=..."
      },
      "latest_redness_relief_percent": 60,
      "value_summary": null
    }
  ],
  "next_cursor": null
}
```
`value_summary` 는 정산 완료 시 가성비 한 줄 (예 "월 22만원"). 썸네일·완화율은 없으면 `null`.

**오류**: 401, 403

#### 5-2 POST /diaries
**Method / URI**: `POST /diaries`

**설명**: 다이어리 생성. 생성과 동시에 필수 촬영 체크포인트 4개(D-0, D+1, D+4, D+28)를 만듭니다. 아래 **두 형태 중 하나**로 보냅니다.

**Request A — 채팅 리포트에서 만들기** (JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| draft_report_id | String (uuid) | Y | UUID | 4-2 `done` 의 `draft_report_id` |
| performed_at | String (date) | Y | YYYY-MM-DD | 시술일 |
| total_paid_cost | Integer | N | ≥ 0 | 실제 결제액 (견적과 다를 수 있음) |

**Request B — 직접 입력** (JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| clinic_name | String | Y | 1~60자 | 병원 이름 |
| title | String | N | 최대 80자 | 없으면 시술명을 이어 붙여 만듦 |
| performed_at | String (date) | Y | YYYY-MM-DD | 시술일 |
| total_paid_cost | Integer | N | ≥ 0 | 총 결제액 |
| procedures | Array&lt;Object&gt; | Y | 1~10개 | 시술 항목 |
| └ name | String | Y | 1~50자 | 시술명 (예 "울쎄라") |
| └ shot_or_volume | String | N | 최대 30자 | "300샷" |
| └ shot_count | Integer | N | ≥ 1 | 샷 수 (샷당 단가 계산용) |
| └ price | Integer | N | ≥ 0 | 항목 가격 |

**Response 201** ✏️ 변경 (B-13: 체크포인트 모양 확정)
```json
{
  "diary_id": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
  "checkpoints": [
    {"checkpoint_id": "e7a1c2d4-0000-4c5e-8f00-1b4e28ba0000", "day_offset": 0, "due_date": "2026-12-09", "label": "D-0 시술 전 기준 촬영", "completed": false},
    {"checkpoint_id": "e7a1c2d4-0001-4c5e-8f00-1b4e28ba0001", "day_offset": 1, "due_date": "2026-12-10", "label": "D+1 붓기 확인 촬영", "completed": false},
    {"checkpoint_id": "e7a1c2d4-0004-4c5e-8f00-1b4e28ba0004", "day_offset": 4, "due_date": "2026-12-13", "label": "D+4 엠보싱 소실 확인 촬영일", "completed": false},
    {"checkpoint_id": "e7a1c2d4-0028-4c5e-8f00-1b4e28ba0028", "day_offset": 28, "due_date": "2027-01-06", "label": "D+28 최종 정산 촬영", "completed": false}
  ]
}
```

**오류**: 400, 401, 403, 404 (`draft_report_id` 없음)

#### 5-3 GET /diaries/{diary_id}
**Method / URI**: `GET /diaries/{diary_id}`

**설명**: 예후 상세. 슬라이더 좌/우 비교 시점(D-0, D+1, D+4, D+28)을 바꿀 수 있도록 모든 체크포인트의 최신 촬영 + 일자별 Vision 판독을 줍니다. 모든 이미지 URL 은 10분 서명 URL.

**Request** (Path): `diary_id` (String uuid, Y)

**Response 200** ✏️ 변경 (미기재: v0 는 설명만 있었고 v1 에서 모양 확정)
```json
{
  "diary_id": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
  "title": "울쎄라 300샷 + 쥬베룩 볼륨",
  "clinic_name": "강남 A의원",
  "performed_at": "2026-12-09",
  "status": "IN_RECOVERY",
  "day_offset": 4,
  "total_paid_cost": 1400000,
  "source_report_id": "3f2504e0-4f89-41d3-9a0c-0305e82c3301",
  "procedures": [
    {"name": "울쎄라", "catalog_name": "울쎄라", "principle_code": "HIFU", "shot_or_volume": "300샷", "price": 990000},
    {"name": "쥬베룩 볼륨", "catalog_name": "쥬베룩 볼륨", "principle_code": "COLLAGEN_BOOSTER", "shot_or_volume": null, "price": 410000}
  ],
  "checkpoints": [
    {
      "checkpoint_id": "e7a1c2d4-0000-4c5e-8f00-1b4e28ba0000",
      "day_offset": 0,
      "due_date": "2026-12-09",
      "label": "D-0 시술 전 기준 촬영",
      "completed": true,
      "latest_checkup": {
        "checkup_id": "d0c1e2f3-0000-4a5b-9c6d-7e8f9a0b0000",
        "checkpoint_id": "e7a1c2d4-0000-4c5e-8f00-1b4e28ba0000",
        "day_offset": 0,
        "captured_at": "2026-12-09T10:05:00+09:00",
        "photo_purged": false,
        "images": {
          "d0_base_url": "https://{project}.supabase.co/storage/v1/object/sign/...d0.webp?token=...",
          "current_url": "https://{project}.supabase.co/storage/v1/object/sign/...d0.webp?token=...",
          "ghost_contour_svg_url": "https://{project}.supabase.co/storage/v1/object/sign/...d0_contour.svg?token=..."
        },
        "vision_verdict": null
      }
    },
    {
      "checkpoint_id": "e7a1c2d4-0004-4c5e-8f00-1b4e28ba0004",
      "day_offset": 4,
      "due_date": "2026-12-13",
      "label": "D+4 엠보싱 소실 확인 촬영일",
      "completed": false,
      "latest_checkup": null
    }
  ],
  "settlement": null
}
```
(예시는 체크포인트 4개 중 2개만 표시. `latest_checkup` 모양은 5-4 응답과 같음, `settlement` 는 정산 전 `null`, 정산 후 5-5 응답과 같음.)

**오류**: 401, 403, 404

#### 5-4 POST /diaries/{diary_id}/checkups 🤖 mock
**Method / URI**: `POST /diaries/{diary_id}/checkups` (multipart/form-data)

**설명**: 고스트 카메라(07/M07) 촬영 또는 앨범 업로드. 프론트 MediaPipe 구도 일치율 + 백엔드 Vision 판독.
- 얼굴 사진 별도 동의(`FACE_PHOTO`)가 없으면 `403 CONSENT_REQUIRED` 🆕 (C, B-10).
- 같은 `day_offset` 으로 다시 올리면 새 촬영으로 저장되고 최신 것이 대표가 됩니다.
- **구현 초기(mock)**: 사진 저장은 실제로 하고, `vision_verdict` 는 고정 예시값(`model_version: mock-v0`) (A-6, D-4).

**Request** (Path `diary_id` + Multipart)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| image | File | Y | JPG / PNG / WEBP, 10MB 이하 | 경과 사진 |
| day_offset | Integer | Y | `0` \| `1` \| `4` \| `28` | 0 = D-0(시술 당일 시술 전), 1 = D+1, 4 = D+4, 28 = D+28 |
| alignment_meta | String (JSON) | `day_offset > 0` 이면 Y | 아래 3개 필드 모두 필수 | 고스트 가이드 정렬 정보 |
| └ ghost_guide_on | Boolean | Y | | 고스트 가이드 사용 여부 |
| └ landmark_match_score | Number | Y | 0~1 | 랜드마크 일치율 (예 0.92) |
| └ yaw_diff_deg | Number | Y | -90~90 | 좌우 회전 차이 (예 1.8) |

`alignment_meta` 예: `{"ghost_guide_on":true,"landmark_match_score":0.92,"yaw_diff_deg":1.8}`

**Response 201** ✏️ 변경 (B-4, B-5) · `checkpoint_id`, `captured_at`, `photo_purged`, `vision_verdict.model_version` 추가 ✏️ 변경 (미기재)
```json
{
  "checkup_id": "d0c1e2f3-0004-4a5b-9c6d-7e8f9a0b0004",
  "checkpoint_id": "e7a1c2d4-0004-4c5e-8f00-1b4e28ba0004",
  "day_offset": 4,
  "captured_at": "2026-12-13T09:30:00+09:00",
  "photo_purged": false,
  "images": {
    "d0_base_url": "https://{project}.supabase.co/storage/v1/object/sign/...d0.webp?token=...",
    "current_url": "https://{project}.supabase.co/storage/v1/object/sign/...d4.webp?token=...",
    "ghost_contour_svg_url": "https://{project}.supabase.co/storage/v1/object/sign/...d0_contour.svg?token=..."
  },
  "vision_verdict": {
    "confidence": "HIGH",
    "match_rate_percent": 93,
    "redness_relief_percent": 85,
    "embossing_status": "양 볼 주사 자국 대부분 소실됨",
    "care_precaution": "가벼운 세안·메이크업 가능, 2주간 사우나·경락 마사지 금지",
    "model_version": "mock-v0"
  }
}
```

| 응답 필드 | 설명 |
|---|---|
| photo_purged | 6-5 로 사진만 파기된 경우 true (판독 텍스트는 남음, 이미지 URL 은 null) |
| vision_verdict.confidence | `HIGH` \| `MEDIUM` \| `LOW` |
| vision_verdict 의 수치·문장 | 판독 불가 시 `null`. `vision_verdict` 자체도 `null` 가능 |
| care_precaution | 병원 안내문 기반 일반 관리 수칙. 진단/처방 표현 금지 (review.md R-2) |

**오류**: 400, 401, 403, 404, 409, 413, 415, 422 `IMAGE_QUALITY_TOO_LOW`

#### 5-5 POST /diaries/{diary_id}/settle
**Method / URI**: `POST /diaries/{diary_id}/settle`

**설명**: D+28 ROI 정산 + 장기 기억 반영. 다이어리를 `SETTLED` 로 바꾸고, 같은 내용을 장기 기억(`memory_histories`, `source: DIARY`)에 1건 만들거나 갱신합니다. 이미 정산된 다이어리는 `409 DIARY_ALREADY_SETTLED` 🆕 (B-10). 비용 계산은 AI 없이 산수로 합니다.

**Request** (Path `diary_id` + JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| satisfaction_score | Integer | Y | 1~5 | 만족도 |
| expected_duration_months | Integer | Y | 1~24 | 기대 유지 개월 (월 환산 비용 계산) |
| actual_downtime_days | Integer | N | 0~60 | 실제 다운타임 |
| reaction_tags | Array&lt;String&gt; | Y | 최대 10개, 각 `#` + 1~20자 | 예 `["#볼패임없음","#속건조개선"]` |

**Response 200** ✏️ 변경 (B-13: 응답 모양 확정)
```json
{
  "diary_id": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
  "settled_at": "2027-01-06T20:00:00+09:00",
  "monthly_cost": 220000,
  "cost_per_shot": 3230,
  "efficiency_summary": "지난 슈링크 대비 월 비용 18% 낮음",
  "memory_synced": true,
  "history_id": "f1e2d3c4-b5a6-4978-8a9b-0c1d2e3f4a5b",
  "personal_recovery_factor": 1.15
}
```

| 응답 필드 | 설명 |
|---|---|
| monthly_cost | 총 결제액 ÷ 기대 유지 개월. 결제액이 없으면 `null` |
| cost_per_shot | 샷 수를 아는 경우만, 아니면 `null` |
| history_id | 장기 기억에 만들어진/갱신된 이력 |

**오류**: 400, 401, 403, 404, 409

---

### 6. MyPage

#### 6-1 GET /users/me/settings
**Method / URI**: `GET /users/me/settings`

**설명**: 마이페이지(PC08/M09) 통합 조회.

**Request**: 없음

**Response 200** ✏️ 변경 (B-13: `oauth_provider` → `auth_providers` 배열, `encryption_mode` → `signed_url_ttl_seconds` + `consents`; A-5: `EMAIL` 추가; B-5)
```json
{
  "profile": {
    "user_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
    "nickname": "태웅",
    "email": "user@example.com",
    "profile_image_url": "https://{project}.supabase.co/storage/v1/object/sign/profiles/...webp?token=...",
    "auth_providers": ["KAKAO", "EMAIL"]
  },
  "skin_preferences": {
    "skin_concerns": ["#탄력·처짐", "#모공·결"],
    "pain_sensitivity": "HIGH",
    "personal_recovery_factor": 1.15,
    "total_history_count": 3
  },
  "notifications": {
    "checkup_dday_reminder": true,
    "aicc_outbound_happycall": true,
    "cooltime_ready_alert": false
  },
  "privacy_status": {
    "stored_face_photo_count": 6,
    "signed_url_ttl_seconds": 600,
    "consents": [
      {"consent_type": "SENSITIVE_HEALTH", "policy_version": "2026-12", "granted": true, "recorded_at": "2026-12-01T10:00:00+09:00"},
      {"consent_type": "FACE_PHOTO", "policy_version": "2026-12", "granted": true, "recorded_at": "2026-12-09T09:55:00+09:00"}
    ]
  }
}
```

| 응답 필드 | 설명 |
|---|---|
| profile.email | 카카오에서 이메일 동의를 안 하면 `null` |
| profile.auth_providers | 연결된 로그인 수단: `KAKAO` \| `GOOGLE` \| `EMAIL` (여러 개 가능) |
| skin_preferences.pain_sensitivity | `LOW` \| `MEDIUM` \| `HIGH` \| null |
| privacy_status.signed_url_ttl_seconds | 항상 600 |

**오류**: 401, 403

#### 6-2 PATCH /users/me/profile ✏️ 변경 (B-9, D-11)
**Method / URI**: `PATCH /users/me/profile` (multipart/form-data)

**설명**: 프로필 수정 — **닉네임·이미지만**. 이메일은 여기서 바꾸지 않습니다. 로그인 이메일은 Supabase Auth 소유라서 프론트가 `supabase.auth.updateUser({ email })` 를 부르고, 새 주소로 온 확인 메일을 눌러야 바뀝니다.

**Request** (Multipart)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| nickname | String | N | 1~20자 | 닉네임 |
| ~~email~~ | | | | 🗑️ 삭제 (B-9) |
| profile_image | File | N | JPG / PNG / WEBP, 5MB 이하 | 새 프로필 이미지 |
| reset_default_image | Boolean | N | 기본 false | 기본 이미지로 되돌리기 |

**Response 200** (`email` 은 읽기 전용으로 돌려줌)
```json
{
  "nickname": "태웅",
  "email": "user@example.com",
  "profile_image_url": "https://{project}.supabase.co/storage/v1/object/sign/profiles/...webp?token=..."
}
```

**오류**: 400, 401, 403, 413, 415

#### 6-3 PATCH /users/me/preferences
**Method / URI**: `PATCH /users/me/preferences` (부분 수정)

**설명**: 피부 성향 + 알림 토글. 보낸 필드만 바꿉니다 (최소 1개 필드).

**Request** (JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| skin_concerns | Array&lt;String&gt; | N | 최대 3개, 중복 불가, 각 `#` + 1~20자 | 피부 고민 |
| pain_sensitivity | String | N | `LOW` \| `MEDIUM` \| `HIGH` | 통증 민감도 |
| notifications | Object | N | 최소 1개 필드 | 알림 토글 |
| └ checkup_dday_reminder | Boolean | N | | 촬영일 알림 |
| └ aicc_outbound_happycall | Boolean | N | | AICC 해피콜 |
| └ cooltime_ready_alert | Boolean | N | | 쿨타임 종료 알림 |

```json
{"pain_sensitivity": "HIGH", "notifications": {"cooltime_ready_alert": true}}
```

**Response 200** ✏️ 변경 (B-13: `{"updated": true}` → 수정 후 전체 값)
```json
{
  "skin_preferences": {
    "skin_concerns": ["#탄력·처짐", "#모공·결"],
    "pain_sensitivity": "HIGH",
    "personal_recovery_factor": 1.15,
    "total_history_count": 3
  },
  "notifications": {
    "checkup_dday_reminder": true,
    "aicc_outbound_happycall": true,
    "cooltime_ready_alert": true
  },
  "updated_at": "2026-12-15T22:05:00+09:00"
}
```

**오류**: 400, 401, 403

#### 6-4 GET /users/me/export ✏️ 변경 (B-13, D-16)
**Method / URI**: `GET /users/me/export?format=json|pdf`

**설명**: 전체 기록 내보내기. **텍스트 기록만**(이력, 반응 태그, 정산 결과, 일정) 내보내고 얼굴 사진은 넣지 않습니다 (용량/유출 위험). `pdf` 는 1차 구현 범위 밖이라 당분간 `501 NOT_IMPLEMENTED`. 응답은 파일(`Content-Disposition: attachment`).

**Request** (Query)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| format | String | N | `json` \| `pdf`, 기본 `json` | 파일 형식 |

**Response 200** (`format=json`) — 항목 모양은 다른 API 와 같음
```jsonc
{
  "exported_at": "2026-12-15T22:10:00+09:00",
  "user_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
  "skin_preferences": { /* 6-1 skin_preferences 와 같음 */ },
  "histories": [ /* 2-2 histories 항목과 같음 */ ],
  "diaries": [ /* 5-3 응답과 같음. 이미지 URL 필드는 모두 null */ ],
  "schedules": [ /* 3-3 응답과 같음 */ ]
}
```

**오류**: 401, 403, 501

#### 6-5 DELETE /users/me/photos
**Method / URI**: `DELETE /users/me/photos`

**설명**: 얼굴 사진만 일괄 영구 파기. 텍스트 기록(판독 결과 포함)은 보존합니다. DELETE + body 는 v0 그대로 유지 (D-14).

**Request** (JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| confirm_purge | Boolean | Y | `true` 만 허용 | 확인 |

**Response 200**
```json
{"purged_photo_count": 6, "preserved_history_count": 3}
```

**오류**: 400, 401, 403

#### 6-6 DELETE /users/me
**Method / URI**: `DELETE /users/me`

**설명**: 회원 탈퇴 + 전 데이터 즉시 파기. 순서: ① Storage 의 `{user_id}/` 파일 전부 삭제 ② (카카오) 연결 끊기 API 호출 ③ Supabase Admin API 로 사용자 삭제 → DB 는 `on delete cascade` 로 한 번에 정리. 성공하면 프론트는 즉시 `signOut()` 합니다.

**Request** (JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| confirm_text | String | Y | `"영구탈퇴"` 만 허용 | 확인 문구 |

**Response 200** ✏️ 변경 (미기재: v0 는 설명만 있었고 v1 에서 모양 확정)
```json
{"deleted": true, "deleted_file_count": 8, "unlinked_providers": ["KAKAO"]}
```

**오류**: 400, 401, 403

#### 6-7 GET /users/me/consents (GUEST 허용) 🆕 제안 (C)
**Method / URI**: `GET /users/me/consents`

**설명**: 내 동의 현황 (유형별 최신 상태). 얼굴 사진·건강 정보 별도 동의를 받고 기록할 곳이 v0 에 없었습니다 (review.md R-1).

**Request**: 없음

**Response 200**
```json
{
  "items": [
    {"consent_type": "TERMS", "policy_version": "2026-12", "granted": true, "recorded_at": "2026-12-01T10:00:00+09:00"},
    {"consent_type": "SENSITIVE_HEALTH", "policy_version": "2026-12", "granted": true, "recorded_at": "2026-12-01T10:00:00+09:00"}
  ]
}
```
`consent_type`: `TERMS` \| `PRIVACY` \| `SENSITIVE_HEALTH` \| `FACE_PHOTO` \| `AICC_CONTACT` \| `MARKETING`

**오류**: 401

#### 6-8 POST /users/me/consents (GUEST 허용) 🆕 제안 (C)
**Method / URI**: `POST /users/me/consents`

**설명**: 동의/철회 기록. 기록은 지우거나 고치지 않고 계속 쌓습니다. 철회도 `granted: false` 로 새로 추가합니다.

**Request** (JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| consent_type | String | Y | 위 6개 값 중 하나 | 동의 유형 |
| policy_version | String | Y | 1~20자 | 동의한 약관/방침 버전 (예 "2026-12") |
| granted | Boolean | Y | | 동의 true / 철회 false |

**Response 201**
```json
{"consent_type": "FACE_PHOTO", "policy_version": "2026-12", "granted": true, "recorded_at": "2026-12-09T09:55:00+09:00"}
```

**오류**: 400, 401

#### 6-9 GET /notifications 🆕 제안 (C)
**Method / URI**: `GET /notifications?limit=20&cursor=`

**설명**: 알림 목록. 1-3 의 `unread_notification_count` 는 있는데 알림을 볼 API 가 v0 에 없었습니다.

**Request** (Query): `limit` (Integer, N, 1~50, 기본 20), `cursor` (String, N)

**Response 200**
```json
{
  "items": [
    {
      "notification_id": "b7c8d9e0-1f2a-4b3c-8d4e-5f6a7b8c9d01",
      "kind": "CHECKUP_DUE",
      "title": "오늘은 D+4 촬영일이에요",
      "body": "엠보싱 소실 확인 촬영을 해 주세요.",
      "diary_id": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
      "read": false,
      "created_at": "2026-12-13T09:00:00+09:00"
    }
  ],
  "unread_count": 1,
  "next_cursor": null
}
```
`kind`: `CHECKUP_DUE` \| `COOLTIME_READY` \| `AICC_REPLY` \| `SYSTEM`. `body`, `diary_id` 는 없으면 `null`.

**오류**: 401, 403

#### 6-10 POST /notifications/read 🆕 제안 (C)
**Method / URI**: `POST /notifications/read`

**Request** (JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| notification_ids | Array&lt;String (uuid)&gt; | N | 최대 100개 | 비우면 전부 읽음 처리 |

**Response 204** (본문 없음)

**오류**: 401, 403

---

### 7. AICC

#### 7-1 POST /aicc/outbound-trigger 🤖 mock ✏️ 변경 (B-12)
**Method / URI**: `POST /aicc/outbound-trigger` · 인증: `X-Service-Secret` (크론/관리자 전용)

**설명**: 매일 Cron 또는 관리자가 호출. `aicc_outbound_happycall = true` 이고 `AICC_CONTACT` 동의가 있는 회복 중 회원에게 맞춤 안부 메시지를 보냅니다. 같은 (다이어리, day_offset) 에는 하루 한 번만 보냅니다 (중복 방지).
**구현 초기(mock)**: 실제 발송 없이 `aicc_logs` 에 기록만 하고 `status: DRY_RUN` 처럼 동작 (A-6). 무엇으로 보낼지(전화/문자/알림톡)는 미정 (review.md Q-1).

**Request** (JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| base_date | String (date) | Y | YYYY-MM-DD | 기준일 (예 "2026-12-15") |
| target_offsets | Array&lt;Integer&gt; | N | 각 `1` \| `3` \| `7`, 중복 불가, 기본 `[1,3,7]` | 대상 경과일 |
| dry_run | Boolean | N | 기본 false | true 면 발송하지 않고 대상만 계산 |

**Response 200** ✏️ 변경 (미기재: v0 는 "대상 건수 + 메시지 로그" 설명만 있었고 v1 에서 모양 확정)
```json
{
  "base_date": "2026-12-15",
  "target_count": 2,
  "sent_count": 1,
  "logs": [
    {"diary_id": "1b4e28ba-2fa1-11d2-883f-0016d3cca427", "day_offset": 7, "status": "SENT", "message": "태웅님, 울쎄라 시술 7일째예요. 붓기는 좀 어떠세요?"},
    {"diary_id": "2c5f39cb-3fb2-42e3-994f-1127e4ddb538", "day_offset": 3, "status": "SKIPPED_NO_CONSENT"}
  ]
}
```
`status`: `SENT` \| `DRY_RUN` \| `SKIPPED_ALREADY_SENT` \| `SKIPPED_NO_CONSENT`

**오류**: 400, 403 `FORBIDDEN`

#### 7-2 POST /aicc/inbound-webhook 🤖 mock ✏️ 변경 (B-12, D-9)
**Method / URI**: `POST /aicc/inbound-webhook` (AICC 업체 → 우리 서버)

**설명**: 환자 답장 분류(Triage) + 병원 에스컬레이션.
- **인증**: Bearer 토큰 대신 서명 헤더를 씁니다. `X-Webhook-Signature = hex(HMAC-SHA256(secret, "{X-Webhook-Timestamp}.{raw body}"))`. 타임스탬프가 5분보다 오래됐거나 서명이 다르면 `403 FORBIDDEN`. 같은 `external_message_id` 는 한 번만 처리합니다(멱등).
- **안전 규칙**: 레드 플래그(수포, 고열, 심한 통증 등)가 하나라도 있으면 AI 자동 답변을 막고 에스컬레이션. 분류가 애매하면 안전한 쪽(에스컬레이션)으로 보냅니다.
- **구현 초기(mock)**: 키워드 목록 일치만으로 분류합니다 (LLM 없음).

**Request** (Header + JSON)

| 필드명 | 타입 | 필수 | 제약조건 | 설명 |
|---|---|---|---|---|
| X-Webhook-Signature (header) | String | Y | hex HMAC-SHA256 | 서명 ✏️ 변경 (B-12) |
| X-Webhook-Timestamp (header) | Integer | Y | Unix 초, 5분 이내 | 재전송 공격 방지 ✏️ 변경 (B-12) |
| external_message_id | String | Y | 1~100자 | AICC 업체의 메시지 id (중복 방지) ✏️ 변경 (B-13) |
| diary_id | String (uuid) | Y | UUID | 대상 다이어리 |
| patient_message | String | Y | 1~2000자 | 환자 답장 원문 (서버 로그에 남기지 않음) |
| received_at | String (date-time) | N | ISO 8601 | 업체가 받은 시각 ✏️ 변경 (B-13) |

```json
{
  "external_message_id": "aicc-msg-20261210-0001",
  "diary_id": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
  "patient_message": "어제 시술받은 부위에 물집(수포)이 올라오고 너무 화끈거려요.",
  "received_at": "2026-12-10T08:12:00+09:00"
}
```

**Response 200** ✏️ 변경 (B-4: `ticket_id` UUID)
```json
{
  "triage_status": "CRITICAL_ESCALATION",
  "detected_red_flags": ["물집(수포)", "화끈거림"],
  "ai_auto_reply_allowed": false,
  "patient_reply": "말씀해주신 수포 증상은 의료진 확인이 필요합니다. AI 자동 안내를 중단하고 시술 병원 전담 데스크로 증상 요약을 즉시 전달했습니다.",
  "escalation_ticket": {
    "ticket_id": "4d6e8f0a-2b4c-4e6f-8a0b-2c4e6f8a0b1c",
    "clinic_name": "강남 A의원",
    "priority": "URGENT"
  }
}
```

| 응답 필드 | 값 |
|---|---|
| triage_status | `NORMAL` \| `WATCH` \| `CRITICAL_ESCALATION` ✏️ 변경 (미기재: v0 예시는 `CRITICAL_ESCALATION` 만) |
| escalation_ticket | 에스컬레이션이 없으면 `null` |
| escalation_ticket.priority | `URGENT` \| `HIGH` \| `NORMAL` |

**오류**: 400, 403 `FORBIDDEN`, 404

---

## 부록: spec-changes.md 에 아직 없는 변경

openapi.yaml 에는 반영돼 있지만 [spec-changes.md](spec-changes.md) 에 항목이 없는 것들입니다 (본문에 "✏️ 변경 (미기재)" 로 표시). 대부분 v0 가 말로만 설명한 응답을 모양으로 확정한 것이고, 동작을 바꾼 것은 ★ 표시입니다.

| API | 내용 |
|---|---|
| 2-1 | ★ POST 응답이 장기 기억 전체(`histories` 포함)를 돌려줌. 이력에 `source: MANUAL \| DIARY`, `diary_status`, `catalog_name` |
| 3-1 | `checkup_markers` 에 `checkpoint_id`, `day_offset` 추가. `to` 는 `from` 부터 최대 62일 |
| 4-1 | 응답에 `expires_at` 추가 (의미 설명 없음) |
| 4-2 | ★ 층별 시술 깊이 `depth: "4.5mm"`(문자열) → `depth_mm: 4.5`(숫자). 리포트에 `session_id`, `created_at`, `downtime_conflicts[].schedule_id` 추가. `agent_status.step`, `price_analysis.verdict`(`CHEAP`/`REASONABLE`/`EXPENSIVE`/`UNKNOWN`), `risk_level`(`SAFE`/`CAUTION`/`HIGH_RISK`) 값 목록 확정 |
| 4-3 | 요청에 `force_refresh` 추가. 응답 모양 확정 (`clinic_id`, `discarded_sentence_count`, `from_cache`, `expires_at`) |
| 5-1, 5-3 | 응답 모양 확정. 5-1 에 `limit`/`cursor` (decisions.md D-15) |
| 5-4 | 응답에 `checkpoint_id`, `captured_at`, `photo_purged`, `vision_verdict.model_version` 추가. 409 응답 추가 (조건 설명 없음) |
| 6-6 | 응답 모양 확정 (`deleted`, `deleted_file_count`, `unlinked_providers`) |
| 7-1 | 응답 모양 확정 (`target_count`, `sent_count`, `logs[].status`). `AICC_CONTACT` 동의 조건 추가 |
| 7-2 | `triage_status` 값 목록 확정 (`NORMAL`/`WATCH`/`CRITICAL_ESCALATION`) |

openapi.yaml 안에서 확인이 필요한 점

- 3-5 `PATCH /schedules/{schedule_id}`: 설명은 "부분 수정" 인데 스키마는 `title`, `event_date`, `importance` 가 필수입니다.
- `INTERNAL_ERROR`, `AI_UNAVAILABLE`: 오류 코드는 있지만 어느 API 가 어떤 HTTP 상태로 돌려주는지 정의가 없습니다.
- 5-4 경과 사진 업로드: review.md R-6 은 요청 한도(게스트 10회/시간, 회원 30회/시간)를 제안하지만 openapi.yaml 에는 `x-rate-limit` 과 429 응답이 없습니다.
- openapi.yaml 첫 설명은 게스트 허용 API 를 "채팅, `/auth/me`" 라고 적었지만, 실제로는 동의 API(6-7, 6-8)도 `x-guest-allowed: true` 입니다 (decisions.md D-1 과는 일치).
