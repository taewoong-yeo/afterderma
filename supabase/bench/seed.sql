-- =============================================================================
-- 벤치마크용 가짜 데이터 (로컬 전용! 호스팅 Supabase 에는 절대 실행하지 말 것)
--
-- 사용 전에 세션 변수로 규모를 정한다:  set bench.users = '1000';
-- run_bench.py 가 자동으로 넣어 준다.
--
-- 규모를 정한 근거 (회원 1명 기준 평균, docs/db/performance.md 에 표로 정리)
--   - 게스트 10% : 게스트는 24시간 뒤 지워지므로 "지금 남아 있는" 비율은 작다.
--   - 채팅 세션 1~9개(평균 5), 세션당 2~6턴(평균 4) -> USER/ASSISTANT 메시지 평균 약 40개
--   - 다이어리 0~6개(평균 3), 다이어리마다 체크포인트 4개, 촬영 약 4장(+재촬영 1/8)
--   - 알림 20개(85% 읽음), 일정 6개, 시술 이력 2개 + 정산 다이어리마다 1개, 동의 기록 6개
--
-- 중요한 디테일: 행은 "시간 순서"로 넣는다 (order by created_at).
--   실제 테이블은 여러 사용자의 행이 시간순으로 섞여 쌓인다. 사용자별로 몰아서 넣으면
--   한 사람의 행이 디스크에 붙어 있어서 실제보다 빠르게 측정된다.
--
-- 특별한 사용자 2명 (run_bench.py 가 이 id 로 쿼리를 돌린다)
--   - 헤비 유저  : 00000000-0000-0000-0000-00000000beef  (메시지 3,000개, 최근 24시간 150턴 = 하루 한도(100)에 걸린 상태, 다이어리 40개)
--   - 보통 유저  : 일반 규칙으로 생성된 13번 회원 (md5('u13')::uuid, 세션 5개·다이어리 6개)
-- =============================================================================

select setseed(0.42);

-- 사용자 번호 -> uuid (항상 같은 값이 나오게 md5 로 만든다)
create or replace function pg_temp.uid(i int) returns uuid
language sql immutable as $$ select md5('u' || i)::uuid $$;

-- ---------------------------------------------------------------- 사용자
insert into auth.users (id, email, is_anonymous, created_at)
select pg_temp.uid(i),
       case when i % 10 = 0 then null else 'user' || i || '@example.com' end,
       i % 10 = 0,                                   -- 10% 게스트
       case when i % 10 = 0 then now() - random() * interval '20 hours'
            else now() - interval '400 days' + random() * interval '30 days' end
from generate_series(1, current_setting('bench.users')::int) i;

insert into auth.users (id, email, is_anonymous, created_at)
values ('00000000-0000-0000-0000-00000000beef', 'heavy@example.com', false, now() - interval '400 days');

-- 임시 테이블: 회원/게스트 구분과 사용자 번호
create temp table bench_users as
select pg_temp.uid(i) as id, i, i % 10 = 0 as guest
from generate_series(1, current_setting('bench.users')::int) i;
insert into bench_users values ('00000000-0000-0000-0000-00000000beef', 0, false);

-- ---------------------------------------------------------------- 병원 (공용)
insert into public.clinics (name, region)
select '병원' || g, (array['강남구','서초구','마포구','송파구','부산진구'])[1 + g % 5]
from generate_series(1, 2000) g;

-- ---------------------------------------------------------------- 동의 기록
insert into public.user_consents (user_id, consent_type, policy_version, granted, created_at)
select u.id, t.consent_type, '2026-12', t.consent_type <> 'MARKETING' or u.i % 3 = 0,
       now() - random() * interval '365 days'
from bench_users u
cross join (values ('TERMS'), ('PRIVACY'), ('SENSITIVE_HEALTH'), ('FACE_PHOTO'),
                   ('AICC_CONTACT'), ('MARKETING')) t(consent_type)
where not u.guest or t.consent_type in ('TERMS', 'PRIVACY')
order by 5;

-- ---------------------------------------------------------------- 채팅 세션
-- 회원 1~9개, 게스트 1개, 헤비 유저 300개(최근 90일, 그중 30개는 최근 24시간)
create temp table bench_sessions as
select gen_random_uuid() as id, u.id as user_id, u.i,
       case when u.i = 0 and k <= 30 then now() - random() * interval '23 hours'
            when u.i = 0 then now() - interval '1 day' - random() * interval '89 days'
            when u.guest then now() - random() * interval '20 hours'
            else now() - random() * interval '365 days' end as started_at,
       case when u.i = 0 then 5 else 2 + (u.i + k) % 5 end as turns
from bench_users u
cross join lateral generate_series(1, case when u.i = 0 then 300
                                           when u.guest then 1
                                           else 1 + u.i % 9 end) k;

insert into public.chat_sessions (id, user_id, title, last_turn_index, last_message_at, created_at)
select id, user_id, '견적 상담', turns, started_at + turns * interval '2 minutes', started_at
from bench_sessions
order by started_at;

-- 첨부: 세션 절반에 1장
insert into public.chat_attachments (user_id, session_id, storage_path, mime_type, size_bytes, created_at)
select user_id, id, user_id || '/' || id || '.webp', 'image/webp', 200000, started_at
from bench_sessions
where hashtext(id::text) % 2 = 0
order by started_at;

-- 메시지: 턴마다 USER + ASSISTANT
insert into public.chat_messages (session_id, user_id, turn_index, role, content, metadata, created_at)
select s.id, s.user_id, t, r.role,
       case r.role when 'USER' then '울쎄라 300샷 견적 받았는데 적당한가요?'
                   else '견적서를 보면 샷당 단가가 평균 범위에 있어요. 다만 시술 간격을 확인해 보세요.' end,
       case r.role when 'USER' then '{}'::jsonb
                   else '{"slots":{"clinic":"강남 A의원"},"report_id":null}'::jsonb end,
       s.started_at + (t * 2 + r.o) * interval '1 minute' - interval '1 minute'
from bench_sessions s
cross join lateral generate_series(1, s.turns) t
cross join (values ('USER', 0), ('ASSISTANT', 1)) r(role, o)
order by 7;

-- 리포트: 세션 절반에 1개
insert into public.quote_reports (user_id, session_id, clinic_name, quoted_price, price_verdict, summary, payload, created_at)
select user_id, id, '강남 A의원', 390000, 'REASONABLE', '울쎄라 300샷 39만원, 적정가',
       '{"clinic_env":{"clinic_name":"강남 A의원"},"price_analysis":{"quoted_price":390000}}'::jsonb,
       started_at + interval '5 minutes'
from bench_sessions
where hashtext(id::text) % 2 <> 0
order by started_at;

-- ---------------------------------------------------------------- 다이어리
-- 회원 0~6개(평균 3), 헤비 유저 40개. 최근 28일 안에 시술한 것만 IN_RECOVERY.
create temp table bench_diaries as
select gen_random_uuid() as id, u.id as user_id, u.i, k,
       (current_date - (random() * 360)::int) as performed_at
from bench_users u
cross join lateral generate_series(1, case when u.i = 0 then 40 else u.i % 7 end) k
where not u.guest;
-- 보통 유저(13번)와 헤비 유저는 회복 중 다이어리를 꼭 1개 갖게 한다 (홈 배너 쿼리용)
update bench_diaries set performed_at = current_date - 3 where (i in (0, 13)) and k = 1;

insert into public.diaries (id, user_id, clinic_name, title, performed_at, total_paid_cost, status,
                            settled_at, satisfaction_score, expected_duration_months, monthly_cost, created_at)
select id, user_id, '강남 A의원', '울쎄라 300샷', performed_at, 390000,
       case when performed_at > current_date - 28 then 'IN_RECOVERY' else 'SETTLED' end,
       case when performed_at > current_date - 28 then null else performed_at + 28 end,
       case when performed_at > current_date - 28 then null else 4 end,
       case when performed_at > current_date - 28 then null else 6 end,
       case when performed_at > current_date - 28 then null else 65000 end,
       performed_at::timestamptz as created_at
from bench_diaries
order by performed_at;

insert into public.diary_procedures (diary_id, user_id, raw_name, shot_or_volume, shot_count, price, created_at)
select d.id, d.user_id, (array['울쎄라','리쥬란','보톡스'])[p], '300샷', 300, 390000, d.performed_at::timestamptz
from bench_diaries d
cross join lateral generate_series(1, 1 + d.k % 2) p
order by d.performed_at;

insert into public.diary_checkpoints (diary_id, user_id, day_offset, due_date, label, completed_at, created_at)
select d.id, d.user_id, o, d.performed_at + o, 'D+' || o,
       case when d.performed_at + o <= current_date then (d.performed_at + o)::timestamptz end,
       d.performed_at::timestamptz
from bench_diaries d
cross join unnest(array[0, 1, 4, 28]) o
order by d.performed_at;

-- 촬영: 지난 체크포인트마다 1장, 1/8 은 재촬영 1장 더
insert into public.diary_checkups (checkpoint_id, diary_id, user_id, day_offset, image_path,
                                   alignment_meta, captured_at, created_at)
select c.id, c.diary_id, c.user_id, c.day_offset,
       c.user_id || '/' || c.diary_id || '/' || gen_random_uuid() || '.webp',
       '{"ghost_guide_on":true,"landmark_match_score":0.92,"yaw_diff_deg":1.8}'::jsonb,
       c.completed_at + r * interval '3 minutes', c.completed_at + r * interval '3 minutes'
from public.diary_checkpoints c
cross join lateral generate_series(1, case when hashtext(c.id::text) % 8 = 0 then 2 else 1 end) r
where c.completed_at is not null
order by 7;

-- 헤비 유저: 최근 1시간 안에 10장 (업로드 한도 쿼리가 실제로 행을 찾게)
insert into public.diary_checkups (checkpoint_id, diary_id, user_id, day_offset, image_path, captured_at, created_at)
select c.id, c.diary_id, c.user_id, c.day_offset, 'heavy/' || g || '.webp',
       now() - g * interval '4 minutes', now() - g * interval '4 minutes'
from (select * from public.diary_checkpoints
      where user_id = '00000000-0000-0000-0000-00000000beef' and day_offset = 0 limit 1) c
cross join generate_series(1, 10) g;

insert into public.vision_verdicts (checkup_id, user_id, confidence, match_rate_percent, redness_relief_percent, created_at)
select id, user_id, 'HIGH', 90, 40, created_at
from public.diary_checkups
order by created_at;

-- ---------------------------------------------------------------- 장기 기억 / 일정 / 알림
insert into public.memory_histories (user_id, source, diary_id, procedure_raw_name, performed_at,
                                     actual_downtime_days, satisfaction_score, created_at)
select user_id, source, diary_id, '울쎄라', performed_at, 2, 4, performed_at::timestamptz as created_at
from (
  select u.id as user_id, 'MANUAL' as source, null::uuid as diary_id,
         current_date - 400 - (random() * 700)::int as performed_at
  from bench_users u cross join generate_series(1, 2)
  where not u.guest
  union all
  select d.user_id, 'DIARY', d.id, d.performed_at
  from bench_diaries d
  where d.performed_at <= current_date - 28
) x
order by performed_at;

insert into public.schedules (user_id, title, event_date, importance, created_at)
select u.id, '약속', current_date - 180 + (random() * 360)::int,
       case when random() < 0.2 then 'HIGH' else 'NORMAL' end, now() - random() * interval '365 days'
from bench_users u cross join generate_series(1, 6)
where not u.guest
order by 5;

insert into public.notifications (user_id, kind, title, read_at, created_at)
select u.id, 'CHECKUP_DUE', '촬영할 시간이에요',
       case when random() < 0.85 then ts + interval '1 hour' end, ts
from bench_users u
cross join lateral generate_series(1, case when u.i = 0 then 500 else 20 end) n
-- n 을 참조해야 random() 이 행마다 다시 계산된다 (참조가 없으면 한 번만 계산될 수 있음)
cross join lateral (select now() - random() * interval '365 days' + 0 * n * interval '1 s' as ts) t
where not u.guest
order by ts;
