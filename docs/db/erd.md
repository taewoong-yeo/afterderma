# DB 설계 (ERD)

> 실제 SQL: [`supabase/migrations/20261229000000_init.sql`](../../supabase/migrations/20261229000000_init.sql)
> 아직 **호스팅 Supabase 에는 적용하지 않았습니다.** 로컬 Postgres 에서만 검증했습니다 (맨 아래 "검증 방법").
>
> 함께 보기: [tables.md](tables.md) (테이블별 용도·쓰는 API·정리 후보) · [queries.md](queries.md) (앱이 날리는 쿼리와 맞는 인덱스) ·
> [performance.md](performance.md) (인덱스 전/후 실측, 인덱스 추가 마이그레이션 `20270101000000_query_indexes.sql`)

## 한눈에 보기

테이블은 네 묶음입니다.

| 묶음 | 테이블 | 누가 쓰나 |
| --- | --- | --- |
| 참조 데이터 (모두 공용) | `procedure_principles`, `procedure_catalog`, `cooltime_rules`, `clinics`, `clinic_env_caches` | 서버만 쓰고, 로그인 사용자는 읽기만 |
| 회원 기본 | `profiles`, `skin_preferences`, `notification_settings`, `user_consents` | 본인 |
| 채팅 (게스트 허용) | `chat_sessions`, `chat_messages`, `chat_attachments`, `quote_reports` | 본인 (게스트 포함) |
| 회원 전용 기능 | `schedules`, `diaries`, `diary_procedures`, `diary_checkpoints`, `diary_checkups`, `vision_verdicts`, `memory_histories`, `notifications`, `aicc_logs`, `escalation_tickets` | 본인 (게스트 불가) |

```mermaid
erDiagram
    AUTH_USERS ||--|| PROFILES : "1:1"
    AUTH_USERS ||--|| SKIN_PREFERENCES : "1:1"
    AUTH_USERS ||--|| NOTIFICATION_SETTINGS : "1:1"
    AUTH_USERS ||--o{ USER_CONSENTS : "동의 기록"

    AUTH_USERS ||--o{ CHAT_SESSIONS : ""
    CHAT_SESSIONS ||--o{ CHAT_MESSAGES : ""
    CHAT_SESSIONS ||--o{ CHAT_ATTACHMENTS : ""
    CHAT_ATTACHMENTS |o--o{ CHAT_MESSAGES : "첨부"
    CHAT_SESSIONS |o--o{ QUOTE_REPORTS : "리포트"
    CLINICS |o--o{ QUOTE_REPORTS : ""

    AUTH_USERS ||--o{ SCHEDULES : ""

    AUTH_USERS ||--o{ DIARIES : ""
    QUOTE_REPORTS |o--o{ DIARIES : "리포트로 시작"
    CLINICS |o--o{ DIARIES : ""
    DIARIES ||--o{ DIARY_PROCEDURES : "시술 항목"
    PROCEDURE_CATALOG |o--o{ DIARY_PROCEDURES : "표준 이름"
    DIARIES ||--|{ DIARY_CHECKPOINTS : "D-0/D+1/D+4/D+28"
    DIARY_CHECKPOINTS ||--o{ DIARY_CHECKUPS : "촬영(재촬영 가능)"
    DIARY_CHECKUPS ||--o| VISION_VERDICTS : "판독"

    AUTH_USERS ||--o{ MEMORY_HISTORIES : "과거 이력"
    DIARIES |o--o| MEMORY_HISTORIES : "정산 시 생성"
    PROCEDURE_CATALOG |o--o{ MEMORY_HISTORIES : ""

    PROCEDURE_PRINCIPLES ||--o{ PROCEDURE_CATALOG : "원리 > 제품"
    PROCEDURE_PRINCIPLES ||--o{ COOLTIME_RULES : "from / to"

    CLINICS ||--o| CLINIC_ENV_CACHES : "태그 캐시(7일)"

    AUTH_USERS ||--o{ NOTIFICATIONS : ""
    DIARIES ||--o{ AICC_LOGS : "해피콜/답장"
    DIARIES ||--o{ ESCALATION_TICKETS : ""
    AICC_LOGS |o--o{ ESCALATION_TICKETS : ""

    AUTH_USERS {
        uuid id PK "Supabase 가 관리"
        bool is_anonymous "게스트 여부"
    }
    PROFILES {
        uuid id PK,FK
        text nickname
        text profile_image_path
        timestamptz onboarded_at
    }
    SKIN_PREFERENCES {
        uuid user_id PK,FK
        text_arr skin_concerns "최대 3"
        text pain_sensitivity
        numeric personal_recovery_factor "서버만 수정"
    }
    DIARIES {
        uuid id PK
        uuid user_id FK
        text status "IN_RECOVERY / SETTLED"
        date performed_at
        int total_paid_cost
    }
    DIARY_CHECKUPS {
        uuid id PK
        uuid checkpoint_id FK
        text image_path "사진 파기 시 null"
        jsonb alignment_meta
    }
    MEMORY_HISTORIES {
        uuid id PK
        uuid user_id FK
        text source "MANUAL / DIARY"
        text procedure_raw_name
        date performed_at
    }
    QUOTE_REPORTS {
        uuid id PK
        uuid user_id FK
        jsonb payload "AI 리포트 전체"
    }
```

## 모든 테이블에 공통으로 적용한 규칙과 이유

| 규칙 | 이유 |
| --- | --- |
| **id 는 `uuid`** (`gen_random_uuid()`) | Supabase 사용자 id 가 이미 uuid 입니다. 순번(1,2,3)은 남의 id 를 쉽게 추측할 수 있어서 쓰지 않았습니다. 명세의 `usr_7721`, `diary_501` 같은 접두어 id 는 쓰지 않습니다 ([spec-changes.md](../api/spec-changes.md)). |
| **`user_id ... references auth.users(id) on delete cascade`** | 회원 탈퇴 때 `auth.users` 한 행만 지우면 DB 의 개인 데이터가 전부 같이 지워집니다. 테이블을 하나씩 지우다 빠뜨릴 일이 없습니다. |
| **자식 테이블에도 `user_id` 를 중복 저장** (예: `chat_messages`, `diary_checkups`) | RLS 정책이 "부모 테이블을 조인해서 주인 확인"을 하면 행마다 조인이 돌아 느립니다. `user_id = auth.uid()` 한 줄로 끝나게 했습니다. |
| **상태값은 `text + check`** (enum 타입 아님) | Postgres enum 은 값 삭제/이름 변경이 어렵습니다. check 제약은 마이그레이션 한 줄로 바꿀 수 있습니다. |
| **`created_at`, `updated_at`** + 트리거 | `updated_at` 은 `set_updated_at()` 트리거가 자동으로 바꿉니다. 코드에서 깜빡할 일이 없습니다. |
| **외래키 컬럼마다 인덱스** | Postgres 는 외래키에 인덱스를 자동으로 만들지 않습니다. 없으면 부모 삭제(cascade)와 조인이 느려집니다. |
| **길이/범위 제약을 DB 에도** (`char_length(title) between 1 and 40` 등) | API 검증을 우회한 쓰기(관리자 SQL, 버그)도 막는 마지막 방어선입니다. 숫자는 openapi.yaml 과 같습니다. |
| **사진은 경로만 저장** (`image_path`) | URL 은 10분짜리 서명 URL 이라 매번 새로 만듭니다. DB 에 URL 을 저장하면 금방 만료됩니다. |
| **계산 결과는 저장하지 않음** (주의 원리, 쿨타임, 다운타임 막대) | 이력이 바뀔 때마다 "재계산" 을 챙길 필요가 없습니다. 이력이 사용자당 수십 건이라 조회 때 계산해도 충분히 빠릅니다. |

## RLS (행 단위 보안) 한 줄 요약

- **모든 테이블에 RLS 를 켰습니다.** 정책이 없으면 기본은 "아무것도 안 됨" 입니다.
- 사용자 테이블 정책: `auth.uid() = user_id` → **본인 행만** 읽고 씁니다.
  `(select auth.uid())` 처럼 감싼 이유는 Postgres 가 쿼리당 한 번만 계산하게 하려는 것입니다 (행마다 계산하면 느림).
- **게스트 차단**: 회원 전용 테이블에 `as restrictive` 정책 "members only" 를 추가로 걸었습니다.
  restrictive 정책은 다른 정책과 **AND** 로 묶여서, 본인 행이라도 게스트면 막힙니다.
  게스트 판별은 JWT 의 `is_anonymous` 클레임(`public.is_guest()` 함수).
- **서버 전용 테이블** (`vision_verdicts`, `aicc_logs`, `escalation_tickets`, 참조 데이터): 사용자에게는 읽기 정책만 있습니다.
  쓰기는 백엔드가 `service_role` 로 합니다 (service_role 은 RLS 를 통과).
- **컬럼 단위 제한**: RLS 는 "어느 행" 만 막고 "어느 컬럼" 은 못 막습니다. 그래서 `personal_recovery_factor` 처럼 서버가 계산하는 값은
  `grant update (컬럼목록)` 으로 사용자가 바꿀 수 있는 컬럼을 따로 정했습니다.
- `anon` 역할(로그인 안 한 요청)에는 테이블 권한 자체를 회수했습니다.

> 백엔드가 DB 에 붙는 방식은 [decisions.md](../api/decisions.md) D-6 을 보세요. 요약: 사용자 요청은 사용자 토큰으로 (RLS 가 2차 방어),
> AI·웹훅·배치만 service_role 로.

## 테이블별 설명

### 참조 데이터

**`procedure_principles` – 시술 원리**
시술의 "뿌리" 입니다. 울쎄라·슈링크·리니어지는 제품은 달라도 원리는 모두 `HIFU`(고강도 집속 초음파)라서,
"예전에 슈링크로 볼패임을 겪었으면 울쎄라도 조심" 같은 경고(`memory_warnings`)를 원리 단위로 판단합니다.
`skin_layer`(표피/진피/SMAS)와 `typical_depth_mm` 는 견적 리포트의 층 분포 그림에, `downtime_days_min/max` 는 캘린더 다운타임 막대에 씁니다.
기본키가 `code`(`'HIFU'`) 인 이유: 코드에서 읽기 쉽고, 다른 환경(로컬/운영)에서도 같은 값이라 시드가 간단합니다.

**`procedure_catalog` – 제품(장비/약제) 카탈로그**
사용자가 쓴 이름을 표준 이름으로 바꾸는 사전입니다. `aliases`(별칭 배열)에 GIN 인덱스를 걸어 `'슈링크 유니버스'` → `슈링크` 를 빠르게 찾습니다.
매핑에 실패한 이력은 `catalog_id = null` 로 저장하고, 나중에 사전을 보강하면 다시 매핑할 수 있습니다.

**`cooltime_rules` – 쿨타임 규칙**
"from 원리 시술 후 to 원리 시술까지 최소 며칠" 입니다. from = to 면 같은 시술 반복 간격(예: 보톡스 90일).
from ≠ to 는 서로 다른 시술 사이 간격(예: 필러 후 HIFU 14일).
⚠️ **시드 숫자는 설계 검증용 예시입니다.** 서비스 전에 의료진 자문으로 확정해야 합니다 ([review.md](../api/review.md)).
참조 데이터라서 로컬 전용 `seed.sql` 이 아니라 마이그레이션에 넣었습니다 (운영 DB 에도 있어야 하므로).

**`clinics` / `clinic_env_caches` – 병원과 운영 환경 태그 캐시**
`clinics` 는 (이름, 지역) 이 같으면 같은 병원으로 봅니다. 정식 병원 식별자(요양기관번호 등)를 쓸지는 결정 대기입니다.
`clinic_env_caches` 는 리뷰에서 뽑은 태그(`#1인관리실` 등)를 **7일 TTL** 로 보관합니다 (`expires_at`).
리뷰 원문은 저장하지 않고 태그만 저장합니다 (저작권/개인정보 위험 최소화).

### 회원 기본

**`profiles`** – 닉네임, 프로필 이미지 경로, 온보딩 완료 시각(`onboarded_at`, null 이면 미완료).
이메일은 여기 두지 않습니다. 로그인 이메일은 `auth.users` 가 주인이고, 두 군데 두면 어긋납니다.

**`skin_preferences`** – 피부 고민 태그(최대 3), 통증 민감도, **개인 회복 계수**(실제 다운타임 ÷ 평균, 1.00 = 평균).
회복 계수는 서버가 이력에서 계산하므로 사용자는 직접 못 바꿉니다 (컬럼 권한).

**`notification_settings`** – 알림 토글 3개. 해피콜(`aicc_outbound_happycall`)은 전화/메시지가 나가는 기능이라 **기본값 false** 입니다.

> 위 세 테이블은 가입 순간 `handle_new_user()` 트리거가 자동으로 만듭니다. **게스트(익명 로그인)에게도** 만드는데,
> `linkIdentity` 로 회원 전환하면 `auth.users` 에 새 행이 생기지 않아서(같은 id 유지) 그때는 트리거가 다시 돌지 않기 때문입니다.
> 게스트는 RLS 때문에 이 행들을 읽지 못하고, 24시간 뒤 정리 때 같이 지워집니다.

**`user_consents`** – 동의 기록. 개인정보보호법상 시술 이력(건강 정보)과 얼굴 사진은 **별도 동의**가 필요합니다.
수정/삭제 없이 **쌓기만** 합니다 (언제 무엇에 동의/철회했는지 증명해야 하므로). 유형별 최신 행이 현재 상태입니다.

### 채팅 (게스트 허용)

**`chat_sessions` / `chat_messages`** – 대화방과 메시지. `turn_index` 로 순서를 정하고 `(session_id, turn_index, role)` 을 유일하게 했습니다.
SSE 로 흘러간 토큰 조각(`message_delta`)은 저장하지 않고, 턴이 끝나면 완성된 문장 하나만 저장합니다.
`metadata`(jsonb)에는 역질문 칩, 리포트 id 처럼 화면 복원에 필요한 부가 정보를 둡니다.

**`chat_attachments`** – 견적서 사진. 업로드 직후에는 아직 대화에 안 붙었으므로 `session_id` 가 null 일 수 있습니다.
`ocr_result` 는 AI 연결 전까지 null 입니다.

**`quote_reports`** – 견적 검증 리포트. AI 결과 구조가 자주 바뀔 것이라 전체를 `payload`(jsonb)에 넣고,
목록·배너에 필요한 값(`clinic_name`, `quoted_price`, `price_verdict`, `summary`)만 따로 컬럼으로 뺐습니다.

### 캘린더

**`schedules`** – 개인 일정. 월간 조회가 `user_id + 날짜 범위` 이므로 `(user_id, event_date)` 복합 인덱스 하나로 충분합니다.
"다운타임 충돌" 여부는 저장하지 않고 조회 때 계산합니다 (다이어리가 바뀌면 결과도 바뀌어야 하므로).

### 예후 다이어리

**`diaries`** – 시술 1회 = 다이어리 1개. `status` 는 `IN_RECOVERY` → `SETTLED` 한 방향입니다.
정산 값(만족도, 기대 유지 개월 등)은 별도 테이블 대신 같은 행에 두고, check 제약으로 "SETTLED 면 정산 값이 반드시 있음" 을 보장합니다.
`source_report_id` 로 어떤 견적 리포트에서 시작했는지 남깁니다 (리포트가 지워져도 다이어리는 남도록 `on delete set null`).

**`diary_procedures`** – 다이어리에 포함된 시술 항목들(울쎄라 300샷 + 쥬베룩 등). `shot_count` 가 있으면 샷당 단가를 계산합니다.

**`diary_checkpoints`** – 필수 촬영일 4개(D-0, D+1, D+4, D+28). 다이어리를 만들 때 함께 만들어 캘린더 촬영 마커와 홈 배너에 씁니다.

**`diary_checkups`** – 실제 촬영 1건. 재촬영이 있을 수 있어 체크포인트와 1:N 이고 최신 것을 대표로 씁니다.
사진만 파기(6-5)하면 `image_path` 들이 null 이 되고 `photo_purged_at` 이 찍힙니다. 판독 텍스트는 남습니다.
check 제약 `(image_path is null) = (photo_purged_at is not null)` 로 두 값이 어긋나지 않게 했습니다.

**`vision_verdicts`** – Vision 판독 결과 (촬영과 1:1). AI 가 쓰는 테이블이라 사용자 쓰기 권한이 없습니다.
`model_version` 으로 어떤 모델(처음엔 `mock-v0`)이 판독했는지 남겨, 나중에 모델을 바꿔도 비교할 수 있게 했습니다.

### 장기 기억

**`memory_histories`** – 과거 시술 이력. 두 출처가 한 테이블에 모입니다.
- `MANUAL`: 온보딩 문진/과거 경험 추가(2-1)
- `DIARY`: 다이어리 정산(5-5) 때 자동 생성. `diary_id` 가 유일(unique)해서 다이어리 하나당 이력 하나.
명세의 2-2 "진행 중 다이어리 + 정산 완료 다이어리 + 직접 추가" 통합 목록은, 이 테이블 + 진행 중 다이어리를 합쳐서 만듭니다.

### 알림 · AICC

**`notifications`** – 홈 배너의 `unread_notification_count` 를 위한 알림함. 사용자는 `read_at` 컬럼만 바꿀 수 있습니다.
안 읽은 알림만 세는 **부분 인덱스**(`where read_at is null`)를 걸었습니다.

**`aicc_logs`** – 해피콜 발송(OUTBOUND)과 환자 답장(INBOUND) 기록. `external_message_id` 를 unique 로 둬서
AICC 업체가 같은 웹훅을 두 번 보내도 한 번만 처리합니다(멱등성).

**`escalation_tickets`** – 위험 증상 답장을 병원 데스크로 넘긴 기록. 열린 티켓만 보는 부분 인덱스가 있습니다.

## Storage 버킷

| 버킷 | 공개 | 용량 제한 | 경로 규칙 | 사용자 권한 |
| --- | --- | --- | --- | --- |
| `face-photos` | 비공개 | 10MB | `{user_id}/{diary_id}/{checkup_id}.webp` | 본인 읽기만 (게스트 불가) |
| `chat-attachments` | 비공개 | 10MB | `{user_id}/{attachment_id}.webp` | 본인 읽기만 (게스트 가능) |
| `profile-images` | 비공개 | 5MB | `{user_id}/avatar.webp` | 본인 읽기만 (게스트 불가) |

- 경로 첫 폴더가 user id 라서, 정책은 `(storage.foldername(name))[1] = auth.uid()::text` 로 "내 폴더인지" 만 봅니다.
- **업로드·삭제는 백엔드만** 합니다 (EXIF 위치정보 제거, 용량·형식 검사, Vision 처리가 서버에서 일어나므로).
- 화면에는 백엔드가 만든 **10분 서명 URL**(`createSignedUrl`)만 내려갑니다.
- ⚠️ Storage 파일은 DB cascade 로 지워지지 않습니다. 탈퇴(6-6)·사진 파기(6-5)·게스트 정리 때 백엔드가 Storage API 로 먼저 지워야 합니다.

## 게스트 정리 (보관 24시간)

1. 매일(또는 매시간) 배치가 `select * from public.list_stale_guest_users()` 로 만든 지 24시간 지난 익명 사용자 id 를 받습니다 (service_role 만 실행 가능).
2. 그 사용자의 `chat-attachments/{user_id}/` 파일을 Storage API 로 지웁니다.
3. Supabase Admin API(`auth.admin.deleteUser`)로 사용자를 지우면 채팅·리포트는 cascade 로 사라집니다.

Supabase 는 익명 사용자를 자동으로 지우지 않습니다. 이 배치가 없으면 게스트 데이터가 계속 쌓입니다.

## 검증 방법

**1) Docker 없이 (이번에 실제로 돌린 방법)**
맨 Postgres 17 에 가짜 Supabase(`supabase/tests/supabase_stub.sql`: 역할, `auth.users`, `auth.uid()`, `storage.*`)를 깔고 마이그레이션 → 스모크 테스트를 돌립니다.

```bash
uv run --no-project --with "psycopg[binary]" python supabase/tests/run_local_pg.py \
  --dsn "host=127.0.0.1 port=5432 user=postgres dbname=postgres"
```

**2) Docker 가 있으면 (CI 의 `database` 잡이 하는 방법, 진짜 Supabase 이미지)**

```bash
npx supabase db start        # supabase/migrations/*.sql 자동 적용
psql "postgresql://postgres:postgres@127.0.0.1:54322/postgres" -v ON_ERROR_STOP=1 -f supabase/tests/rls_smoke.sql
```

`rls_smoke.sql` 은 회원 A·B, 게스트 G 를 만들어 "B 는 A 의 데이터를 못 본다", "게스트는 일정/이력을 못 쓴다",
"사용자는 회복 계수/판독 결과를 못 쓴다", "탈퇴하면 전부 지워진다" 등을 확인하고 마지막에 rollback 합니다.
