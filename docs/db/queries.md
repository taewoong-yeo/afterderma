# 앱이 실제로 날리는 쿼리 목록

> 출처: `main` 의 백엔드 코드. 모든 DB 접근은 `backend/app/supa.py` 의 `PostgrestDb` 를 거친다
> (`select / count / insert / update / delete` → PostgREST `/rest/v1/<table>` HTTP 요청 → Postgres SQL).
> 프론트엔드는 DB 를 직접 부르지 않는다 (`supabase.from(...)` 없음, 로그인만 Supabase Auth 로 함).
> 테이블 설명: [tables.md](tables.md) · 실측 결과: [performance.md](performance.md)

## 먼저 알아 둘 것: RLS 가 모든 쿼리에 조건을 하나 더 붙인다

백엔드는 **사용자 토큰**으로 PostgREST 를 부른다. 그러면 Postgres 가 쿼리마다 RLS 정책을 자동으로 AND 로 붙인다.

```sql
-- 코드가 보낸 쿼리
select * from chat_messages where session_id = 'S' order by turn_index;
-- Postgres 가 실제로 실행하는 모양 (개념상)
select * from chat_messages
where session_id = 'S'
  and (select auth.uid()) = user_id          -- permissive 정책 "owner full access"
order by turn_index;
-- 회원 전용 테이블(diaries 등)은 여기에 하나 더:
--   and (select public.is_guest()) is false  -- restrictive 정책 "members only"
```

- `(select auth.uid())` 처럼 `select` 로 감싸 두어서 **쿼리당 한 번만** 계산된다 (행마다 함수를 부르지 않음).
  그래서 Postgres 는 이걸 "상수 하나" 처럼 다루고, `user_id` 로 시작하는 인덱스를 쓸 수 있다.
- 코드도 대부분 `user_id = 나` 를 직접 넣는다 (RLS 와 겹치지만 해롭지 않고, 의도가 분명해진다).
- 참조 테이블(카탈로그 등)은 정책이 `using (true)` 라 조건이 붙지 않는다.

## 빈도 기준

| 빈도 등급 | 언제 | 대략 |
| --- | --- | --- |
| ★★★ 채팅 턴 | `POST /chat/stream` 한 번마다 | 사용자당 하루 최대 100번(회원)/20번(게스트). 서비스에서 가장 많이 도는 경로 |
| ★★☆ 페이지 로드 | 홈(`GET /auth/me`), 채팅 목록/방, 다이어리 목록/상세 | 앱을 열거나 화면을 옮길 때마다 |
| ★☆☆ 업로드 | 견적서 첨부, 경과 사진 촬영 | 사용자당 하루 몇 번. 대신 한도 검사 쿼리가 따라붙는다 |
| ☆☆☆ 가끔 | 동의 기록, 다이어리 생성, 정산 | 사용자당 몇 주에 한 번 |

## 읽기 쿼리 (빈도 순)

`ID` 는 벤치마크 스크립트(`supabase/bench/run_bench.py`)의 쿼리 ID 와 같다. "RLS" 칸은 Postgres 가 덧붙이는 조건이다
(`U` = `(select auth.uid()) = user_id`, `G` = `(select is_guest()) is false`, `id` = profiles 는 `auth.uid() = id`).

### ★★★ 채팅 턴 (`POST /chat/stream`, `backend/app/routers/chat.py`)

| ID | 쿼리 | 조건 (where) | 정렬 / limit | RLS | 현재 맞는 인덱스 |
| --- | --- | --- | --- | --- | --- |
| C1 | 하루 한도 검사 (`ratelimit.enforce`) | `chat_messages`: `user_id = 나`, `created_at >= now-24h`, `role = 'USER'` | `created_at` asc / 100 | U | ❌ **없음** → `(user_id)` 로 그 사람 메시지를 전부 읽고 거름. **새 인덱스 `(user_id, role, created_at)`** |
| C2 | 세션 확인 (이어서 대화할 때) | `chat_sessions`: `id = S`, `user_id = 나` | — | U | ✅ `chat_sessions_pkey` |
| —  | 첨부 확인 (사진이 있을 때) | `chat_attachments`: `id = A`, `user_id = 나` | — | U | ✅ `chat_attachments_pkey` |
| C3 | 직전 AI 답변(슬롯 이어받기) | `chat_messages`: `session_id = S`, `role = 'ASSISTANT'` | `turn_index` desc / 1 | U | ✅ unique `(session_id, turn_index, role)` |
| C4 | 카탈로그 통째로 (`Catalog.load`) | `procedure_catalog`, `procedure_principles`, `cooltime_rules` 전체 | — | 없음 | ✅ 인덱스 **필요 없음** (13·8·11행. Seq Scan 이 정답) |
| C5 | (회원) 시술 이력 | `memory_histories`: `user_id = 나` | `performed_at` desc / 50 | U, G | ✅ `(user_id, performed_at desc)` |
| C6 | (회원) 회복 중 다이어리 | `diaries`: `user_id = 나`, `status = 'IN_RECOVERY'` | — / 20 | U, G | ✅ `(user_id, status, performed_at desc)` |
| C7 | (회원) 그 다이어리들의 시술 | `diary_procedures`: `diary_id in (…)` | — | U, G | ✅ `(diary_id)` 또는 RLS 의 `(user_id)` (플래너가 더 싼 쪽 선택) |
| C8 | (회원) 다가오는 일정 | `schedules`: `user_id = 나`, `event_date >= 오늘` | `event_date` / 50 | U, G | ✅ `(user_id, event_date)` |
| C9 | (회원) 회복 계수 | `skin_preferences`: `user_id = 나` | — | U, G | ✅ PK |

쓰기(턴마다): `chat_sessions` insert(새 대화일 때) → `chat_messages` insert(USER) → `chat_attachments` update(`id`, OCR 저장)
→ `quote_reports` insert(리포트가 나올 때) → `chat_messages` insert(ASSISTANT) → `chat_sessions` update(`id`).
update 는 모두 PK(`id`)로 찾으므로 인덱스 문제 없음. 대신 **insert 마다 그 테이블의 인덱스 수만큼 인덱스도 갱신**된다
(`chat_messages` 는 PK + unique + 인덱스 2개 = 4개).

### ★★☆ 홈 (`GET /auth/me`, 회원, `backend/app/routers/me.py`)

| ID | 쿼리 | 조건 | 정렬 / limit | RLS | 현재 맞는 인덱스 |
| --- | --- | --- | --- | --- | --- |
| H1 | 프로필 | `profiles`: `id = 나` | — | id, G | ✅ PK |
| H2 | 안 읽은 알림 수 (`count=exact`) | `notifications`: `user_id = 나`, `read_at is null` | — | U, G | ✅ 부분 인덱스 `(user_id) where read_at is null` — 안 읽은 것만 들어 있어 작고, Index Only Scan |
| H3 | 회복 중 다이어리 배너 | `diaries`: `user_id = 나`, `status = 'IN_RECOVERY'` | `performed_at` desc, `created_at` desc / 1 | U, G | ✅ `(user_id, status, performed_at desc)` (`created_at` 동점 정렬은 몇 행이라 메모리에서) |
| H4 | 배너 체크포인트 | `diary_checkpoints`: `diary_id = D` | `day_offset` | U, G | ✅ unique `(diary_id, day_offset)` |
| H5 | 최근 견적 리포트 | `quote_reports`: `user_id = 나` | `created_at` desc / 1 | U | ✅ `(user_id, created_at desc)` |

### ★★☆ 채팅 목록 / 채팅방 (`GET /chat/sessions`, `GET /chat/sessions/{id}/messages`)

| ID | 쿼리 | 조건 | 정렬 / limit | RLS | 현재 맞는 인덱스 |
| --- | --- | --- | --- | --- | --- |
| L1 | 채팅 목록 | `chat_sessions`: `user_id = 나` | `last_message_at` desc / 21 (+offset) | U | ✅ `(user_id, last_message_at desc)` |
| L2 | 목록의 최신 리포트 | `quote_reports`: `session_id in (20개)` | `created_at` desc | U | ✅ `(session_id)` 또는 RLS 로 `(user_id, created_at desc)` |
| —  | 세션 소유 확인 | `chat_sessions`: `id`, `user_id` | — | U | ✅ PK |
| L3 | 세션 메시지 전체 | `chat_messages`: `session_id = S` | `turn_index` | U | ✅ unique `(session_id, turn_index, role)` |
| —  | 첨부 경로 | `chat_attachments`: `id in (…)` | — | U | ✅ PK |
| —  | 리포트 다시 보기 | `quote_reports`: `id`, `user_id` | — | U | ✅ PK |

### ★★☆ 다이어리 목록 / 상세 (`backend/app/routers/diaries.py`)

| ID | 쿼리 | 조건 | 정렬 / limit | RLS | 현재 맞는 인덱스 |
| --- | --- | --- | --- | --- | --- |
| D1 | 상태별 개수 (목록 상단 탭) | `diaries`: `user_id = 나` (status 만) | — | U, G | ✅ `(user_id, status, …)` Index Only Scan |
| D2 | 다이어리 한 페이지 | `diaries`: `user_id = 나` [+ `status`] | `performed_at` desc, `created_at` desc / 21 (+offset) | U, G | ✅ `(user_id, status, performed_at desc)` (status=ALL 이면 그 사람 다이어리만 정렬, 수십 행) |
| D3 | 썸네일용 촬영 | `diary_checkups`: `diary_id in (…)`, `image_path is not null` | `captured_at` desc | U, G | ✅ `(diary_id, day_offset)` |
| —  | 판독 결과 | `vision_verdicts`: `checkup_id in (…)` | — | U, G | ✅ PK |
| D5 | 다이어리 1개 | `diaries`: `id`, `user_id` | — | U, G | ✅ PK |
| —  | 상세: 시술 / 체크포인트 | `diary_procedures` / `diary_checkpoints`: `diary_id = D` | `created_at` / `day_offset` | U, G | ✅ `(diary_id)` / unique `(diary_id, day_offset)` |
| D7 | 상세: 촬영 전부 | `diary_checkups`: `diary_id = D` | `captured_at` desc | U, G | ✅ `(diary_id, day_offset)` |
| —  | 정산 여부 | `memory_histories`: `diary_id = D` | — | U, G | ✅ unique `(diary_id)` |
| D8 | 지난 정산과 비교 (정산된 다이어리만) | `diaries`: `user_id`, `status='SETTLED'`, `id <> D`, `monthly_cost is not null`, `performed_at <= X` | `performed_at` desc / 20 | U, G | ✅ `(user_id, status, performed_at desc)` |

### ★☆☆ 업로드

| ID | 쿼리 | 조건 | 정렬 / limit | RLS | 현재 맞는 인덱스 |
| --- | --- | --- | --- | --- | --- |
| A1 | 견적서 첨부 시간당 한도 | `chat_attachments`: `user_id`, `created_at >= now-1h` | `created_at` / 10~30 | U | ✅ `(user_id, created_at desc)` (거꾸로 읽어도 됨) |
| U1 | 얼굴 사진 동의 확인 | `user_consents`: `user_id`, `consent_type in (2개)` | `created_at` desc / 50 | U | ✅ `(user_id, consent_type, created_at desc)` |
| —  | 다이어리 확인 | `diaries`: `id`, `user_id` | — | U, G | ✅ PK |
| U2 | 경과 사진 시간당 한도 | `diary_checkups`: `user_id`, `created_at >= now-1h` | `created_at` / 30 | U, G | ❌ **없음** → 테이블 전체 Seq Scan. 기존 `(user_id) where image_path is not null` 은 조건이 달라 못 씀. **새 인덱스 `(user_id, created_at)`** |
| —  | 체크포인트 찾기 | `diary_checkpoints`: `diary_id`, `day_offset` | — | U, G | ✅ unique |
| U3 | D-0 기준 사진 | `diary_checkups`: `diary_id`, `day_offset = 0`, `image_path is not null` | `captured_at` desc / 1 | U, G | ✅ `(diary_id, day_offset)` |

### ☆☆☆ 가끔

| 쿼리 | 조건 | 정렬 / limit | 현재 맞는 인덱스 |
| --- | --- | --- | --- |
| 동의 목록 `GET /users/me/consents` | `user_consents`: `user_id` | `created_at` desc / 200 | ✅ `(user_id, …)` 로 찾고 몇 행 정렬 |
| 다이어리 생성: 리포트 읽기 | `quote_reports`: `id`, `user_id` | — | ✅ PK |
| 정산: 회복 계수 재계산 | `memory_histories`: `user_id`, `actual_downtime_days is not null` | — | ✅ `(user_id, performed_at desc)` |
| 정산: 다이어리 update | `diaries`: `id`, `status = 'IN_RECOVERY'` | — | ✅ PK |
| 정산: 이력 upsert | `memory_histories` `on_conflict=diary_id` | — | ✅ unique `(diary_id)` |
| 정산: 회복 계수 저장 (서버 키) | `skin_preferences`: `user_id` | — | ✅ PK |

### 앱 밖에서 도는 DB 작업

| 작업 | 쿼리 | 현재 맞는 인덱스 |
| --- | --- | --- |
| 회원 탈퇴 / 게스트 24시간 정리 | `delete from auth.users where id = ?` → 외래 키 cascade 로 20여 개 테이블에서 `where user_id = ?` 삭제 | 모든 `user_id` FK 에 인덱스 필요. ❌ `diary_checkups.user_id` 만 **부분 인덱스뿐이라 cascade 가 테이블 전체를 훑음** → 새 인덱스로 해결 |
| 게스트 정리 대상 찾기 | `list_stale_guest_users()`: `auth.users` 의 `is_anonymous`, `created_at` | Supabase 가 관리하는 `auth.users` 라 우리가 인덱스를 만들지 않음 (배치가 하루 몇 번이라 문제 없음) |

## 점검 결과 요약

| 구분 | 내용 |
| --- | --- |
| 빠진 인덱스 | ① `chat_messages (user_id, role, created_at)` — 채팅 턴마다 도는 한도 검사 ② `diary_checkups (user_id, created_at)` — 사진 업로드 한도 검사 + `user_id` 외래 키 |
| 겹치는 인덱스 | `chat_messages_user_idx (user_id)` — ①의 맨 앞 컬럼과 같아서 ①이 대신할 수 있음 → 새 마이그레이션에서 제거 |
| 인덱스 없는 외래 키 | `diary_checkups.user_id` (부분 인덱스만 있음) → ②로 해결. 나머지 FK 는 모두 인덱스가 맨 앞 컬럼으로 있음 (`performance.md` 의 점검 SQL 참고) |
| 쓰이지 않는 인덱스 | `procedure_catalog_aliases_gin`, 배치용 인덱스들 — 테이블이 작거나 비어 있어 비용이 거의 없음. [tables.md 의 정리 후보](tables.md#정리-후보-지우지-않음-검토용) 참고 |
| 넣지 않기로 한 것 | `diaries (status)` 같은 값 종류가 적은 컬럼 단독 인덱스, 카탈로그 같은 작은 테이블 인덱스, 정렬 동점용 `created_at` 추가 — 이유는 [performance.md](performance.md) 의 "인덱스가 도움이 안 되는 경우" |
