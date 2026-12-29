# 명세 v0 → 설계안 변경 기록

원래 명세: [spec-v0-original.md](spec-v0-original.md) · 새 설계: [openapi.yaml](openapi.yaml) · 결정 이유: [decisions.md](decisions.md)

변경마다 **원래 명세 / 수정 후 / 왜 바꿔야 했나** 를 적었습니다. 앞쪽 A 는 오너가 확인한 네 가지 결정에서 나온 변경,
뒤쪽 B 는 명세 안의 불일치를 고치거나 말로만 있던 응답 모양을 확정한 것, C 는 빠져 있어서 새로 제안한 API 입니다.

---

## A. 네 가지 결정에서 나온 변경

### A-1. 게스트 토큰 발급 API 삭제 → Supabase 익명 로그인
| | 내용 |
| --- | --- |
| 원래 명세 | `POST /auth/guest` → 우리 서버가 24시간 게스트 JWT 와 `guest_session_id: "gsess_99102a"` 발급 |
| 수정 후 | API 없음. 프론트가 `supabase.auth.signInAnonymously()` 호출. 토큰의 `is_anonymous: true` 로 게스트 판별 |
| 왜 바꿔야 했나 | 로그인은 이미 Supabase 가 하고 있습니다. 게스트 토큰을 우리 서버가 따로 만들면 백엔드가 **두 종류의 JWT**(Supabase 것, 우리 것)를 검증해야 하고, 서명키도 우리가 따로 관리해야 합니다. 익명 로그인은 Supabase 가 회원과 똑같은 토큰을 주므로 검증 코드가 하나로 끝나고, 로그인 시 자동 병합(A-3)도 됩니다. |

### A-2. 소셜 로그인 API 삭제 → Supabase 가 처리
| | 내용 |
| --- | --- |
| 원래 명세 | `POST /auth/oauth/{provider}` (body: `authorization_code`, `redirect_uri`, `guest_session_id`) → 우리 서버가 `access_token`, `refresh_token` 발급 |
| 수정 후 | API 없음. 프론트가 `linkIdentity`(게스트였을 때) 또는 `signInWithOAuth`(처음부터 로그인)를 부르고, 토큰은 Supabase 가 발급·갱신 |
| 왜 바꿔야 했나 | 카카오/구글 인가 코드 교환, 토큰 발급, refresh token 저장·회전은 Supabase 가 이미 하고 있습니다(현재 main 에서 동작 중). 같은 일을 우리 서버가 또 하면 코드와 보안 위험만 늘어납니다. |

### A-3. 게스트 데이터 병합 → 대부분 자동, 예외만 새 API
| | 내용 |
| --- | --- |
| 원래 명세 | 1-2 에 `guest_session_id` 를 넘기면 서버가 비회원 상담·임시 리포트를 회원 계정으로 병합, 응답 `guest_data_merged: true` |
| 수정 후 | ① 기본: `linkIdentity` 는 **user id 가 그대로**라 병합 작업 자체가 없음. ② 예외: 이미 가입된 계정으로 로그인해 id 가 바뀌면 `POST /auth/merge-guest` (body: `guest_access_token`) |
| 왜 바꿔야 했나 | `guest_session_id` 만 받고 병합하면 남의 게스트 id 를 넣어 남의 상담 내역을 가져갈 수 있습니다. 새 API 는 **게스트 토큰**으로 "그 게스트 본인" 임을 증명받습니다. 그리고 대부분은 id 가 같아서 병합이 필요 없습니다. |

### A-4. 게스트 데이터 보관 방식 명시
| | 내용 |
| --- | --- |
| 원래 명세 | "24시간 임시 JWT" 만 있고, 게스트 채팅을 어디에 얼마나 두는지 없음 |
| 수정 후 | 게스트 채팅·리포트·첨부를 서버(DB/Storage)에 **익명 사용자 id 로 저장**. 만든 지 24시간 지나면 배치가 삭제 (`list_stale_guest_users()`) |
| 왜 바꿔야 했나 | 서버에 있어야 로그인 시 자동 병합이 됩니다. 그런데 Supabase 는 익명 사용자를 자동으로 지우지 않으므로 정리 규칙이 없으면 데이터가 계속 쌓입니다. |

### A-5. 이메일 로그인 유지
| | 내용 |
| --- | --- |
| 원래 명세 | 로그인 수단: 카카오 / 구글 (`provider: kakao | google`) |
| 수정 후 | 카카오 / 구글 / **이메일 로그인 링크**. 마이페이지 `auth_providers` 에 `EMAIL` 추가 |
| 왜 바꿔야 했나 | 이미 main 에 구현돼 있고, 카카오·구글 계정이 없는 사용자도 가입할 수 있어야 합니다. |

### A-6. AI 가 필요한 API 는 구현 초기에 mock
| | 내용 |
| --- | --- |
| 원래 명세 | 4-2 채팅 스트림, 4-3 병원 태그 추출, 5-4 Vision 판독, 7-1/7-2 AICC 가 실제 AI 동작을 전제 |
| 수정 후 | 응답 모양은 그대로. 구현 초기에는 같은 모양의 **고정 응답**을 돌려주고 저장은 실제로 함. openapi.yaml 에 `x-ai-stub: true` 표시 |
| 왜 바꿔야 했나 | LLM 공급자와 키가 아직 정해지지 않았습니다. 응답 모양을 먼저 고정하면 프론트와 데이터 기능은 지금 만들 수 있고, 나중에 AI 내부만 갈아 끼우면 됩니다 (decisions.md D-4). |

---

## B. 명세 안의 불일치 수정

### B-1. 엔드포인트 개수
| | 내용 |
| --- | --- |
| 원래 명세 | "총 22개" / "세부 번호 기준 총 26개" 가 함께 적혀 있음 |
| 수정 후 | 원래 표는 **26개**가 맞음. 설계안: 26 − 2(A-1, A-2 삭제) + 9(C 의 제안 API, merge-guest 포함) = **33개** |
| 왜 바꿔야 했나 | 표를 세어 보면 3+3+4+3+5+6+2 = 26 입니다. 22 는 이전 버전 숫자로 보입니다. |

### B-2. 채팅 API 번호 뒤바뀜
| | 내용 |
| --- | --- |
| 원래 명세 | 요약 표: 4-1 = `/chat/stream`, 4-2 = `/chat/attachments` / 상세: 4-1 = `/chat/attachments`, 4-2 = `/chat/stream` |
| 수정 후 | **4-1 = `/chat/attachments`, 4-2 = `/chat/stream`** (상세 쪽 기준). openapi.yaml 의 `x-spec-id` 로 표시 |
| 왜 바꿔야 했나 | 사진을 먼저 올리고(4-1) 그 id 로 채팅(4-2)하는 실제 사용 순서와 맞습니다. 번호가 두 개면 대화할 때 헷갈립니다. |

### B-3. 토큰 서명 방식
| | 내용 |
| --- | --- |
| 원래 명세 | 우리 서버가 JWT 를 발급하는 구조 (대칭키 HS256 서명이 일반적) |
| 수정 후 | Supabase 가 **ES256**(비대칭)으로 서명, 백엔드는 JWKS 공개키로 검증만 (현재 `backend/app/auth.py` 와 동일) |
| 왜 바꿔야 했나 | 대칭키는 검증하는 쪽도 발급 비밀키를 가져야 해서 유출되면 누구나 토큰을 만들 수 있습니다. 비대칭은 공개키만 있으면 검증되고 비밀키는 Supabase 밖으로 나오지 않습니다. |

### B-4. ID 형식
| | 내용 |
| --- | --- |
| 원래 명세 | `usr_7721`, `diary_501`, `sch_8821`, `rep_3091`, `mem_usr_7721`, `gsess_99102a` 처럼 접두어 + 짧은 번호 |
| 수정 후 | 모든 ID 는 **UUID** (`7c9e6679-7425-40de-944b-e07fc1f90ae7`). `memory_profile_id`, `guest_session_id` 는 삭제 |
| 왜 바꿔야 했나 | Supabase 사용자 id 가 uuid 라 RLS(`auth.uid() = user_id`)와 바로 맞습니다. 짧은 번호는 다른 사람 id 를 추측하기 쉽습니다. 장기 기억은 사용자당 하나라 별도 id 가 필요 없습니다. (접두어를 원하면 decisions.md D-5) |

### B-5. "Presigned URL" → Supabase 서명 URL
| | 내용 |
| --- | --- |
| 원래 명세 | "10분 만료 Presigned URL", 예시 주소 `storage.afterderma.io/signed/...`, 프로필은 `cdn.afterderma.io/profiles/usr_7721.webp` (공개 CDN) |
| 수정 후 | Supabase Storage `createSignedUrl(path, 600)` 로 만든 **서명 URL**. 프로필 이미지도 비공개 버킷 + 서명 URL. 마이페이지에 `signed_url_ttl_seconds: 600` |
| 왜 바꿔야 했나 | Presigned URL 은 AWS S3 용어입니다. 공개 CDN 주소는 id 만 알면 누구나 볼 수 있어 비공개 원칙과 맞지 않습니다. 주소 형태는 Supabase 가 정하므로 우리 도메인 예시는 쓸 수 없습니다. |

### B-6. Base URL 과 서버 주소
| | 내용 |
| --- | --- |
| 원래 명세 | `https://api.afterderma.io/api/v1` 하나 |
| 수정 후 | 로컬 `http://localhost:8000/api/v1` + 운영 `https://api.afterderma.io/api/v1`(도메인 미확정). 현재 백엔드의 `/me` 는 `/api/v1/auth/me` 로 옮길 예정, `/health` 는 그대로 |
| 왜 바꿔야 했나 | 지금 백엔드는 `/api/v1` 접두어 없이 `/me` 를 제공합니다. 도메인 소유 여부도 확인이 필요합니다 (review.md 질문). |

### B-7. 회복 계수 필드 이름
| | 내용 |
| --- | --- |
| 원래 명세 | 2-1 응답은 `updated_recovery_factor`, 2-2·6-1 은 `personal_recovery_factor` |
| 수정 후 | 모두 **`personal_recovery_factor`** |
| 왜 바꿔야 했나 | 같은 값의 이름이 둘이면 프론트가 두 번 처리해야 합니다. |

### B-8. "어떤 이력 때문인지" 를 문자열 → 구조
| | 내용 |
| --- | --- |
| 원래 명세 | `caused_by_history: "슈링크 (2026-05-10)"`, `matched_past_item: "슈링크 (2026-05)"` |
| 수정 후 | `caused_by: { history_id, procedure_name, performed_at }`, `memory_warnings[].matched_history_id` 추가 |
| 왜 바꿔야 했나 | 문자열은 눌러서 해당 이력으로 이동할 수 없고, 날짜 형식도 둘이 다릅니다. |

### B-9. 6-2 프로필 수정에서 이메일 제외
| | 내용 |
| --- | --- |
| 원래 명세 | `PATCH /users/me/profile` 에 `email` 포함 |
| 수정 후 | `nickname`, `profile_image`, `reset_default_image` 만. 이메일은 프론트가 `supabase.auth.updateUser({ email })` |
| 왜 바꿔야 했나 | 로그인 이메일은 Supabase Auth 가 주인입니다. 확인 메일 없이 바꾸면 계정 탈취에 쓰일 수 있어서 Supabase 의 확인 절차를 거쳐야 합니다. |

### B-10. 오류 코드 보강
| | 내용 |
| --- | --- |
| 원래 명세 | 6개 (`INVALID_PARAMETER`, `TOKEN_EXPIRED`, `GUEST_ACCESS_DENIED`, `RESOURCE_NOT_FOUND`, `IMAGE_QUALITY_TOO_LOW`, `EXTERNAL_CRAWL_TIMEOUT`) |
| 수정 후 | 18개. 추가: `UNAUTHORIZED`(토큰 없음), `CONSENT_REQUIRED`, `FORBIDDEN`(웹훅 서명 오류), `DIARY_ALREADY_SETTLED`, `HISTORY_MANAGED_BY_DIARY`, `PAYLOAD_TOO_LARGE`, `UNSUPPORTED_MEDIA_TYPE`, `RATE_LIMITED`, `GUEST_TOKEN_INVALID`, `NOT_IMPLEMENTED`, `AI_UNAVAILABLE`, `INTERNAL_ERROR`. 오류 본문에 `request_id` 추가. HTTP 상태: `INTERNAL_ERROR` = **500**(모든 API), `AI_UNAVAILABLE` = **503**(AI 를 쓰는 4-2, 4-3, 5-4, 7-1, 7-2. 4-2 는 스트림 시작 후에는 SSE `error` 이벤트) |
| 왜 바꿔야 했나 | 10MB 초과 파일, 요청 폭주, 이미 정산된 다이어리 재정산 같은 흔한 상황에 쓸 코드가 없었습니다. `request_id` 는 사용자 문의가 오면 서버 로그를 찾는 데 씁니다. |

### B-11. SSE 이벤트 보강
| | 내용 |
| --- | --- |
| 원래 명세 | 6종 (`session_init`, `agent_status`, `slot_elicitation`, `ui_quote_report`, `message_delta`, `done`). `slot_elicitation` 은 "칩 배열" 이라고만 되어 있음 |
| 수정 후 | 7종 (`error` 추가). `slot_elicitation` 모양 확정: `{slot, question, options:[{label, value}], allow_free_text}`. 요청에 `quick_reply_value` 추가. 리포트에 `disclaimer`(의료 면책 문구) 추가 |
| 왜 바꿔야 했나 | 스트림 중간에 LLM 이 실패하면 HTTP 상태코드는 이미 200 으로 나간 뒤라 오류를 알릴 방법이 이벤트밖에 없습니다. |

### B-12. 웹훅·크론 인증
| | 내용 |
| --- | --- |
| 원래 명세 | 7-2 는 `X-Webhook-Secret` 헤더, 7-1(발송 트리거)은 인증 방식 없음 |
| 수정 후 | 7-2: HMAC 서명 + 타임스탬프 + `external_message_id` 로 중복 방지. 7-1 과 4-3: `X-Service-Secret` (서버 내부용) |
| 왜 바꿔야 했나 | 7-1 에 인증이 없으면 누구나 해피콜을 대량 발송시킬 수 있습니다. 고정 비밀값 헤더는 한 번 새면 영원히 재사용되지만, 서명은 본문과 시각이 묶여 있어 재전송·변조를 막습니다. |

### B-13. 기타 작은 수정
| 원래 명세 | 수정 후 | 왜 |
| --- | --- | --- |
| 3-1 응답 `"month": "2026-12"` | `from`, `to` 를 그대로 돌려줌 | 요청이 날짜 범위인데 응답이 "월" 이라 범위가 달이 넘어가면 맞지 않음 |
| 6-1 `oauth_provider: "KAKAO"` (하나) | `auth_providers: ["KAKAO", "EMAIL"]` (배열) | linkIdentity 로 여러 로그인 수단이 한 계정에 붙을 수 있음 |
| 6-1 `encryption_mode: "PRIVATE_SIGNED_URL_10MIN"` | `signed_url_ttl_seconds: 600` + `consents` | 문자열 상수보다 숫자가 명확. 동의 현황 표시 필요 |
| 6-3 응답 `{"updated": true, "updated_at"}` | 수정 후 전체 값 + `updated_at` | 화면이 다시 조회하지 않아도 됨 |
| 6-4 내보내기에 사진 포함 여부 불명 | 텍스트만, 사진 제외. PDF 는 1차 범위 밖(501) | 파일 크기와 유출 위험 |
| 5-2 응답 "필수 촬영 체크포인트" | `checkpoints: [{checkpoint_id, day_offset, due_date, label, completed}]` | 모양이 정해져 있지 않았음 |
| 5-5 응답 설명만 있음 | `monthly_cost`, `cost_per_shot`, `efficiency_summary`, `memory_synced`, `history_id`, `personal_recovery_factor` | 모양이 정해져 있지 않았음 |
| 7-2 body `{diary_id, patient_message}` | `external_message_id`, `received_at` 추가 | 같은 답장이 두 번 와도 티켓이 두 번 생기지 않게 |

### B-14. 요청 한도(429) 명시
| | 내용 |
| --- | --- |
| 원래 명세 | 요청 한도 없음 |
| 수정 후 | `x-rate-limit` + `429 RATE_LIMITED`(`Retry-After` 헤더): 4-1 첨부 게스트 10회/시간·회원 30회/시간, 4-2 채팅 게스트 20턴/일·회원 100턴/일, **5-4 경과 사진 회원 30회/시간** |
| 왜 바꿔야 했나 | 채팅은 LLM 비용, 사진 업로드는 저장 용량과 Vision 비용이 요청 수에 비례합니다 (review.md R-6). 5-4 는 회원 전용이라 게스트 한도는 없습니다. |

### B-15. 2-1 POST 응답 = 장기 기억 전체
| | 내용 |
| --- | --- |
| 원래 명세 | `saved_count`, `updated_recovery_factor`, `caution_principles`, `active_cooltimes` 만 |
| 수정 후 | 2-2 와 같은 모양(`personal_recovery_factor`, `caution_principles`, `active_cooltimes`, `histories`) + `saved_count`. 이력에 `source: MANUAL \| DIARY`, `diary_status`, `catalog_name`(표준 이름 매핑 결과, 실패 시 null) |
| 왜 바꿔야 했나 | 저장 직후 화면이 2-2 를 다시 부르지 않아도 되고, 두 API 의 응답을 한 모양으로 처리할 수 있습니다. `source` 는 2-3 에서 지울 수 있는 이력(MANUAL)과 다이어리가 관리하는 이력(DIARY)을 나누는 데 씁니다 (review.md Q-9). |

### B-16. 3-1 촬영 마커와 조회 범위
| | 내용 |
| --- | --- |
| 원래 명세 | `checkup_markers: [{diary_id, date, label, completed}]`, 조회 범위 제한 없음 |
| 수정 후 | `checkpoint_id`, `day_offset` 추가. `to` 는 포함(inclusive), `from` 부터 최대 62일 |
| 왜 바꿔야 했나 | 마커를 누르면 해당 촬영(5-4)으로 바로 가야 하는데 날짜만으로는 어느 체크포인트인지 알 수 없습니다. 범위 제한이 없으면 한 번에 몇 년치를 계산하게 됩니다 (월간 그리드 + 앞뒤 주 = 최대 62일). |

### B-17. 4-1 첨부 응답에 `expires_at`
| | 내용 |
| --- | --- |
| 원래 명세 | `{attachment_id, preview_url}` |
| 수정 후 | `expires_at` 추가: `preview_url` 서명 URL 의 만료 시각 (발급 후 10분) |
| 왜 바꿔야 했나 | 서명 URL 은 10분 뒤 깨집니다(B-5). 프론트가 만료 전에 미리보기를 다시 받을지 판단할 수 있어야 합니다. |

### B-18. 4-2 견적 리포트 필드 정리
| | 내용 |
| --- | --- |
| 원래 명세 | 층별 시술 `depth: "4.5mm"`(문자열). 리포트에 id 외 메타 정보 없음. `step`, `verdict`, `risk_level` 은 예시값 하나씩만 |
| 수정 후 | `depth_mm: 4.5`(숫자). 리포트에 `session_id`, `created_at`, `downtime_conflicts[].schedule_id` 추가. 값 목록 확정: `agent_status.step` = `READING_ATTACHMENT \| MAPPING_PROCEDURES \| CRAWLING_CLINIC_ENV \| CHECKING_MEMORY \| CHECKING_SCHEDULE \| WRITING_REPORT`, `price_analysis.verdict` = `CHEAP \| REASONABLE \| EXPENSIVE \| UNKNOWN`, `risk_level` = `SAFE \| CAUTION \| HIGH_RISK`. 시세를 모르면 금액·비율은 null |
| 왜 바꿔야 했나 | 단위가 붙은 문자열은 프론트가 깊이 막대를 그리려면 다시 파싱해야 합니다. 리포트를 4-6 으로 다시 볼 때 어느 대화에서 언제 만들었는지 필요하고, 충돌 일정을 눌러 캘린더로 가려면 `schedule_id` 가 필요합니다. `UNKNOWN` 은 지역 시세 데이터가 없을 때 쓰는 값입니다 (review.md Q-4). |

### B-19. 4-3 병원 태그 추출 요청/응답 모양
| | 내용 |
| --- | --- |
| 원래 명세 | body `{clinic_name, region_hint}` → "운영 환경 태그 + 캐시 만료(TTL 7일)" 설명만 |
| 수정 후 | 요청에 `force_refresh`(기본 false). 응답 `{clinic_id, clinic_name, tags, discarded_sentence_count, from_cache, expires_at}` |
| 왜 바꿔야 했나 | 관리자가 캐시를 무시하고 다시 수집할 수단이 필요합니다. 버린 문장 수와 캐시 여부는 가드레일이 동작했는지 확인하는 데 씁니다. |

### B-20. 5-1 / 5-3 다이어리 응답 모양
| | 내용 |
| --- | --- |
| 원래 명세 | 5-1 "필터 칩 카운트, 썸네일, 완화율, 가성비 요약", 5-3 "모든 체크포인트 이미지 + 일자별 Vision 판독" 설명만 |
| 수정 후 | 5-1: `{counts:{ALL, IN_RECOVERY, SETTLED}, items, next_cursor}` + `limit`/`cursor` (decisions.md D-15). 5-3: 다이어리 정보 + `procedures` + `checkpoints[]`(각 체크포인트의 `latest_checkup`) + `settlement`(정산 전 null) |
| 왜 바꿔야 했나 | 모양이 정해져 있지 않았습니다. 체크포인트마다 최신 촬영을 붙여 두면 슬라이더 좌/우를 바꿀 때 추가 호출이 없습니다. |

### B-21. 5-4 촬영 응답 필드와 409
| | 내용 |
| --- | --- |
| 원래 명세 | `{checkup_id, day_offset, images, vision_verdict}` |
| 수정 후 | `checkpoint_id`, `captured_at`, `photo_purged`(6-5 로 사진만 파기됨), `vision_verdict.model_version`(mock 은 `mock-v0`) 추가. 이미 정산된 다이어리에 촬영하면 `409 DIARY_ALREADY_SETTLED` |
| 왜 바꿔야 했나 | 사진을 파기해도 판독 텍스트는 남으므로 화면이 "사진 없음" 을 표시할 근거가 필요합니다. `model_version` 은 mock 결과와 실제 AI 결과를 구분합니다 (decisions.md D-4). 정산 후 촬영은 정산 결과와 맞지 않게 됩니다. |

### B-22. 6-6 탈퇴 응답 모양
| | 내용 |
| --- | --- |
| 원래 명세 | "DB cascade 삭제 + 스토리지 즉시 파기 + 소셜 연결 해제 결과" 설명만 |
| 수정 후 | `{deleted: true, deleted_file_count, unlinked_providers}` |
| 왜 바꿔야 했나 | 모양이 정해져 있지 않았습니다. 파기 건수와 해제된 로그인 수단을 사용자에게 보여 줄 수 있습니다. |

### B-23. 7-1 해피콜 트리거 응답과 발송 조건
| | 내용 |
| --- | --- |
| 원래 명세 | "대상 건수 + 메시지 로그" 설명만. 발송 조건은 `aicc_outbound_happycall=true` |
| 수정 후 | 응답 `{base_date, target_count, sent_count, logs:[{diary_id, day_offset, status, message}]}`, `status` = `SENT \| DRY_RUN \| SKIPPED_ALREADY_SENT \| SKIPPED_NO_CONSENT`. 발송 조건에 `AICC_CONTACT` 동의 추가, 같은 (다이어리, day_offset) 은 하루 한 번만 |
| 왜 바꿔야 했나 | 크론이 두 번 돌아도 두 번 보내지 않아야 하고, 왜 안 보냈는지 로그로 알 수 있어야 합니다. 연락은 별도 동의가 필요합니다 (review.md R-1, R-4). |

### B-24. 7-2 분류 결과 값 목록
| | 내용 |
| --- | --- |
| 원래 명세 | 예시 `triage_status: "CRITICAL_ESCALATION"` 하나 |
| 수정 후 | `triage_status` = `NORMAL \| WATCH \| CRITICAL_ESCALATION`, `escalation_ticket` 은 에스컬레이션이 없으면 null, `priority` = `URGENT \| HIGH \| NORMAL` |
| 왜 바꿔야 했나 | 정상 답장과 지켜볼 답장도 같은 API 로 오므로 값 목록이 있어야 프론트와 AICC 업체가 분기할 수 있습니다. |

---

## C. 새로 제안한 API (`x-status: proposed`)

명세에는 없지만 화면을 만들려면 필요해 보이는 것들입니다. 필요 없으면 빼도 됩니다.

| API | 왜 필요한가 |
| --- | --- |
| `POST /auth/merge-guest` | A-3 의 예외 경우 |
| `PATCH /schedules/{id}` | 일정 수정 수단이 없음 (지우고 다시 만들어야 함) |
| `GET /chat/sessions`, `GET /chat/sessions/{id}/messages` | 새로고침하면 대화가 사라짐. 로그인 후 게스트 때 대화를 다시 볼 수단이 없음 |
| `GET /quote-reports/{id}` | 홈 배너의 "최근 검증 견적" 을 눌렀을 때 보여 줄 API 가 없음 |
| `GET /users/me/consents`, `POST /users/me/consents` | 얼굴 사진·건강 정보 별도 동의를 받고 기록할 곳이 없음 (review.md R-1) |
| `GET /notifications`, `POST /notifications/read` | `unread_notification_count` 는 있는데 알림을 보거나 읽음 처리할 API 가 없음 |
