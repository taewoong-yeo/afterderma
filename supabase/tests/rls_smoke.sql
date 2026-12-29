-- =============================================================================
-- RLS / cascade 스모크 테스트. 마지막에 rollback 하므로 데이터가 남지 않는다.
-- 실패하면 assert 가 에러를 내고 멈춘다 (psql -v ON_ERROR_STOP=1).
--
-- 등장인물
--   A = 회원 a, B = 회원 b, G = 게스트(익명 로그인)
-- =============================================================================

begin;

insert into auth.users (id, email, is_anonymous, raw_user_meta_data) values
  ('aaaaaaaa-0000-0000-0000-000000000001', 'a@example.com', false, '{"name":"에이"}'),
  ('bbbbbbbb-0000-0000-0000-000000000002', 'b@example.com', false, '{}'),
  ('99999999-0000-0000-0000-000000000009', null,            true,  '{}');

-- 가입 트리거가 1:1 행을 만들었는지
do $$
begin
  assert (select count(*) from public.profiles) = 3, 'profiles 자동 생성';
  assert (select count(*) from public.skin_preferences) = 3, 'skin_preferences 자동 생성';
  assert (select count(*) from public.notification_settings) = 3, 'notification_settings 자동 생성';
  assert (select nickname from public.profiles where id = 'aaaaaaaa-0000-0000-0000-000000000001') = '에이',
    'OAuth 메타데이터 name -> nickname';
  assert (select count(*) from public.procedure_catalog) >= 10, '시술 카탈로그 시드';
end;
$$;

-- 서버(마이그레이션 소유자)가 병원 하나를 넣어 둔다
insert into public.clinics (id, name, region)
values ('cccccccc-0000-0000-0000-00000000000c', '강남 A의원', '강남구');

-- Storage: 서버가 올린 파일 (A 의 얼굴 사진, G 의 채팅 첨부)
insert into storage.objects (bucket_id, name) values
  ('face-photos', 'aaaaaaaa-0000-0000-0000-000000000001/diary1/d0.webp'),
  ('chat-attachments', '99999999-0000-0000-0000-000000000009/att1.webp');

-- ---------------------------------------------------------------- 회원 A
set local role authenticated;
select set_config('request.jwt.claims',
  '{"sub":"aaaaaaaa-0000-0000-0000-000000000001","role":"authenticated","is_anonymous":false}', true);

insert into public.schedules (user_id, title, event_date, importance)
values ('aaaaaaaa-0000-0000-0000-000000000001', '친구 결혼식 참석', '2026-12-19', 'HIGH');

insert into public.diaries (id, user_id, clinic_name, title, performed_at)
values ('dddddddd-0000-0000-0000-00000000000d', 'aaaaaaaa-0000-0000-0000-000000000001',
        '강남 A의원', '울쎄라 300샷', '2026-12-09');

insert into public.diary_checkpoints (diary_id, user_id, day_offset, due_date, label)
values ('dddddddd-0000-0000-0000-00000000000d', 'aaaaaaaa-0000-0000-0000-000000000001',
        0, '2026-12-09', 'D-0 시술 전 촬영');

insert into public.memory_histories (user_id, procedure_raw_name, performed_at, satisfaction_score)
values ('aaaaaaaa-0000-0000-0000-000000000001', '슈링크', '2026-05-10', 2);

update public.skin_preferences set pain_sensitivity = 'HIGH'
where user_id = 'aaaaaaaa-0000-0000-0000-000000000001';

do $$
begin
  assert (select count(*) from public.profiles) = 1, 'A 는 자기 profile 만 보인다';
  assert (select count(*) from public.schedules) = 1, 'A 는 자기 일정을 본다';
  assert (select count(*) from public.procedure_principles) > 0, '참조 데이터 읽기 가능';
  assert (select count(*) from public.clinics) = 1, '병원 목록 읽기 가능';
  assert (select count(*) from storage.objects) = 1, 'A 는 자기 얼굴 사진 파일만 보인다';
  assert (select pain_sensitivity from public.skin_preferences) = 'HIGH', '피부 성향 수정';
end;
$$;

-- A 가 서버 전용 컬럼(회복 계수)을 직접 바꾸려 하면 실패
do $$
begin
  begin
    update public.skin_preferences set personal_recovery_factor = 2.0;
    raise exception 'personal_recovery_factor 수정이 막히지 않음';
  exception when insufficient_privilege then null;
  end;
end;
$$;

-- A 가 Vision 판독(서버 전용 테이블)에 직접 쓰려 하면 실패
do $$
begin
  begin
    insert into public.vision_verdicts (checkup_id, user_id, confidence)
    values (gen_random_uuid(), 'aaaaaaaa-0000-0000-0000-000000000001', 'HIGH');
    raise exception 'vision_verdicts 쓰기가 막히지 않음';
  exception when insufficient_privilege then null;
  end;
end;
$$;

-- A 가 병원(공용 데이터)을 쓰려 하면 실패
do $$
begin
  begin
    insert into public.clinics (name, region) values ('가짜 병원', '');
    raise exception 'clinics 쓰기가 막히지 않음';
  exception when insufficient_privilege then null;
  end;
end;
$$;

-- ---------------------------------------------------------------- 회원 B
select set_config('request.jwt.claims',
  '{"sub":"bbbbbbbb-0000-0000-0000-000000000002","role":"authenticated","is_anonymous":false}', true);

do $$
begin
  assert (select count(*) from public.schedules) = 0, 'B 는 A 의 일정을 못 본다';
  assert (select count(*) from public.diaries) = 0, 'B 는 A 의 다이어리를 못 본다';
  assert (select count(*) from public.memory_histories) = 0, 'B 는 A 의 이력을 못 본다';
  assert (select count(*) from storage.objects) = 0, 'B 는 A 의 사진 파일을 못 본다';
end;
$$;

-- B 가 A 의 user_id 로 행을 만들려 하면 실패
do $$
begin
  begin
    insert into public.schedules (user_id, title, event_date, importance)
    values ('aaaaaaaa-0000-0000-0000-000000000001', '사칭', '2026-12-20', 'NORMAL');
    raise exception 'B 가 A 이름으로 일정을 만들 수 있음';
  exception when insufficient_privilege then null;
  end;
end;
$$;

-- B 의 update/delete 는 A 의 행에 닿지 않는다 (0행 처리)
update public.schedules set title = '변조';
delete from public.diaries;

-- ---------------------------------------------------------------- 게스트 G
select set_config('request.jwt.claims',
  '{"sub":"99999999-0000-0000-0000-000000000009","role":"authenticated","is_anonymous":true}', true);

insert into public.chat_sessions (id, user_id, title)
values ('eeeeeeee-0000-0000-0000-00000000000e', '99999999-0000-0000-0000-000000000009', '견적 상담');
insert into public.chat_messages (session_id, user_id, turn_index, role, content)
values ('eeeeeeee-0000-0000-0000-00000000000e', '99999999-0000-0000-0000-000000000009', 1, 'USER',
        '울쎄라 300샷 140만원 적정한가요?');
insert into public.quote_reports (user_id, session_id, clinic_name, quoted_price, price_verdict, payload)
values ('99999999-0000-0000-0000-000000000009', 'eeeeeeee-0000-0000-0000-00000000000e',
        '강남 A의원', 1400000, 'REASONABLE', '{}');

-- 게스트도 동의 기록은 남길 수 있다 (같은 id 로 회원 전환되면 그대로 이어짐)
insert into public.user_consents (user_id, consent_type, policy_version, granted)
values ('99999999-0000-0000-0000-000000000009', 'PRIVACY', '2026-12', true);

do $$
begin
  begin
    update public.user_consents set granted = false;
    if found then
      raise exception '동의 기록이 수정됨 (추가만 가능해야 함)';
    end if;
  exception when insufficient_privilege then null;
  end;
end;
$$;

do $$
begin
  assert (select count(*) from public.chat_sessions) = 1, '게스트도 채팅은 저장된다';
  assert (select count(*) from public.quote_reports) = 1, '게스트도 견적 리포트를 본다';
  assert (select count(*) from public.profiles) = 0, '게스트는 profile 을 못 읽는다';
  assert (select count(*) from public.skin_preferences) = 0, '게스트는 피부 성향을 못 읽는다';
  assert (select count(*) from storage.objects) = 1, '게스트는 자기 채팅 첨부만 보인다';
end;
$$;

-- 게스트는 개인 기능(일정/다이어리/기억) 쓰기 불가
do $$
begin
  begin
    insert into public.schedules (user_id, title, event_date, importance)
    values ('99999999-0000-0000-0000-000000000009', '게스트 일정', '2026-12-20', 'NORMAL');
    raise exception '게스트가 일정을 만들 수 있음';
  exception when insufficient_privilege then null;
  end;
  begin
    insert into public.memory_histories (user_id, procedure_raw_name, performed_at)
    values ('99999999-0000-0000-0000-000000000009', '슈링크', '2026-05-10');
    raise exception '게스트가 시술 이력을 만들 수 있음';
  exception when insufficient_privilege then null;
  end;
end;
$$;

-- ---------------------------------------------------------------- 서버 관점 검증
reset role;

-- 게스트가 25시간 전에 만들어졌다고 가정
update auth.users set created_at = now() - interval '25 hours'
where id = '99999999-0000-0000-0000-000000000009';

do $$
begin
  assert (select title from public.schedules) = '친구 결혼식 참석', 'B 의 update 가 A 행을 바꾸지 않음';
  assert (select count(*) from public.diaries) = 1, 'B 의 delete 가 A 행을 지우지 않음';
  assert (select count(*) from public.list_stale_guest_users()) = 1,
    '게스트 정리 대상 조회';
  assert not has_function_privilege('authenticated', 'public.list_stale_guest_users(interval)', 'execute'),
    '게스트 정리 함수는 사용자에게 막혀 있어야 함';
  assert not has_table_privilege('anon', 'public.schedules', 'select'),
    'anon 에게는 테이블 권한이 없어야 함';
end;
$$;

-- 정산 제약: SETTLED 인데 만족도가 없으면 실패
do $$
begin
  begin
    update public.diaries set status = 'SETTLED', settled_at = now();
    raise exception '정산 제약이 동작하지 않음';
  exception when check_violation then null;
  end;
end;
$$;

-- 회원 탈퇴 = auth.users 삭제 -> 모든 개인 데이터 cascade 삭제
delete from auth.users where id = 'aaaaaaaa-0000-0000-0000-000000000001';
delete from auth.users where id = '99999999-0000-0000-0000-000000000009';

do $$
begin
  assert (select count(*) from public.schedules) = 0, '탈퇴 시 일정 삭제';
  assert (select count(*) from public.diaries) = 0, '탈퇴 시 다이어리 삭제';
  assert (select count(*) from public.diary_checkpoints) = 0, '탈퇴 시 체크포인트 삭제';
  assert (select count(*) from public.memory_histories) = 0, '탈퇴 시 이력 삭제';
  assert (select count(*) from public.profiles) = 1, 'B 의 profile 만 남음';
  assert (select count(*) from public.chat_sessions) = 0, '게스트 정리 시 채팅 삭제';
  assert (select count(*) from public.chat_messages) = 0, '게스트 정리 시 메시지 삭제';
  assert (select count(*) from public.quote_reports) = 0, '게스트 정리 시 리포트 삭제';
  assert (select count(*) from public.clinics) = 1, '공용 데이터(병원)는 남음';
end;
$$;

select 'rls_smoke: all checks passed' as result;

rollback;
