# 테이블 정리 (23개 + AI 지식 베이스 2개)

> 스키마 원본: [`supabase/migrations/20261229000000_init.sql`](../../supabase/migrations/20261229000000_init.sql) · 관계도: [erd.md](erd.md)
> 쿼리 목록: [queries.md](queries.md) · 성능 실측: [performance.md](performance.md)
> 기준: `main` 의 백엔드 코드(`backend/app/routers/*.py`, `catalog.py`, `ratelimit.py`). 2027-01-01 시점.

## 읽는 법

- **쓰는 주체**
  - `사용자(RLS)` = 백엔드가 **사용자 토큰**으로 PostgREST 를 부른다. DB 가 RLS 정책(`auth.uid() = user_id`)으로 본인 행만 허용한다.
    백엔드 코드에 버그가 있어도 남의 행은 DB 가 막아 준다.
  - `서버(service role)` = 백엔드가 **비밀 키**로 부른다. RLS 를 건너뛰므로 코드가 `user_id` 를 직접 넣는다.
    "AI 가 만든 값" 이나 "사용자가 고치면 안 되는 값" 에만 쓴다.
  - `트리거` = 회원 가입(`auth.users` insert) 때 DB 함수 `handle_new_user()` 가 자동으로 만든다.
- **API** = 그 테이블을 실제로 읽거나 쓰는 엔드포인트. `/api/v1` 접두어는 생략했다.
- ⚠️ = **아직 아무 API 도 안 쓰는** 테이블/컬럼. 지우자는 뜻이 아니라 "기능이 붙기 전까지는 비어 있다" 는 표시다.
  이번 작업에서는 **아무것도 지우지 않았다** (후보만 적었다).

## 한눈에 보기

| 묶음 | 테이블 | API 가 쓰나 |
| --- | --- | --- |
| 참조 데이터 | `procedure_principles`, `procedure_catalog`, `cooltime_rules` | ✅ 읽기 |
| 참조 데이터 | `clinics`, `clinic_env_caches` | ⚠️ 안 씀 |
| 회원 | `profiles`, `skin_preferences`, `user_consents` | ✅ |
| 회원 | `notification_settings` | ⚠️ 안 씀 (가입 때 행만 생김) |
| 채팅 | `chat_sessions`, `chat_messages`, `chat_attachments`, `quote_reports` | ✅ 가장 바쁨 |
| 다이어리 | `diaries`, `diary_procedures`, `diary_checkpoints`, `diary_checkups`, `vision_verdicts` | ✅ |
| 기억 | `memory_histories` | ✅ (정산 때 생성) |
| 기억 | `schedules` | 🔸 읽기만 함 (쓰는 API 가 없어 항상 비어 있음) |
| 알림·AICC | `notifications` | 🔸 개수 세기만 함 (쓰는 곳이 없어 항상 0) |
| 알림·AICC | `aicc_logs`, `escalation_tickets` | ⚠️ 안 씀 |
| AI 지식 (검토 중 마이그레이션) | `knowledge_documents`, `knowledge_chunks` | ✅ `AI_PROVIDER=gemini` 일 때 검색 RPC 로 읽기 |

---

## 1. 참조 데이터 (공용, 행이 수십 개)

모든 로그인 사용자(게스트 포함)가 **읽기만** 한다. 쓰기는 마이그레이션 시드나 관리자(service role)만.

| 테이블 | 한 줄 목적 | 주요 컬럼 | 관계 | 쓰는 주체 | API |
| --- | --- | --- | --- | --- | --- |
| `procedure_principles` | 시술 "원리" (HIFU, 필러 …). 다운타임·피부층 계산 단위 | `code`(PK), `skin_layer`, `downtime_days_min/max` | ← catalog, cooltime_rules | 시드 | 채팅 턴, 다이어리 생성/상세/촬영/정산 (`Catalog.load`) |
| `procedure_catalog` | 제품 이름("슈링크")을 표준 이름·원리로 매핑 | `canonical_name`(unique), `principle_code`, `aliases[]` | → principles | 시드 | 위와 같음 |
| `cooltime_rules` | 원리 A 다음 원리 B 까지 최소 며칠 | PK `(from, to)`, `min_interval_days` | → principles ×2 | 시드 | 채팅 턴만 (`with_rules=True`) |
| `clinics` ⚠️ | 병원 마스터 | `name`+`region` unique | ← quote_reports, diaries, escalation_tickets | — | 없음. `quote_reports.clinic_id`, `diaries.clinic_id` 를 코드가 한 번도 채우지 않는다 (병원 이름은 `clinic_name` 텍스트로만 저장) |
| `clinic_env_caches` ⚠️ | 병원 리뷰에서 뽑은 운영 환경 태그 캐시(7일) | `tags[]`, `expires_at` | → clinics 1:1 | — | 없음 (크롤링 배치가 아직 없음) |

> 참고: 카탈로그 매칭은 파이썬 메모리에서 문자열 포함 검사로 한다 (`catalog.py`).
> 그래서 `procedure_catalog_aliases_gin` (별칭 GIN 인덱스)은 **지금은 어떤 쿼리도 쓰지 않는다** (아래 "후보" 참고).

## 2. 회원 (auth.users 와 1:1 또는 1:N)

| 테이블 | 한 줄 목적 | 주요 컬럼 | 관계 | 쓰는 주체 | API |
| --- | --- | --- | --- | --- | --- |
| `profiles` | 닉네임, 프로필 사진 경로, 온보딩 완료 시각 | `id`(PK = user id), `nickname`, `profile_image_path`, `onboarded_at` | auth.users 1:1 | 트리거 (사용자 update 는 `nickname`, `profile_image_path` 만 허용) | `GET /auth/me` 읽기. ⚠️ 수정 API 없음, `onboarded_at` 을 채우는 API 도 없어서 `is_onboarded` 는 항상 false |
| `skin_preferences` | 피부 고민, 통증 민감도, **개인 회복 계수** | `user_id`(PK), `skin_concerns[]`, `pain_sensitivity`, `personal_recovery_factor` | auth.users 1:1 | 트리거 + **서버**(정산 때 `personal_recovery_factor` 갱신, 사용자는 이 컬럼 update 권한 없음) | 채팅 턴·다이어리 상세·정산에서 회복 계수 읽기. ⚠️ `skin_concerns`, `pain_sensitivity` 는 읽고 쓰는 API 없음 |
| `notification_settings` ⚠️ | 알림 수신 동의 스위치 | `user_id`(PK), 불리언 3개 | auth.users 1:1 | 트리거 | 없음 |
| `user_consents` | 동의 기록 (고치지 않고 쌓기만 하는 감사 기록) | `user_id`, `consent_type`, `policy_version`, `granted`, `created_at` | auth.users 1:N | 사용자(RLS, insert 만) | `GET/POST /users/me/consents`, 사진 업로드 전 동의 확인 |

## 3. 채팅 (게스트도 사용)

앱에서 **가장 자주 쓰는** 묶음이다. 채팅 한 턴에 insert 3~4번, select 5~10번이 일어난다.

| 테이블 | 한 줄 목적 | 주요 컬럼 | 관계 | 쓰는 주체 | API |
| --- | --- | --- | --- | --- | --- |
| `chat_sessions` | 대화방 1개 | `user_id`, `title`, `last_turn_index`, `last_message_at` | auth.users 1:N, ← messages/attachments/reports | 사용자(RLS) | `POST /chat/stream`(생성·확인·턴 끝에 update), `GET /chat/sessions`, 메시지 목록 |
| `chat_messages` | 말풍선 1개 (턴마다 USER + ASSISTANT) | `session_id`, `user_id`(중복 저장), `turn_index`, `role`, `content`, `metadata`(jsonb: 슬롯, report_id) | → sessions, → attachments | 사용자(RLS) | `POST /chat/stream`(한도 검사·직전 답변 읽기·insert 2번), 메시지 목록 |
| `chat_attachments` | 견적서 사진 1장 (Storage 경로 + OCR 결과) | `user_id`, `session_id`(업로드 직후 null), `storage_path`, `ocr_result` | → sessions | 사용자(RLS). 파일 자체는 서버 키로 Storage 에 올림 | `POST /chat/attachments`(한도 검사·insert), 채팅 턴(읽기·OCR 저장), 메시지 목록(서명 URL) |
| `quote_reports` | 견적 검증 리포트 (AI 결과 전체는 `payload` jsonb) | `user_id`, `session_id`, `clinic_name`, `quoted_price`, `summary`, `payload` | → sessions, → clinics | 사용자(RLS) | 채팅 턴(insert), 채팅 목록, `GET /quote-reports/{id}`, `GET /auth/me`(최근 1개), 리포트로 다이어리 만들기 |

- `chat_messages.user_id` 는 `session_id` 만 있어도 알 수 있는 값이지만 **일부러 중복 저장**했다.
  RLS 정책이 조인 없이 `user_id = auth.uid()` 로 바로 비교할 수 있고, 한도 검사도 세션을 거치지 않고 셀 수 있다.
- ⚠️ `quote_reports.clinic_id` 는 항상 null, `price_verdict` 는 항상 `'UNKNOWN'` (mock AI 단계). 실제 값은 `payload` 안에 있다.

## 4. 다이어리 (회원 전용)

| 테이블 | 한 줄 목적 | 주요 컬럼 | 관계 | 쓰는 주체 | API |
| --- | --- | --- | --- | --- | --- |
| `diaries` | 시술 1건의 회복 기록 (D+28 에 정산) | `user_id`, `status`(IN_RECOVERY/SETTLED), `performed_at`, `total_paid_cost`, 정산 값들, `monthly_cost` | → quote_reports(`source_report_id`), → clinics | 사용자(RLS) | `GET/POST /diaries`, 상세, 촬영, 정산, `GET /auth/me`(배너), 채팅 턴(회복 중 목록) |
| `diary_procedures` | 다이어리 안의 시술 항목 (여러 개) | `diary_id`, `user_id`, `catalog_id`, `raw_name`, `shot_count`, `price` | → diaries, → catalog | 사용자(RLS) | 다이어리 생성(insert), 상세, 촬영(원리 찾기), 정산, 채팅 턴 |
| `diary_checkpoints` | 필수 촬영일 4개 (D-0, D+1, D+4, D+28) | `diary_id`, `day_offset`, `due_date`, `completed_at` | → diaries, unique(`diary_id`,`day_offset`) | 사용자(RLS) | 다이어리 생성(4행 insert), 상세, 촬영(찾기 + `completed_at` update), `GET /auth/me` |
| `diary_checkups` | 실제 촬영 1장 (재촬영 가능 → 체크포인트당 N장) | `checkpoint_id`, `diary_id`, `user_id`, `day_offset`, `image_path`, `alignment_meta` | → checkpoints, → diaries | 사용자(RLS). 사진 파일은 서버 키로 Storage 업로드 | `POST /diaries/{id}/checkups`(한도 검사·insert·D-0 찾기), 목록 썸네일, 상세 |
| `vision_verdicts` | AI 판독 결과 (촬영과 1:1) | `checkup_id`(PK), `user_id`, `confidence`, `redness_relief_percent` … | → checkups 1:1 | **서버(service role)만** (사용자 쓰기 정책 없음) | 촬영 때 insert, 목록/상세에서 읽기 |

- 중복 저장(의도적): `diary_checkups.diary_id`, `day_offset` 은 `checkpoint_id` 로 찾을 수 있는 값이다.
  다이어리 단위 조회(`where diary_id = ?`)를 조인 없이 하려고 넣었다. `diaries.monthly_cost` 도 `total_paid_cost ÷ expected_duration_months` 로 계산되는 값을 정산 때 저장해 둔 것이다.
- ⚠️ `diary_checkups.normalized_image_path`, `contour_svg_path`, `photo_purged_at` 은 채우는 코드가 없다 (사진 정규화·사진만 파기(6-5) 기능이 아직 없음).
- ⚠️ `diaries.clinic_id` 는 항상 null.

## 5. 기억 (회원 전용)

| 테이블 | 한 줄 목적 | 주요 컬럼 | 관계 | 쓰는 주체 | API |
| --- | --- | --- | --- | --- | --- |
| `memory_histories` | 과거 시술 이력 (AI 가 주의 원리/쿨타임 계산에 씀) | `user_id`, `source`(MANUAL/DIARY), `diary_id`(unique), `catalog_id`, `performed_at`, `actual_downtime_days` | → diaries 1:1(정산분), → catalog | 사용자(RLS) | 정산(upsert), 회복 계수 계산, 다이어리 상세, 채팅 턴(최근 50개). ⚠️ `source='MANUAL'`(온보딩/직접 추가) 을 만드는 API 는 아직 없음 |
| `schedules` 🔸 | 캘린더 일정 (결혼식 등 → 다운타임 경고) | `user_id`, `event_date`, `importance` | auth.users 1:N | 사용자(RLS) 예정 | 채팅 턴에서 "다가오는 일정" 을 **읽기만** 한다. 만드는 API 가 없어서 지금은 항상 빈 결과 |

## 6. 알림 · AICC (회원 전용)

| 테이블 | 한 줄 목적 | 주요 컬럼 | 관계 | 쓰는 주체 | API |
| --- | --- | --- | --- | --- | --- |
| `notifications` 🔸 | 홈 배너의 안 읽은 알림 | `user_id`, `kind`, `read_at`, `diary_id` | → diaries | 서버 예정 (사용자는 `read_at` 만 update 가능) | `GET /auth/me` 가 안 읽은 개수를 센다. 만드는 곳이 없어서 항상 0 |
| `aicc_logs` ⚠️ | 해피콜/문자 대화 기록 (웹훅) | `diary_id`, `direction`, `triage_status`, `external_message_id`(unique) | → diaries | 서버 예정 | 없음 |
| `escalation_tickets` ⚠️ | 위험 신호 → 병원 전달 티켓 | `diary_id`, `aicc_log_id`, `priority`, `status` | → diaries, aicc_logs, clinics | 서버 예정 | 없음 |

## 7. AI 지식 베이스 (공용 참조, `20270102000000_knowledge_base.sql`, 검토 후 적용)

설명: [docs/ai/README.md](../ai/README.md). 로그인 사용자(게스트 포함) 읽기만, 쓰기는 적재 스크립트(service role)만.

| 테이블 | 한 줄 목적 | 주요 컬럼 | 관계 | 쓰는 주체 | API |
| --- | --- | --- | --- | --- | --- |
| `knowledge_documents` | 지식 문서 1개 (`docs/ai/knowledge/*.md` 파일 1개) | `slug`(unique), `principle_code`, `source_urls[]`, `content_hash` | → principles | 서버(`scripts/ingest_knowledge.py`) | 없음 (검색 함수가 조인) |
| `knowledge_chunks` | 문서의 소제목 1개 = 검색·인용 단위 | `section`, `content`, `source_url`(필수), `principle_code`, `tsv`(자동), `embedding vector(1536)` | → documents, → principles | 서버 | RPC `search_knowledge_keyword`, `match_knowledge_chunks` (채팅 턴, gemini 공급자) |

---

## 정리 후보 (지우지 않음, 검토용)

| 후보 | 지금 상태 | 제안 |
| --- | --- | --- |
| `clinics`, `clinic_env_caches` | API 없음, FK 컬럼(`clinic_id`)도 항상 null | 병원 매칭 기능 일정이 없으면 그대로 두되, 만들 때 `clinic_name` 텍스트와 둘 중 하나로 정리 |
| `notification_settings` | 가입 때 행만 생김 | 알림 기능 붙일 때 사용. 그 전까지는 해 없음(행당 수십 바이트) |
| `aicc_logs`, `escalation_tickets` | API 없음 | AICC 연동 때 사용. 인덱스 6개가 있지만 행이 0개라 비용 없음 |
| `schedules`, `notifications` | 읽기만 하고 쓰는 곳이 없음 | 캘린더/알림 API 가 생기면 바로 의미가 생김. 그 전까지 채팅 턴·홈에서 빈 조회 1번씩 |
| `profiles.onboarded_at`, `skin_preferences.skin_concerns/pain_sensitivity` | 쓰는 API 없음 | 온보딩 문진 API 때 사용 |
| `diary_checkups.normalized_image_path/contour_svg_path/photo_purged_at` | 항상 null | 사진 파기(6-5)·정규화 기능 때 사용 |
| `quote_reports.clinic_id/price_verdict` | 항상 null / 'UNKNOWN' | 실제 AI 연결 때 채우거나, `payload` 로 충분하면 컬럼 정리 |
| 인덱스 `procedure_catalog_aliases_gin` | 매칭을 파이썬 메모리에서 해서 안 씀 (13행이라 인덱스 의미도 없음) | DB 검색으로 바꿀 계획이 없으면 제거 후보 |
| 인덱스 `diary_checkups_user_photos_idx` | "저장된 얼굴 사진 수"(6-1) 용. 그 API 가 아직 없음. 새 `(user_id, created_at)` 인덱스가 같은 일을 대신할 수 있음 | 6-1 구현 때 실제 쿼리로 확인하고 정리 |
| 인덱스 `escalation_tickets_open_idx`, `clinic_env_caches_expires_at_idx`, `diary_checkpoints_user_due_idx` | 배치/크론용. 그 배치가 아직 없음 | 배치 만들 때 쿼리 모양에 맞는지 다시 확인 |
