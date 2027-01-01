# 인덱스 점검과 성능 비교 (실측)

> 쿼리 목록: [queries.md](queries.md) · 테이블 정리: [tables.md](tables.md)
> 새 마이그레이션: [`supabase/migrations/20270101000000_query_indexes.sql`](../../supabase/migrations/20270101000000_query_indexes.sql)
> 재현 스크립트: [`supabase/bench/`](../../supabase/bench/README.md) · 원본 결과: [`supabase/bench/results/`](../../supabase/bench/results/)

## 결론 먼저

인덱스 **2개 추가, 1개 제거**. 측정한 27개 쿼리 중 나머지 25개는 이미 맞는 인덱스가 있었다.

| 바뀐 점 | 영향받는 쿼리 | 10만 명 규모 전 → 후 |
| --- | --- | --- |
| ➕ `diary_checkups (user_id, created_at)` | 경과 사진 업로드 한도 검사 (U2) | **249 ms → 0.16 ms** (Seq Scan → Index Only Scan) |
| 〃 (외래 키 인덱스 역할) | 회원 탈퇴 / 게스트 정리 cascade 삭제 | **226 ms → 1.2 ms** |
| ➕ `chat_messages (user_id, role, created_at)` | 채팅 하루 한도 검사 (C1), 헤비 유저 | **1.31 ms → 0.11 ms** (읽은 페이지 1,108 → 6) |
| ➖ `chat_messages_user_idx (user_id)` | 위 인덱스가 대신함 (맨 앞 컬럼이 같음) | 메시지 insert 마다 갱신할 인덱스 1개 감소 |

- 가장 큰 문제는 **사진 업로드 한도 검사**였다. 인덱스가 없어서 매번 촬영 테이블 **전체(119만 행, 49,514 페이지 ≈ 390MB)** 를 읽었다.
  테이블이 커질수록 그대로 느려지는 구조라서, 사용자 1천 명일 때 0.8ms 였던 것이 10만 명일 때 249ms 가 됐다 (300배).
- 같은 이유로 **회원 탈퇴(cascade)** 도 한 번에 226ms 씩 걸렸다. 게스트를 하루에 수천 명 지우는 정리 배치라면 그 수천 배다.
- 채팅 한도 검사는 "그 사용자의 메시지 수" 에 비례해서 느려지는 구조였다. 보통 유저(메시지 40개)는 차이가 없고,
  메시지 3,000개인 헤비 유저에서 12배 차이가 났다. 사용자가 오래 쓸수록 커지는 문제를 미리 막은 것이다.

## 1. 인덱스가 뭔가요? (3분 설명)

책 맨 뒤의 **찾아보기(색인)** 와 같다.

- 인덱스가 없으면: "김철수의 메시지" 를 찾으려고 **책 전체를 처음부터 끝까지** 넘긴다. → `Seq Scan` (순차 스캔)
- 인덱스가 있으면: 찾아보기에서 "김철수 → 12, 57, 301쪽" 을 보고 그 쪽만 편다. → `Index Scan`
- 찾아보기에 필요한 정보가 다 적혀 있으면 본문을 안 펴도 된다. → `Index Only Scan` (가장 빠름)
  예: 한도 검사는 `created_at` 만 필요하다. `(user_id, role, created_at)` 인덱스에 다 있으니 테이블을 안 읽는다.
- `Bitmap Index Scan → Bitmap Heap Scan` 은 찾아보기에서 쪽 번호를 먼저 다 모은 다음, 쪽 순서대로 펴는 방식이다.
  찾을 행이 수십~수천 개일 때 Postgres 가 자주 고른다. 여러 인덱스를 AND 로 섞을 수도 있다.

Postgres 의 기본 인덱스(B-tree)는 **정렬된 목록**이다. 그래서 "같은 값 찾기(=)", "범위(>=)", "정렬(order by)" 에 쓸 수 있다.

### 컬럼 순서가 왜 중요한가

여러 컬럼 인덱스 `(user_id, role, created_at)` 은 전화번호부처럼 **"user_id 로 먼저 정렬 → 같은 user_id 안에서 role → 같은 role 안에서 created_at"** 순서로 정렬돼 있다.

```
(user_id=철수, role=ASSISTANT, 12/01 10:00)
(user_id=철수, role=ASSISTANT, 12/31 09:00)
(user_id=철수, role=USER,      12/01 09:59)   ┐
(user_id=철수, role=USER,      12/30 21:00)   │ ← "철수 + USER + 24시간 안" 은
(user_id=철수, role=USER,      12/31 08:59)   ┘    이렇게 붙어 있는 한 구간
(user_id=영희, role=USER,      ...)
```

- 규칙: **같다(=) 조건 컬럼을 앞에, 범위(>=)·정렬 컬럼을 맨 뒤에.** 그러면 찾는 행들이 인덱스 안에서 **한 구간으로 붙어 있어서** 그 구간만 읽으면 되고, 이미 `created_at` 순서라 정렬도 필요 없다.
- 반대로 `(created_at, user_id)` 였다면 "24시간 안의 **모든 사람** 메시지" 구간을 읽으면서 철수 것만 골라야 한다.
- 맨 앞 컬럼 없이는 못 쓴다: `(user_id, role, created_at)` 은 `where role = 'USER'` 만 있는 쿼리에는 못 쓴다 (전화번호부를 이름 없이 동네로만 찾을 수 없는 것과 같다).
  대신 **앞부분만** 쓰는 건 된다: `where user_id = ?` 만 있는 쿼리(RLS, cascade 삭제)에도 쓸 수 있다. 그래서 `(user_id)` 단독 인덱스를 지울 수 있었다.

### RLS 가 실행 계획에 주는 영향

RLS 는 모든 쿼리에 `and (select auth.uid()) = user_id` 를 몰래 붙인다 ([queries.md](queries.md#먼저-알아-둘-것-rls-가-모든-쿼리에-조건을-하나-더-붙인다)).

1. **좋은 점 — 정책 조건도 인덱스를 탄다.** 이 프로젝트 정책은 `auth.uid()` 를 `(select ...)` 로 감쌌다.
   Postgres 는 이걸 쿼리 시작 때 **한 번만** 계산하는 상수(InitPlan)로 다루므로 `user_id` 인덱스를 쓸 수 있다.
   실측: `select count(*) from chat_messages` (where 없음!) 를 헤비 유저로 실행하면 RLS 조건만으로
   `Index Only Scan (chat_messages_user_role_created_idx)` **0.32 ms**. RLS 를 건너뛰는 관리자(superuser)로 실행하면
   366만 행을 다 세느라 **117 ms**. (감싸지 않고 `auth.uid() = user_id` 로 쓰면 행마다 함수를 부를 수 있어서 Supabase 도 감싸기를 권장한다.)
2. **주의할 점 — 정책 컬럼은 어차피 조건에 들어간다.** 그래서 `user_id` 로 시작하는 인덱스는 거의 모든 사용자 테이블에 필요하고,
   이 프로젝트는 이미 다 있다 (예외였던 `diary_checkups` 를 이번에 고침).
3. **부작용도 있다.** 플래너가 RLS 조건(`user_id = 나`)을 보고 "user_id 인덱스도 같이 써서 AND 하면 더 좁힐 수 있겠다" 고 판단할 때가 있다.
   실측에서 `diary_checkups where diary_id = ?` (D7) 가 새 `(user_id, created_at)` 인덱스를 섞어 쓰면서 **0.12 → 0.27~0.30 ms** 로 조금 느려졌다.
   절대값이 0.2ms 라 문제는 아니지만, "인덱스를 추가하면 **다른 쿼리의 계획도 바뀔 수 있다**" 는 좋은 예다. 그래서 전/후를 **전부** 다시 잰다.

### 인덱스의 쓰기 비용

인덱스는 공짜가 아니다. 행을 insert 할 때마다 **그 테이블의 인덱스마다** 정렬된 자리를 찾아 한 줄씩 끼워 넣어야 하고, 디스크도 차지한다.

실측: `chat_messages` 와 같은 모양의 빈 테이블에 **10만 행 insert** (외래 키·트리거 없이 인덱스 영향만, 5번 중앙값)

| 인덱스 구성 | 10만 행 insert | 인덱스 없을 때 대비 |
| --- | ---: | ---: |
| 인덱스 없음 | 541 ms | 1.0× |
| PK(`id`, 랜덤 uuid) 만 | 701 ms | 1.3× |
| 초기 스키마 (PK + unique + `user_id` + `attachment_id`) | 1,182 ms | 2.2× |
| **새 마이그레이션 후** (PK + unique + `(user_id, role, created_at)` + `attachment_id`) | 1,294 ms | 2.4× (초기 대비 **+9%**) |
| 위 + 쓸데없는 인덱스 3개 (`role`, `created_at`, `(session_id, created_at)`) | 1,605 ms | 3.0× (**+24%** 더) |

- 인덱스 개수는 같게 유지했는데도 +9% 인 이유: `(user_id)` 인덱스는 값이 반복돼서 Postgres 가 **중복을 압축(deduplication)** 해 작았다(35MB).
  `(user_id, role, created_at)` 은 거의 모든 행이 다른 값이라 압축이 안 돼서 **190MB** 다 (10만 명 규모, 366만 행). 크기가 곧 쓰기·캐시 비용이다.
- 채팅 메시지 1행 insert 로 환산하면 약 0.001ms 차이라, 채팅 한 턴(수백 ms, 대부분 AI 시간)에는 안 보인다.
  그래도 "읽기에 안 쓰이는 인덱스는 만들지 않는다" 가 원칙이다. 쓸데없는 인덱스 3개는 insert 를 24% 느리게 만들었다.

## 2. 측정 방법

| 항목 | 값 |
| --- | --- |
| DB | 로컬 **PostgreSQL 17.2** (Windows, EDB zip 바이너리). Docker 가 없어서 `supabase start` 대신 CI 와 같은 **가짜 Supabase**(`supabase/tests/supabase_stub.sql`) + 초기 마이그레이션 |
| 설정 | `shared_buffers=512MB`, `work_mem=16MB`, `jit=off`. 데이터 적재를 빠르게 하려고 `fsync=off`, `synchronous_commit=off` (**읽기 측정에는 영향 없음**, 쓰기 비용 표는 실제 서버보다 절대값이 작게 나온다 — 비율만 보자) |
| 역할 | 모든 쿼리를 **`set local role authenticated` + `request.jwt.claims`(sub = 사용자 id)** 로 실행 → 실제와 같이 RLS 적용 |
| 측정 | `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` 을 워밍업 1번 + **7번**, (계획 + 실행) 시간의 **중앙값**. 캐시가 데워진 상태. 네트워크·PostgREST·백엔드 시간 제외 |
| 전/후 | "전" = 초기 마이그레이션 인덱스만. "후" = 새 마이그레이션 적용 + `analyze` |
| 사용자 | **보통 유저**(세션 5, 메시지 약 40, 다이어리 6) 와 **헤비 유저**(세션 300, 메시지 3,000, 최근 24시간 150턴 = 하루 한도에 걸린 상태, 다이어리 40, 촬영 180) |
| 값 | PostgREST 는 값을 파라미터(`$1`)로 보내지만 측정은 값을 직접 넣었다. 일반 B-tree 인덱스는 두 경우 모두 똑같이 쓰인다 |

### 데이터 규모와 근거

사용자 수만 정하면 나머지는 "회원 1명이 평균 이만큼 쓴다" 는 가정으로 정해진다 (`supabase/bench/seed.sql` 맨 위 주석).

| 가정 (회원 1명 평균) | 근거 |
| --- | --- |
| 게스트 10% | 게스트는 24시간 뒤 지워지므로 "지금 남아 있는" 게스트는 적다 |
| 채팅 세션 5개 × 4턴 = 메시지 약 40개 | 견적 상담은 한 번에 2~6턴 (슬롯 질문 → 리포트) |
| 다이어리 3개, 체크포인트 4개씩, 촬영 약 4장(재촬영 1/8) | 1년에 시술 2~4번, D-0/1/4/28 촬영 |
| 알림 20개(85% 읽음), 일정 6개, 시술 이력 2 + 정산분, 동의 6개 | 1년 사용 기준 |
| **행을 시간 순서로 섞어서 넣음** | 실제 테이블은 여러 사람 행이 시간순으로 쌓인다. 사람별로 몰아 넣으면 실제보다 빠르게 나온다 |

| 테이블 | 1천 명 | 10만 명 |
| --- | ---: | ---: |
| `chat_messages` | 39,598 | 3,662,175 |
| `notifications` | 18,500 | 1,800,500 |
| `diary_checkups` / `vision_verdicts` | 12,059 | 1,188,344 |
| `diary_checkpoints` | 10,960 | 1,080,144 |
| `user_consents` | 5,606 | 560,006 |
| `schedules` | 5,406 | 540,006 |
| `chat_sessions` | 4,900 | 460,300 |
| `memory_histories` | 4,331 | 429,403 |
| `diary_procedures` | 4,303 | 424,340 |
| `diaries` | 2,740 | 270,036 |
| `quote_reports` / `chat_attachments` | 약 2,400 | 약 230,000 |
| `auth.users` / `profiles` / … | 1,001 | 100,001 |

10만 명 규모 DB 크기는 약 4GB, 데이터 생성에 약 4.5분 걸렸다.

## 3. 전/후 결과

단위 ms (중앙값). **굵게** = 의미 있게 바뀐 것. 전체 27개 쿼리 × 2명 × 2규모 원본은 `supabase/bench/results/*.md`.

### 바뀐 쿼리

| 쿼리 | 빈도 | 사용자 | 1천 명 전 → 후 | 10만 명 전 → 후 | 계획 전 → 후 (10만 명) |
| --- | --- | --- | --- | --- | --- |
| U2 사진 업로드 한도 | 업로드마다 | 보통 | **0.83 → 0.11** | **249.3 → 0.16** | Seq Scan(diary_checkups) → Index Only Scan(diary_checkups_user_created_idx) |
| U2 〃 | 〃 | 헤비 | **0.61 → 0.13** | **234.6 → 0.19** | 〃 |
| 회원 탈퇴 cascade | 탈퇴·게스트 정리 | 보통 | 1.78 → 1.34 | **225.7 → 1.2** | FK 검사가 diary_checkups 전체 스캔 → 인덱스 |
| C1 채팅 하루 한도 | **채팅 턴마다** | 보통 | 0.09 → 0.10 | 0.14 → 0.15 | Bitmap(chat_messages_user_idx) → Index Only Scan(새 인덱스) |
| C1 〃 | 〃 | 헤비 | **0.48 → 0.15** | **1.31 → 0.11** | 〃 (읽은 페이지 1,108 → 6) |
| C3 직전 AI 답변 | 채팅 턴마다 | 헤비 | 0.15 → 0.10 | 0.25 → 0.07 | Bitmap AND(unique + user_idx) → Index Scan(unique) |
| D7 상세 촬영 목록 | 다이어리 상세 | 보통 | 0.10 → 0.15 | 0.13 → 0.27 | Index Scan(diary_idx) → Bitmap AND(diary_idx + 새 user 인덱스) — **부작용(위 설명)** |
| L3 세션 메시지 | 채팅방 열기 | 헤비 | 0.14 → 0.15 | 0.16 → 0.33 | Bitmap AND 에 섞이는 user 인덱스가 커짐(35MB → 190MB) — 부작용 |

### 그대로인 쿼리 (이미 맞는 인덱스가 있었음)

홈 5개(H1~H5), 채팅 턴의 나머지(C2, C4~C9), 채팅 목록(L1, L2), 첨부 한도(A1), 다이어리 목록/상세(D1, D2, D3, D5, D8), 동의 확인(U1), D-0 사진(U3).
10만 명 규모에서도 모두 **0.07 ~ 0.3 ms** 이고, 규모가 100배 커져도 시간이 거의 같다 (사용자별로 인덱스로 찾기 때문).
0.1ms 안팎의 전/후 차이는 측정 잡음이다 (계획 시간만 0.05ms 정도).

> 💡 **가장 중요한 관찰**: 인덱스로 찾는 쿼리는 테이블이 100배 커져도 빠르기가 그대로지만,
> Seq Scan 인 쿼리는 테이블 크기에 정비례해서 느려진다 (U2: 0.8ms → 249ms).
> 그래서 데이터가 적은 지금은 문제가 안 보이고, 서비스가 커진 뒤에 갑자기 터진다. 지금 고쳐 두는 이유다.

## 4. 인덱스가 도움이 안 되는 경우 (만들지 않은 이유)

### 예 1. 작은 테이블 — 시술 카탈로그 (13행)

| 방법 | 10만 명 DB 에서 |
| --- | ---: |
| 플래너 선택: Seq Scan(procedure_catalog) | 0.055 ms |
| 인덱스 강제(`enable_seqscan = off`): Index Scan(principle_code_idx) | 0.090 ms |

테이블 전체가 디스크 **1 페이지(8KB)** 에 들어간다. 그 한 장을 읽는 게 "찾아보기 펴기 → 본문 펴기" (2장) 보다 싸다.
수백 행 이하의 참조 테이블에는 검색용 인덱스를 따로 만들 필요가 없다 (외래 키 정합성용 인덱스는 해가 없으니 둔다).
`procedure_catalog_aliases_gin` 도 같은 이유 + 앱이 DB 에서 별칭 검색을 안 해서 쓰이지 않는다.

### 예 2. 값 종류가 적은 컬럼 — `diaries (status)`

`status` 는 `IN_RECOVERY` / `SETTLED` 두 가지뿐이고 약 92% 가 `SETTLED` 다.

| 쿼리 | `(status)` 인덱스 없음 | `(status)` 인덱스 추가 |
| --- | --- | --- |
| `select id, title from diaries where status = 'SETTLED'` (27만 행 중 25만 행) | Seq Scan 35.8 ms | **여전히 Seq Scan** 33.6 ms (인덱스 안 씀) |
| 홈 배너 H3 (`user_id = 나 and status = 'IN_RECOVERY'`) | Index Scan(diaries_user_status_idx) | 그대로 (새 인덱스 안 씀) |

- 거의 전부를 가져올 거면 찾아보기를 보는 게 손해다 (결국 책 전체를 펴야 함). 플래너도 그걸 알고 안 쓴다.
- 사용자별 쿼리는 이미 `(user_id, status, ...)` 가 `user_id` 로 확 좁힌 뒤 `status` 까지 본다.
- 결과: 읽기에는 아무 도움 없이 **쓰기 비용과 디스크만 늘어난다.** 값 종류가 적은 컬럼은 단독 인덱스보다 **다른 컬럼 뒤에 붙이는** 게 맞다.

### 예 3. 정렬 동점 컬럼 — `diaries (user_id, status, performed_at desc, created_at desc)`

홈 배너는 `order by performed_at desc, created_at desc` 인데 인덱스에는 `created_at` 이 없다. 그래도 한 사람의 회복 중 다이어리는 몇 개뿐이라
Postgres 가 메모리에서 바로 정렬한다 (H3: 0.14ms). 인덱스를 넓히면 모든 다이어리 insert/update 비용만 는다.

### 같은 문제를 푸는 다른 인덱스: 부분 인덱스를 안 고른 이유

채팅 한도 검사에는 `(user_id, created_at) where role = 'USER'` (USER 행만 담는 **부분 인덱스**) 도 후보였다.

| 후보 | 크기 (10만 명) | C1 헤비 유저 | `(user_id)` 인덱스 | 
| --- | ---: | ---: | --- |
| **`(user_id, role, created_at)`** ← 선택 | 190 MB | 0.11 ms | 지울 수 있음 (앞부분이 같음) |
| `(user_id, created_at) where role = 'USER'` | 71 MB | 0.18 ms | 남겨야 함 (35MB, cascade 삭제·RLS 용) → 합계 106 MB |

부분 인덱스가 디스크는 더 작지만 고르지 않았다:
1. **PostgREST 는 값을 파라미터로 보낸다** (`role = $3`). 같은 쿼리가 여러 번 실행돼 Postgres 가 "일반 계획(generic plan)" 으로 바꾸면
   `$3` 가 `'USER'` 인지 미리 알 수 없어서 `where role = 'USER'` 부분 인덱스를 **못 쓸 수 있다.** 3컬럼 인덱스는 값과 상관없이 쓸 수 있다.
2. 인덱스 1개로 한도 검사·RLS·cascade 삭제를 다 처리해서 관리할 것이 적다.
3. 크기 차이(84MB)는 메시지 366만 행 기준이다. 실제로 이 규모가 되면 다시 측정해서 바꿀 수 있다.

(참고: `notifications_user_unread_idx` 의 `where read_at is null` 은 PostgREST 가 `is.null` 을 SQL 의 `IS NULL` 그대로 보내서 파라미터 문제가 없다.)

## 5. 마이그레이션에서 `CREATE INDEX CONCURRENTLY` 를 안 쓴 이유

| | 일반 `CREATE INDEX` | `CREATE INDEX CONCURRENTLY` |
| --- | --- | --- |
| 만드는 동안 | 그 테이블 **쓰기(insert/update/delete) 잠금**. 읽기는 됨 | 쓰기도 막지 않음 |
| 트랜잭션 안에서 | 됨 | **안 됨** (에러) |
| 실패하면 | 깔끔하게 롤백 | 망가진(invalid) 인덱스가 남아 직접 지워야 함 |

- Supabase CLI 는 마이그레이션 파일을 **트랜잭션 안에서** 실행하므로 `CONCURRENTLY` 를 쓰면 마이그레이션이 실패한다.
- 지금 호스팅 DB 는 서비스 초기라 행이 적다. 일반 `CREATE INDEX` 의 잠금은 **밀리초 단위**라 괜찮다.
  참고로 10만 명 규모(메시지 366만 행 + 촬영 119만 행)에서도 이 마이그레이션 전체가 **2.7초** 걸렸다. 그 2.7초 동안 채팅 메시지 insert 가 기다린다.
- 나중에 큰 테이블에 인덱스를 추가할 때는:
  1. SQL Editor 에서 `create index concurrently if not exists ...` 를 **먼저 직접** 실행 (트랜잭션 밖)
  2. 같은 문장을 `create index if not exists ...` 로 마이그레이션에 남김 → 이미 있으니 마이그레이션은 바로 통과

## 6. 점검 도구

- [`supabase/bench/check_indexes.sql`](../../supabase/bench/check_indexes.sql) — 읽기 전용이라 호스팅 DB 의 SQL Editor 에서 돌려도 안전하다.
  1. 인덱스 없는 외래 키 → 초기 스키마에서 `diary_checkups.user_id` **1건**, 새 마이그레이션 후 **0건**
  2. 겹치는 인덱스(다른 인덱스의 앞부분과 같은 것) → 전/후 모두 0건 (`chat_messages_user_idx` 는 새 인덱스와 함께 지움)
  3. 한 번도 안 쓰인 인덱스 → 운영 DB 에서 몇 주 뒤에 보면 지울 후보를 찾을 수 있다
- Supabase 대시보드의 **Advisors → Performance** (unindexed foreign keys, unused index) 와 **Query Performance**(`pg_stat_statements`) 도 같은 정보를 보여 준다.
  서비스가 돌기 시작하면 "실제로 자주 도는 쿼리" 는 추측보다 `pg_stat_statements` 가 정확하다.

## 7. 적용 방법 (소유자 검토 후)

```bash
supabase db push        # 20270101000000_query_indexes.sql 한 개가 적용된다
```

적용 후 SQL Editor 에서 `check_indexes.sql` 의 1번 쿼리가 0행인지 확인하면 된다.
되돌리려면: `drop index public.chat_messages_user_role_created_idx; drop index public.diary_checkups_user_created_idx; create index chat_messages_user_idx on public.chat_messages (user_id);`
