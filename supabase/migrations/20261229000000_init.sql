-- =============================================================================
-- AfterDerma 초기 스키마 (설계 단계)
--
-- 설명 문서: docs/db/erd.md
-- 아직 호스팅 Supabase 프로젝트에는 적용하지 않습니다. 로컬에서만 검증합니다.
--
-- 큰 원칙
--   1. 모든 사용자 데이터 테이블은 user_id 로 auth.users(id) 를 참조하고
--      on delete cascade 를 건다. -> 회원 탈퇴 = auth.users 행 삭제 한 번으로 DB 정리.
--   2. 모든 테이블에 RLS 를 켠다. 정책은 "본인 행만" (auth.uid() = user_id).
--   3. 게스트(익명 로그인, JWT 의 is_anonymous = true)는 채팅 관련 테이블만 쓸 수 있다.
--      나머지 개인 테이블에는 restrictive 정책으로 게스트를 막는다.
--   4. 백엔드의 AI/웹훅/크론 작업은 service_role 로 접속한다 (RLS 를 우회).
--      그래서 "AI 가 쓰는" 테이블(판독 결과, AICC 로그 등)에는 사용자 쓰기 정책을 만들지 않는다.
--   5. 상태값은 Postgres enum 대신 text + check 제약을 쓴다 (나중에 값 추가가 쉬움).
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 0. 공용 함수
-- -----------------------------------------------------------------------------

-- updated_at 자동 갱신 트리거 함수
create or replace function public.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

-- 현재 요청이 게스트(익명 로그인)인지. JWT 의 is_anonymous 클레임을 읽는다.
-- 주의: linkIdentity 로 회원 전환 직후에는 예전 토큰에 아직 true 가 남아 있으므로
--       프론트가 refreshSession() 을 불러 새 토큰을 받아야 한다.
create or replace function public.is_guest()
returns boolean
language sql
stable
set search_path = ''
as $$
  select coalesce((auth.jwt() ->> 'is_anonymous')::boolean, false);
$$;

-- -----------------------------------------------------------------------------
-- 1. 참조 데이터: 시술 계보(Ontology) + 쿨타임 규칙
--    모든 로그인 사용자가 읽기만 한다. 쓰기는 service_role(관리자) 만.
-- -----------------------------------------------------------------------------

-- 시술 "원리" (예: HIFU = 고강도 집속 초음파). 주의 원리/쿨타임 계산의 단위.
create table public.procedure_principles (
  code                text primary key check (code ~ '^[A-Z][A-Z0-9_]{1,39}$'),
  name_ko             text not null check (char_length(name_ko) between 1 and 40),
  -- 견적 리포트 layer_distribution 에서 어느 층에 놓일지
  skin_layer          text not null check (skin_layer in ('EPIDERMIS', 'DERMIS', 'SMAS')),
  typical_depth_mm    numeric(3, 1) check (typical_depth_mm > 0),
  downtime_days_min   smallint not null default 0 check (downtime_days_min >= 0),
  downtime_days_max   smallint not null default 0 check (downtime_days_max >= downtime_days_min),
  downtime_label      text,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now()
);
comment on table public.procedure_principles is '시술 원리(장비 계보의 뿌리). 시드 값은 예시이며 의료진 검수 필요.';

-- 시술/장비 "제품" 카탈로그. 사용자가 입력한 이름("슈링크 유니버스")을 표준 이름에 매핑.
create table public.procedure_catalog (
  id              uuid primary key default gen_random_uuid(),
  canonical_name  text not null unique check (char_length(canonical_name) between 1 and 50),
  principle_code  text not null references public.procedure_principles (code) on update cascade,
  aliases         text[] not null default '{}',
  unit            text check (unit in ('SHOT', 'CC', 'UNIT', 'VIAL', 'SESSION', 'LINE')),
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);
create index procedure_catalog_principle_code_idx on public.procedure_catalog (principle_code);
-- 별칭 검색(aliases @> array['슈링크'])용
create index procedure_catalog_aliases_gin on public.procedure_catalog using gin (aliases);

-- 쿨타임 규칙: from 원리 시술을 받은 뒤 to 원리 시술까지 최소 며칠.
-- from = to 이면 "같은 시술 반복 간격".
create table public.cooltime_rules (
  from_principle_code text not null references public.procedure_principles (code) on update cascade,
  to_principle_code   text not null references public.procedure_principles (code) on update cascade,
  min_interval_days   smallint not null check (min_interval_days between 0 and 730),
  note                text,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  primary key (from_principle_code, to_principle_code)
);
create index cooltime_rules_to_idx on public.cooltime_rules (to_principle_code);

-- -----------------------------------------------------------------------------
-- 2. 회원 기본 정보 (auth.users 와 1:1)
-- -----------------------------------------------------------------------------

create table public.profiles (
  id                  uuid primary key references auth.users (id) on delete cascade,
  nickname            text check (char_length(nickname) between 1 and 20),
  -- Storage 경로만 저장 (profile-images/{user_id}/...). URL 은 응답 때 서명해서 만든다.
  profile_image_path  text,
  onboarded_at        timestamptz,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now()
);
comment on column public.profiles.onboarded_at is 'null 이면 온보딩 문진 전 (is_onboarded = false)';

create table public.skin_preferences (
  user_id                   uuid primary key references auth.users (id) on delete cascade,
  skin_concerns             text[] not null default '{}' check (cardinality(skin_concerns) <= 3),
  pain_sensitivity          text check (pain_sensitivity in ('LOW', 'MEDIUM', 'HIGH')),
  -- 개인 회복 계수: 실제 다운타임 / 평균 다운타임. 1.00 = 평균.
  personal_recovery_factor  numeric(3, 2) not null default 1.00
                            check (personal_recovery_factor between 0.30 and 3.00),
  created_at                timestamptz not null default now(),
  updated_at                timestamptz not null default now()
);

create table public.notification_settings (
  user_id                  uuid primary key references auth.users (id) on delete cascade,
  checkup_dday_reminder    boolean not null default true,
  aicc_outbound_happycall  boolean not null default false,  -- 전화/메시지 발송은 명시적 동의 후에만
  cooltime_ready_alert     boolean not null default false,
  created_at               timestamptz not null default now(),
  updated_at               timestamptz not null default now()
);

-- 회원 가입(익명 포함) 시 1:1 행을 자동 생성.
-- 익명 사용자에게도 만드는 이유: linkIdentity 로 회원 전환할 때는 auth.users 에 새 행이
-- 생기지 않으므로(같은 id 유지), 가입 시점에 만들어 두지 않으면 전환 후 행이 없다.
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.profiles (id, nickname)
  values (
    new.id,
    nullif(left(coalesce(new.raw_user_meta_data ->> 'name',
                         new.raw_user_meta_data ->> 'nickname',
                         new.raw_user_meta_data ->> 'full_name', ''), 20), '')
  )
  on conflict (id) do nothing;
  insert into public.skin_preferences (user_id) values (new.id) on conflict do nothing;
  insert into public.notification_settings (user_id) values (new.id) on conflict do nothing;
  return new;
end;
$$;
revoke execute on function public.handle_new_user() from public, anon, authenticated;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- 동의 기록 (개인정보보호법: 민감정보·얼굴 사진은 일반 동의와 "별도" 동의가 필요)
-- 수정/삭제 없이 쌓기만 한다(감사 기록). 유형별 가장 최근 행이 현재 상태.
create table public.user_consents (
  id              uuid primary key default gen_random_uuid(),
  user_id         uuid not null references auth.users (id) on delete cascade,
  consent_type    text not null check (consent_type in (
                    'TERMS', 'PRIVACY', 'SENSITIVE_HEALTH', 'FACE_PHOTO', 'AICC_CONTACT', 'MARKETING')),
  policy_version  text not null check (char_length(policy_version) between 1 and 20),
  granted         boolean not null,
  created_at      timestamptz not null default now()
);
create index user_consents_user_type_idx on public.user_consents (user_id, consent_type, created_at desc);

-- -----------------------------------------------------------------------------
-- 3. 병원 + 운영 환경 태그 캐시 (공용 데이터, 크롤링/추출은 서버만)
-- -----------------------------------------------------------------------------

create table public.clinics (
  id          uuid primary key default gen_random_uuid(),
  name        text not null check (char_length(name) between 1 and 60),
  region      text not null default '' check (char_length(region) <= 40),  -- 예: '강남구'
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  unique (name, region)
);

create table public.clinic_env_caches (
  clinic_id                 uuid primary key references public.clinics (id) on delete cascade,
  tags                      text[] not null default '{}',   -- 예: {'#1인관리실','#원장직접시술'}
  source_review_count       integer not null default 0 check (source_review_count >= 0),
  discarded_sentence_count  integer not null default 0 check (discarded_sentence_count >= 0),
  fetched_at                timestamptz not null default now(),
  expires_at                timestamptz not null default now() + interval '7 days',
  created_at                timestamptz not null default now(),
  updated_at                timestamptz not null default now(),
  check (expires_at > fetched_at)
);
-- 만료된 캐시를 찾아 다시 수집하는 배치용
create index clinic_env_caches_expires_at_idx on public.clinic_env_caches (expires_at);

-- -----------------------------------------------------------------------------
-- 4. 채팅 (게스트도 사용 가능)
-- -----------------------------------------------------------------------------

create table public.chat_sessions (
  id               uuid primary key default gen_random_uuid(),
  user_id          uuid not null references auth.users (id) on delete cascade,
  title            text check (char_length(title) <= 60),
  last_turn_index  integer not null default 0 check (last_turn_index >= 0),
  last_message_at  timestamptz not null default now(),
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now()
);
create index chat_sessions_user_recent_idx on public.chat_sessions (user_id, last_message_at desc);

create table public.chat_attachments (
  id            uuid primary key default gen_random_uuid(),
  user_id       uuid not null references auth.users (id) on delete cascade,
  session_id    uuid references public.chat_sessions (id) on delete cascade,  -- 업로드 직후엔 null
  storage_path  text not null unique,  -- chat-attachments/{user_id}/{id}.webp
  mime_type     text not null check (mime_type in ('image/jpeg', 'image/png', 'image/webp')),
  size_bytes    integer not null check (size_bytes between 1 and 10485760),
  ocr_result    jsonb,  -- Vision OCR 로 뽑은 시술명/가격 (AI 연결 전에는 null)
  created_at    timestamptz not null default now()
);
create index chat_attachments_user_idx on public.chat_attachments (user_id, created_at desc);
create index chat_attachments_session_idx on public.chat_attachments (session_id);

create table public.chat_messages (
  id             uuid primary key default gen_random_uuid(),
  session_id     uuid not null references public.chat_sessions (id) on delete cascade,
  -- RLS 정책이 조인 없이 바로 비교할 수 있도록 user_id 를 중복 저장 (성능)
  user_id        uuid not null references auth.users (id) on delete cascade,
  turn_index     integer not null check (turn_index >= 1),
  role           text not null check (role in ('USER', 'ASSISTANT')),
  content        text not null default '' check (char_length(content) <= 8000),
  attachment_id  uuid references public.chat_attachments (id) on delete set null,
  -- ASSISTANT 메시지에 붙은 역질문 칩, 리포트 id 등 부가 정보
  metadata       jsonb not null default '{}',
  created_at     timestamptz not null default now(),
  unique (session_id, turn_index, role)
);
create index chat_messages_user_idx on public.chat_messages (user_id);
create index chat_messages_attachment_idx on public.chat_messages (attachment_id);

-- 견적 검증 리포트 (SSE ui_quote_report 이벤트 내용)
create table public.quote_reports (
  id                 uuid primary key default gen_random_uuid(),
  user_id            uuid not null references auth.users (id) on delete cascade,
  session_id         uuid references public.chat_sessions (id) on delete set null,
  clinic_id          uuid references public.clinics (id) on delete set null,
  clinic_name        text check (char_length(clinic_name) <= 60),  -- 병원 매칭 실패 대비 원문 보관
  quoted_price       integer check (quoted_price >= 0),
  price_verdict      text check (price_verdict in ('CHEAP', 'REASONABLE', 'EXPENSIVE', 'UNKNOWN')),
  summary            text check (char_length(summary) <= 200),  -- 홈 배너용 한 줄 요약
  -- AI 결과 전체. 구조가 자주 바뀔 것이라 jsonb 로 보관 (openapi.yaml 의 QuoteReport 스키마)
  payload            jsonb not null,
  created_at         timestamptz not null default now()
);
create index quote_reports_user_recent_idx on public.quote_reports (user_id, created_at desc);
create index quote_reports_session_idx on public.quote_reports (session_id);
create index quote_reports_clinic_idx on public.quote_reports (clinic_id);

-- -----------------------------------------------------------------------------
-- 5. 캘린더 일정 (회원 전용)
-- -----------------------------------------------------------------------------

create table public.schedules (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null references auth.users (id) on delete cascade,
  title       text not null check (char_length(title) between 1 and 40),
  event_date  date not null,
  importance  text not null check (importance in ('HIGH', 'NORMAL')),
  memo        text check (char_length(memo) <= 150),
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);
-- 월간 조회: where user_id = ? and event_date between ? and ?
create index schedules_user_date_idx on public.schedules (user_id, event_date);

-- -----------------------------------------------------------------------------
-- 6. 예후 다이어리 (회원 전용)
-- -----------------------------------------------------------------------------

create table public.diaries (
  id                        uuid primary key default gen_random_uuid(),
  user_id                   uuid not null references auth.users (id) on delete cascade,
  source_report_id          uuid references public.quote_reports (id) on delete set null,
  clinic_id                 uuid references public.clinics (id) on delete set null,
  clinic_name               text not null check (char_length(clinic_name) between 1 and 60),
  title                     text not null check (char_length(title) between 1 and 80),
  performed_at              date not null,
  total_paid_cost           integer check (total_paid_cost >= 0),
  status                    text not null default 'IN_RECOVERY'
                            check (status in ('IN_RECOVERY', 'SETTLED')),
  -- 아래는 D+28 정산(5-5) 때 채워진다
  settled_at                timestamptz,
  satisfaction_score        smallint check (satisfaction_score between 1 and 5),
  expected_duration_months  smallint check (expected_duration_months between 1 and 24),
  actual_downtime_days      smallint check (actual_downtime_days between 0 and 60),
  reaction_tags             text[] not null default '{}' check (cardinality(reaction_tags) <= 10),
  monthly_cost              integer check (monthly_cost >= 0),
  created_at                timestamptz not null default now(),
  updated_at                timestamptz not null default now(),
  -- 정산 상태와 정산 값이 항상 함께 다니도록
  check (
    (status = 'SETTLED' and settled_at is not null and satisfaction_score is not null
       and expected_duration_months is not null)
    or (status = 'IN_RECOVERY' and settled_at is null)
  )
);
create index diaries_user_status_idx on public.diaries (user_id, status, performed_at desc);
create index diaries_source_report_idx on public.diaries (source_report_id);
create index diaries_clinic_idx on public.diaries (clinic_id);

create table public.diary_procedures (
  id                      uuid primary key default gen_random_uuid(),
  diary_id                uuid not null references public.diaries (id) on delete cascade,
  user_id                 uuid not null references auth.users (id) on delete cascade,
  catalog_id              uuid references public.procedure_catalog (id) on delete set null,
  raw_name                text not null check (char_length(raw_name) between 1 and 50),
  shot_or_volume          text check (char_length(shot_or_volume) <= 30),
  shot_count              integer check (shot_count > 0),  -- 샷당 단가 계산용 (선택)
  price                   integer check (price >= 0),
  created_at              timestamptz not null default now()
);
create index diary_procedures_diary_idx on public.diary_procedures (diary_id);
create index diary_procedures_user_idx on public.diary_procedures (user_id);
create index diary_procedures_catalog_idx on public.diary_procedures (catalog_id);

-- 필수 촬영 체크포인트 (D-0, D+1, D+4, D+28). 다이어리 생성 때 4행을 만든다.
create table public.diary_checkpoints (
  id            uuid primary key default gen_random_uuid(),
  diary_id      uuid not null references public.diaries (id) on delete cascade,
  user_id       uuid not null references auth.users (id) on delete cascade,
  day_offset    smallint not null check (day_offset in (0, 1, 4, 28)),
  due_date      date not null,
  label         text not null check (char_length(label) <= 40),
  completed_at  timestamptz,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  unique (diary_id, day_offset)
);
create index diary_checkpoints_user_due_idx on public.diary_checkpoints (user_id, due_date);

-- 실제 촬영(업로드) 1건. 한 체크포인트에 재촬영이 있을 수 있어 1:N.
create table public.diary_checkups (
  id                     uuid primary key default gen_random_uuid(),
  checkpoint_id          uuid not null references public.diary_checkpoints (id) on delete cascade,
  diary_id               uuid not null references public.diaries (id) on delete cascade,
  user_id                uuid not null references auth.users (id) on delete cascade,
  day_offset             smallint not null check (day_offset in (0, 1, 4, 28)),
  -- face-photos 버킷 안의 경로. 6-5(사진만 파기) 후에는 null 이 되고 photo_purged_at 이 찍힌다.
  image_path             text,
  normalized_image_path  text,
  contour_svg_path       text,
  alignment_meta         jsonb,  -- {"ghost_guide_on":true,"landmark_match_score":0.92,"yaw_diff_deg":1.8}
  photo_purged_at        timestamptz,
  captured_at            timestamptz not null default now(),
  created_at             timestamptz not null default now(),
  check ((image_path is null) = (photo_purged_at is not null))
);
create index diary_checkups_diary_idx on public.diary_checkups (diary_id, day_offset);
create index diary_checkups_checkpoint_idx on public.diary_checkups (checkpoint_id);
-- 6-1 "저장된 얼굴 사진 수" 집계용 (사진이 남아 있는 행만)
create index diary_checkups_user_photos_idx on public.diary_checkups (user_id)
  where image_path is not null;

-- Vision 판독 결과 (checkup 과 1:1). AI 결과라 서버(service_role)만 쓴다.
create table public.vision_verdicts (
  checkup_id              uuid primary key references public.diary_checkups (id) on delete cascade,
  user_id                 uuid not null references auth.users (id) on delete cascade,
  confidence              text not null check (confidence in ('HIGH', 'MEDIUM', 'LOW')),
  match_rate_percent      smallint check (match_rate_percent between 0 and 100),
  redness_relief_percent  smallint check (redness_relief_percent between 0 and 100),
  embossing_status        text check (char_length(embossing_status) <= 200),
  care_precaution         text check (char_length(care_precaution) <= 300),
  model_version           text not null default 'mock-v0',
  created_at              timestamptz not null default now()
);
create index vision_verdicts_user_idx on public.vision_verdicts (user_id);

-- -----------------------------------------------------------------------------
-- 7. 장기 기억: 과거 시술 이력 (회원 전용)
--    caution_principles / active_cooltimes 는 저장하지 않고 조회 때 계산한다
--    (이력 삭제/추가 때 "재계산"을 따로 할 필요가 없어진다).
-- -----------------------------------------------------------------------------

create table public.memory_histories (
  id                    uuid primary key default gen_random_uuid(),
  user_id               uuid not null references auth.users (id) on delete cascade,
  -- MANUAL = 온보딩/과거 경험 추가, DIARY = 정산된 다이어리에서 자동 생성
  source                text not null default 'MANUAL' check (source in ('MANUAL', 'DIARY')),
  diary_id              uuid unique references public.diaries (id) on delete cascade,
  procedure_raw_name    text not null check (char_length(procedure_raw_name) between 1 and 50),
  catalog_id            uuid references public.procedure_catalog (id) on delete set null,
  performed_at          date not null,
  shot_or_volume        text check (char_length(shot_or_volume) <= 30),
  cost                  integer check (cost >= 0),
  actual_downtime_days  smallint check (actual_downtime_days between 0 and 60),
  satisfaction_score    smallint check (satisfaction_score between 1 and 5),
  reaction_tags         text[] not null default '{}' check (cardinality(reaction_tags) <= 10),
  memo                  text check (char_length(memo) <= 300),
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now(),
  check ((source = 'DIARY') = (diary_id is not null))
);
create index memory_histories_user_date_idx on public.memory_histories (user_id, performed_at desc);
create index memory_histories_catalog_idx on public.memory_histories (catalog_id);

-- -----------------------------------------------------------------------------
-- 8. 알림 (홈 배너의 unread_notification_count)
-- -----------------------------------------------------------------------------

create table public.notifications (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null references auth.users (id) on delete cascade,
  kind        text not null check (kind in ('CHECKUP_DUE', 'COOLTIME_READY', 'AICC_REPLY', 'SYSTEM')),
  title       text not null check (char_length(title) <= 60),
  body        text check (char_length(body) <= 300),
  diary_id    uuid references public.diaries (id) on delete cascade,
  read_at     timestamptz,
  created_at  timestamptz not null default now()
);
create index notifications_user_recent_idx on public.notifications (user_id, created_at desc);
create index notifications_user_unread_idx on public.notifications (user_id) where read_at is null;
create index notifications_diary_idx on public.notifications (diary_id);

-- -----------------------------------------------------------------------------
-- 9. AICC 해피콜 / 에스컬레이션 (서버만 쓰고, 본인은 읽기만)
-- -----------------------------------------------------------------------------

create table public.aicc_logs (
  id                   uuid primary key default gen_random_uuid(),
  user_id              uuid not null references auth.users (id) on delete cascade,
  diary_id             uuid not null references public.diaries (id) on delete cascade,
  direction            text not null check (direction in ('OUTBOUND', 'INBOUND')),
  day_offset           smallint check (day_offset >= 0),
  message              text not null check (char_length(message) <= 2000),
  triage_status        text check (triage_status in ('NORMAL', 'WATCH', 'CRITICAL_ESCALATION')),
  detected_red_flags   text[] not null default '{}',
  ai_auto_reply_allowed boolean,
  -- 같은 웹훅이 재전송돼도 한 번만 처리하기 위한 키 (AICC 업체가 주는 메시지 id)
  external_message_id  text unique,
  created_at           timestamptz not null default now()
);
create index aicc_logs_diary_idx on public.aicc_logs (diary_id, created_at desc);
create index aicc_logs_user_idx on public.aicc_logs (user_id);

create table public.escalation_tickets (
  id            uuid primary key default gen_random_uuid(),
  user_id       uuid not null references auth.users (id) on delete cascade,
  diary_id      uuid not null references public.diaries (id) on delete cascade,
  aicc_log_id   uuid references public.aicc_logs (id) on delete set null,
  clinic_id     uuid references public.clinics (id) on delete set null,
  clinic_name   text not null,
  priority      text not null check (priority in ('URGENT', 'HIGH', 'NORMAL')),
  status        text not null default 'OPEN' check (status in ('OPEN', 'ACKNOWLEDGED', 'CLOSED')),
  summary       text not null check (char_length(summary) <= 1000),
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now()
);
create index escalation_tickets_user_idx on public.escalation_tickets (user_id);
create index escalation_tickets_diary_idx on public.escalation_tickets (diary_id);
create index escalation_tickets_aicc_log_idx on public.escalation_tickets (aicc_log_id);
create index escalation_tickets_clinic_idx on public.escalation_tickets (clinic_id);
create index escalation_tickets_open_idx on public.escalation_tickets (status, priority)
  where status <> 'CLOSED';

-- -----------------------------------------------------------------------------
-- 10. updated_at 트리거 (updated_at 컬럼이 있는 테이블 전부)
-- -----------------------------------------------------------------------------

do $$
declare
  t text;
begin
  foreach t in array array[
    'procedure_principles', 'procedure_catalog', 'cooltime_rules',
    'profiles', 'skin_preferences', 'notification_settings',
    'clinics', 'clinic_env_caches', 'chat_sessions',
    'schedules', 'diaries', 'diary_checkpoints', 'memory_histories', 'escalation_tickets'
  ]
  loop
    execute format(
      'create trigger set_updated_at before update on public.%I
         for each row execute function public.set_updated_at()', t);
  end loop;
end;
$$;

-- -----------------------------------------------------------------------------
-- 11. RLS (Row Level Security)
--     - 정책이 하나도 없으면 "아무것도 허용 안 함" 이 기본이다.
--     - (select auth.uid()) 처럼 select 로 감싸면 행마다가 아니라 쿼리당 한 번만 계산된다.
--     - service_role 은 RLS 를 우회하므로 서버 작업에는 정책이 필요 없다.
-- -----------------------------------------------------------------------------

-- 11-1. 모든 public 테이블 RLS 켜기
do $$
declare
  t text;
begin
  foreach t in array array[
    'procedure_principles', 'procedure_catalog', 'cooltime_rules',
    'profiles', 'skin_preferences', 'notification_settings', 'user_consents',
    'clinics', 'clinic_env_caches',
    'chat_sessions', 'chat_attachments', 'chat_messages', 'quote_reports',
    'schedules', 'diaries', 'diary_procedures', 'diary_checkpoints', 'diary_checkups',
    'vision_verdicts', 'memory_histories', 'notifications', 'aicc_logs', 'escalation_tickets'
  ]
  loop
    execute format('alter table public.%I enable row level security', t);
  end loop;
end;
$$;

-- 11-2. 참조/공용 데이터: 로그인 사용자(게스트 포함)는 읽기만
create policy "read for signed-in users" on public.procedure_principles
  for select to authenticated using (true);
create policy "read for signed-in users" on public.procedure_catalog
  for select to authenticated using (true);
create policy "read for signed-in users" on public.cooltime_rules
  for select to authenticated using (true);
create policy "read for signed-in users" on public.clinics
  for select to authenticated using (true);
create policy "read for signed-in users" on public.clinic_env_caches
  for select to authenticated using (true);

-- 11-3. profiles: id 자체가 user id
create policy "owner can read" on public.profiles
  for select to authenticated using ((select auth.uid()) = id);
create policy "owner can update" on public.profiles
  for update to authenticated
  using ((select auth.uid()) = id) with check ((select auth.uid()) = id);

-- 11-4. 사용자가 직접 읽고/쓰는 1:1 설정 테이블
create policy "owner can read" on public.skin_preferences
  for select to authenticated using ((select auth.uid()) = user_id);
create policy "owner can update" on public.skin_preferences
  for update to authenticated
  using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy "owner can read" on public.notification_settings
  for select to authenticated using ((select auth.uid()) = user_id);
create policy "owner can update" on public.notification_settings
  for update to authenticated
  using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);

-- 동의 기록: 본인이 읽고 "추가"만 할 수 있다 (게스트도 채팅 시작 전에 동의할 수 있음).
create policy "owner can read" on public.user_consents
  for select to authenticated using ((select auth.uid()) = user_id);
create policy "owner can append" on public.user_consents
  for insert to authenticated with check ((select auth.uid()) = user_id);

-- 11-5. 사용자가 CRUD 하는 테이블: 본인 행 전체 권한 (for all)
do $$
declare
  t text;
begin
  foreach t in array array[
    'chat_sessions', 'chat_attachments', 'chat_messages', 'quote_reports',
    'schedules', 'diaries', 'diary_procedures', 'diary_checkpoints', 'diary_checkups',
    'memory_histories'
  ]
  loop
    execute format(
      'create policy "owner full access" on public.%I
         for all to authenticated
         using ((select auth.uid()) = user_id)
         with check ((select auth.uid()) = user_id)', t);
  end loop;
end;
$$;

-- 11-6. 서버가 쓰고 본인은 읽기만 하는 테이블
create policy "owner can read" on public.vision_verdicts
  for select to authenticated using ((select auth.uid()) = user_id);
create policy "owner can read" on public.aicc_logs
  for select to authenticated using ((select auth.uid()) = user_id);
create policy "owner can read" on public.escalation_tickets
  for select to authenticated using ((select auth.uid()) = user_id);
create policy "owner can read" on public.notifications
  for select to authenticated using ((select auth.uid()) = user_id);
-- 알림 읽음 처리(read_at)만 본인이 할 수 있게
create policy "owner can mark read" on public.notifications
  for update to authenticated
  using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);

-- 11-7. 게스트 차단 (restrictive): 위 permissive 정책과 AND 로 결합된다.
--       채팅 4개 테이블(chat_*, quote_reports)과 참조 데이터는 게스트에게 열어 둔다.
do $$
declare
  t text;
begin
  foreach t in array array[
    'profiles', 'skin_preferences', 'notification_settings',
    'schedules', 'diaries', 'diary_procedures', 'diary_checkpoints', 'diary_checkups',
    'vision_verdicts', 'memory_histories', 'notifications', 'aicc_logs', 'escalation_tickets'
  ]
  loop
    execute format(
      'create policy "members only" on public.%I
         as restrictive for all to authenticated
         using ((select public.is_guest()) is false)
         with check ((select public.is_guest()) is false)', t);
  end loop;
end;
$$;

-- 11-8. 사용자가 바꾸면 안 되는 컬럼은 update 권한을 컬럼 단위로 제한
--       (RLS 는 "어느 행" 만 막고 "어느 컬럼" 은 못 막기 때문)
revoke update on public.skin_preferences from authenticated;
grant update (skin_concerns, pain_sensitivity) on public.skin_preferences to authenticated;
revoke update on public.notifications from authenticated;
grant update (read_at) on public.notifications to authenticated;
revoke update on public.profiles from authenticated;
grant update (nickname, profile_image_path) on public.profiles to authenticated;

-- 11-9. 비로그인(anon 키만 있는 요청)에게는 아무 테이블도 노출하지 않는다.
--       (정책이 없어서 이미 막히지만, 권한 자체도 회수해 이중으로 막는다)
revoke all on all tables in schema public from anon;

-- -----------------------------------------------------------------------------
-- 12. 게스트 정리 (보관 24시간)
--     auth.users 를 지우면 cascade 로 채팅 데이터가 함께 지워진다.
--     단, Storage 파일은 cascade 되지 않으므로 서버 배치가
--       1) 이 함수로 대상 id 를 받고 2) Storage API 로 {user_id}/ 폴더를 지우고
--       3) Admin API(auth.admin.deleteUser) 로 사용자를 지운다.
-- -----------------------------------------------------------------------------

create or replace function public.list_stale_guest_users(
  p_retention interval default interval '24 hours'
)
returns setof uuid
language sql
stable
security definer
set search_path = ''
as $$
  select u.id
  from auth.users u
  where u.is_anonymous is true
    and u.created_at < now() - p_retention;
$$;
revoke execute on function public.list_stale_guest_users(interval) from public, anon, authenticated;
grant execute on function public.list_stale_guest_users(interval) to service_role;

-- -----------------------------------------------------------------------------
-- 13. Storage 버킷 (모두 비공개) + 정책
--     경로 규칙: {bucket}/{user_id}/{파일} -> 첫 폴더가 본인 id 인지로 소유 확인
--     업로드/삭제는 백엔드가 service_role 로 한다 (EXIF 제거, 용량 검사, Vision 처리 때문).
--     사용자에게는 본인 파일 "읽기" 만 열어 둔다. 보통은 백엔드가 10분짜리 서명 URL 을 준다.
-- -----------------------------------------------------------------------------

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values
  ('face-photos', 'face-photos', false, 10485760, array['image/jpeg', 'image/png', 'image/webp', 'image/svg+xml']),
  ('chat-attachments', 'chat-attachments', false, 10485760, array['image/jpeg', 'image/png', 'image/webp']),
  ('profile-images', 'profile-images', false, 5242880, array['image/jpeg', 'image/png', 'image/webp'])
on conflict (id) do nothing;

create policy "face-photos: members read own" on storage.objects
  for select to authenticated
  using (
    bucket_id = 'face-photos'
    and (storage.foldername(name))[1] = (select auth.uid())::text
    and (select public.is_guest()) is false
  );

create policy "chat-attachments: owner read own" on storage.objects
  for select to authenticated
  using (
    bucket_id = 'chat-attachments'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );

create policy "profile-images: members read own" on storage.objects
  for select to authenticated
  using (
    bucket_id = 'profile-images'
    and (storage.foldername(name))[1] = (select auth.uid())::text
    and (select public.is_guest()) is false
  );

-- -----------------------------------------------------------------------------
-- 14. 시드: 자주 쓰는 시술 원리 / 제품 / 쿨타임
--     ⚠️ 숫자는 설계 검증용 예시다. 서비스 전에 반드시 의료진 자문으로 확정할 것.
--     참조 데이터라서 seed.sql(로컬 전용)이 아니라 마이그레이션에 넣는다 (운영에도 있어야 함).
-- -----------------------------------------------------------------------------

insert into public.procedure_principles
  (code, name_ko, skin_layer, typical_depth_mm, downtime_days_min, downtime_days_max, downtime_label)
values
  ('HIFU',            '고강도 집속 초음파(HIFU)', 'SMAS',      4.5, 0, 3, '붓기·뻐근함'),
  ('MONOPOLAR_RF',    '고주파(모노폴라 RF)',      'DERMIS',    2.0, 0, 2, '홍조·열감'),
  ('MICRONEEDLE_RF',  '마이크로니들 고주파',      'DERMIS',    2.0, 2, 5, '점상 딱지·붉음'),
  ('BOTULINUM_TOXIN', '보툴리눔 톡신',            'EPIDERMIS', 0.5, 0, 1, '주사 자국'),
  ('PN_BOOSTER',      '폴리뉴클레오타이드(PN) 스킨부스터', 'DERMIS', 1.0, 1, 3, '엠보싱'),
  ('PDLLA_BOOSTER',   'PDLLA 콜라겐 부스터',      'DERMIS',    2.0, 3, 4, '엠보싱'),
  ('HA_FILLER',       '히알루론산 필러',          'DERMIS',    2.5, 1, 7, '붓기·멍'),
  ('PICO_LASER',      '피코 레이저 토닝',         'EPIDERMIS', 0.3, 0, 1, '미세 붉음');

insert into public.procedure_catalog (canonical_name, principle_code, aliases, unit) values
  ('울쎄라',    'HIFU',            array['울쎄라피', 'ulthera', '울쎄라 프라임'], 'SHOT'),
  ('슈링크',    'HIFU',            array['슈링크 유니버스', 'shurink'],          'SHOT'),
  ('리니어지',  'HIFU',            array['linearz'],                             'SHOT'),
  ('브이로',    'HIFU',            array['v-ro', 'vro'],                         'SHOT'),
  ('써마지',    'MONOPOLAR_RF',    array['써마지 FLX', 'thermage'],              'SHOT'),
  ('올리지오',  'MONOPOLAR_RF',    array['oligio'],                              'SHOT'),
  ('인모드',    'MICRONEEDLE_RF',  array['인모드 FX', '인모드 포마', 'inmode'],  'SESSION'),
  ('스킨보톡스','BOTULINUM_TOXIN', array['더모톡신', '스킨 보톡스'],            'UNIT'),
  ('보톡스',    'BOTULINUM_TOXIN', array['보톡스 주름', '사각턱 보톡스'],        'UNIT'),
  ('리쥬란',    'PN_BOOSTER',      array['리쥬란 힐러', 'rejuran'],              'CC'),
  ('쥬베룩',    'PDLLA_BOOSTER',   array['쥬베룩 볼륨', 'juvelook'],             'VIAL'),
  ('히알루론산 필러', 'HA_FILLER', array['필러', '볼 필러', '이마 필러'],        'CC'),
  ('피코토닝',  'PICO_LASER',      array['피코 토닝', 'pico toning'],            'SESSION');

insert into public.cooltime_rules (from_principle_code, to_principle_code, min_interval_days, note) values
  -- 같은 원리 반복 간격
  ('HIFU',            'HIFU',            180, '같은 층 반복 자극 최소 간격(예시)'),
  ('MONOPOLAR_RF',    'MONOPOLAR_RF',    180, '예시'),
  ('MICRONEEDLE_RF',  'MICRONEEDLE_RF',   28, '예시'),
  ('BOTULINUM_TOXIN', 'BOTULINUM_TOXIN',  90, '내성 우려로 3개월 간격(스펙 예시값)'),
  ('PN_BOOSTER',      'PN_BOOSTER',       14, '예시'),
  ('PDLLA_BOOSTER',   'PDLLA_BOOSTER',    28, '예시'),
  ('HA_FILLER',       'HA_FILLER',       180, '예시'),
  ('PICO_LASER',      'PICO_LASER',        7, '예시'),
  -- 서로 다른 원리 사이 간격
  ('HA_FILLER',       'HIFU',             14, '필러 직후 열 에너지 시술 지양(예시)'),
  ('HA_FILLER',       'MONOPOLAR_RF',     14, '예시'),
  ('BOTULINUM_TOXIN', 'HIFU',              7, '예시');
