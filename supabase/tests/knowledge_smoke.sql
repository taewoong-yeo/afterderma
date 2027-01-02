-- =============================================================================
-- 지식 베이스(20270102000000_knowledge_base.sql) 스모크 테스트. 마지막에 rollback 한다.
--   - 서버(마이그레이션 소유자)는 문서/조각을 넣을 수 있다
--   - 로그인 사용자는 읽기·검색만 되고, 쓰기는 막힌다
--   - 키워드 검색이 조사가 붙은 한국어("붓기가")도 찾는다 (trigram 보완)
--   - 의미 검색 함수가 코사인 유사도 순으로 돌려준다
-- =============================================================================

begin;

insert into auth.users (id, email, is_anonymous, raw_user_meta_data) values
  ('aaaaaaaa-0000-0000-0000-0000000000a1', 'kb@example.com', false, '{}');

insert into public.knowledge_documents (id, slug, title, principle_code, source_urls, content_hash)
values ('dddddddd-0000-0000-0000-0000000000d1', 'hifu', 'HIFU 리프팅', 'HIFU',
        array['https://pubmed.ncbi.nlm.nih.gov/40184185/'], 'test');

insert into public.knowledge_chunks
  (document_id, chunk_index, section, content, source_url, principle_code, embedding)
values
  ('dddddddd-0000-0000-0000-0000000000d1', 0, '회복 경과',
   'D+4: 대부분 붓기가 빠지고 뻐근함만 조금 남는다.', 'https://pubmed.ncbi.nlm.nih.gov/40184185/',
   'HIFU', array_fill(0.1::float8, array[1536])::extensions.vector),
  ('dddddddd-0000-0000-0000-0000000000d1', 1, '원리',
   '초음파 에너지를 한 점에 모아 열 응고점을 만든다.', 'https://pubmed.ncbi.nlm.nih.gov/40184185/',
   'HIFU', (array_fill(0.1::float8, array[1535]) || array[-5.0::float8])::extensions.vector);

set local role authenticated;
select set_config('request.jwt.claims',
  '{"sub":"aaaaaaaa-0000-0000-0000-0000000000a1","role":"authenticated","is_anonymous":false}', true);

do $$
begin
  assert (select count(*) from public.knowledge_chunks) = 2, '로그인 사용자는 조각을 읽을 수 있다';
  assert (select count(*) from public.search_knowledge_keyword('붓기', null, 5)) >= 1,
    '키워드 검색: 붓기';
  assert (select section from public.search_knowledge_keyword('D+4 붓기 정상', array['HIFU'], 5) limit 1)
    = '회복 경과', '키워드 검색: 회복 경과 조각이 1등';
  assert (select count(*) from public.search_knowledge_keyword('붓기', array['HA_FILLER'], 5)) = 0,
    '원리로 좁히면 다른 원리 조각은 빠진다';
  assert (select section from public.match_knowledge_chunks(
            array_fill(0.1::float8, array[1536])::extensions.vector, null, 5) limit 1) = '회복 경과',
    '의미 검색: 가장 가까운 벡터가 1등';
end;
$$;

-- 쓰기는 막힌다 (권한 자체가 없음)
do $$
begin
  begin
    insert into public.knowledge_documents (slug, title, source_urls, content_hash)
    values ('evil', '가짜 문서', array['https://example.com'], 'x');
    raise exception '사용자가 지식 문서를 넣을 수 있음';
  exception when insufficient_privilege then null;
  end;
  begin
    update public.knowledge_chunks set content = '바꿈';
    raise exception '사용자가 지식 조각을 바꿀 수 있음';
  exception when insufficient_privilege then null;
  end;
end;
$$;

-- 비로그인(anon)은 읽지도 못한다
reset role;
set local role anon;
do $$
begin
  begin
    perform count(*) from public.knowledge_chunks;
    raise exception 'anon 이 지식 조각을 읽을 수 있음';
  exception when insufficient_privilege then null;
  end;
end;
$$;

rollback;
