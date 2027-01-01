-- =============================================================================
-- 자주 쓰는 쿼리에 맞춘 인덱스 보강
--
-- 근거 문서: docs/db/queries.md (쿼리 목록), docs/db/performance.md (전/후 실측)
-- 벤치마크 재현: supabase/bench/README.md
--
-- 왜 CREATE INDEX CONCURRENTLY 를 안 쓰나?
--   Supabase CLI(db push / db reset)는 마이그레이션 파일 하나를 트랜잭션 안에서 실행한다.
--   CONCURRENTLY 는 트랜잭션 안에서 실행할 수 없어서 마이그레이션이 실패한다.
--   일반 CREATE INDEX 는 만드는 동안 그 테이블의 쓰기(insert/update/delete)를 잠깐 막는다.
--   지금 테이블은 행이 적어서(서비스 초기) 잠금 시간이 밀리초 단위라 괜찮다.
--   나중에 테이블이 수백만 행이 된 뒤에 인덱스를 추가할 때는
--     1) SQL Editor 에서 `create index concurrently if not exists ...` 를 먼저 직접 실행하고
--     2) 같은 문장을 `create index if not exists ...` 로 마이그레이션에 남긴다
--        (이미 있으니 마이그레이션은 아무 일도 안 하고 통과한다).
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. 채팅 하루 한도 검사 (POST /chat/stream 매 턴마다 실행)
--      where user_id = ? and created_at >= now()-24h and role = 'USER'
--      order by created_at limit 100
--    기존에는 (user_id) 인덱스뿐이라 그 사용자의 "모든" 메시지를 읽은 뒤 날짜/역할로 걸렀다.
--    컬럼 순서: 같다(=) 조건 컬럼(user_id, role)을 앞에, 범위(>=)·정렬 컬럼(created_at)을 맨 뒤에.
--    그러면 인덱스에서 "이 사용자의 USER 메시지 중 24시간 안" 구간만 딱 잘라 읽고, 이미 정렬돼 있다.
-- -----------------------------------------------------------------------------
create index if not exists chat_messages_user_role_created_idx
  on public.chat_messages (user_id, role, created_at);

-- 새 인덱스의 맨 앞 컬럼이 user_id 라서 (user_id) 단독 인덱스가 하던 일
-- (RLS 의 user_id 비교, auth.users 삭제 때 cascade 로 찾기)을 새 인덱스가 그대로 할 수 있다.
-- 채팅 메시지는 가장 자주 insert 되는 테이블이라, 겹치는 인덱스를 지워 쓰기 비용을 줄인다.
drop index if exists public.chat_messages_user_idx;

-- -----------------------------------------------------------------------------
-- 2. 경과 사진 업로드 한도 검사 (POST /diaries/{id}/checkups 마다 실행)
--      where user_id = ? and created_at >= now()-1h order by created_at limit 30
--    diary_checkups 에는 user_id 인덱스가 "사진이 남아 있는 행만" 부분 인덱스
--    (where image_path is not null) 로만 있었다. 이 쿼리에는 그 조건이 없어서 쓸 수 없고
--    → 테이블 전체를 훑었다 (Seq Scan). 테이블이 커질수록 그대로 느려진다.
--    덤: user_id 는 auth.users 를 가리키는 외래 키인데 일반 인덱스가 없어서
--        회원 탈퇴(cascade 삭제) 때도 테이블 전체를 훑고 있었다. 이 인덱스가 그 문제도 고친다.
-- -----------------------------------------------------------------------------
create index if not exists diary_checkups_user_created_idx
  on public.diary_checkups (user_id, created_at);
