-- =============================================================================
-- AI 답변용 지식 베이스 (RAG: Retrieval-Augmented Generation = "찾아서 보여 주고 답하게 하기")
--
-- 설명 문서: docs/ai/README.md, docs/ai/ontology.md
-- 원문: docs/ai/knowledge/*.md (공개 자료를 우리 말로 요약, 조각마다 출처 URL 필수)
-- 적재: backend/scripts/ingest_knowledge.py (조각내기 → 임베딩 → upsert, 서버 비밀 키로)
--
-- 큰 원칙
--   1. 지식은 "공용 참조 데이터" 다. 로그인 사용자(게스트 포함)는 읽기만, 쓰기는 service_role(적재 스크립트)만.
--   2. 조각(chunk)마다 source_url 이 반드시 있다 (출처 없는 문장은 답변 근거로 쓰지 않는다).
--   3. 조각은 온톨로지(procedure_principles)에 연결된다 → "슈링크" 질문이 HIFU 문서로 이어진다.
--   4. 검색은 두 가지를 모두 준비한다.
--      - 키워드: tsvector('simple') + pg_trgm. 한국어 형태소 사전이 기본 Postgres 에 없어서
--        'simple'(공백 단위) 로 자르고, 조사가 붙은 말("붓기가")은 글자 3개 묶음(trigram) 유사도로 보완한다.
--      - 의미: pgvector 의 vector(1536) + 코사인 거리. 임베딩은 Gemini gemini-embedding-2 (1536차원. HNSW 인덱스가 2,000차원까지라 기본 3072 대신 1536).
-- =============================================================================

create extension if not exists vector with schema extensions;
create extension if not exists pg_trgm with schema extensions;

-- -----------------------------------------------------------------------------
-- 1. 문서 (knowledge/*.md 파일 1개 = 1행)
-- -----------------------------------------------------------------------------
create table public.knowledge_documents (
  id              uuid primary key default gen_random_uuid(),
  slug            text not null unique check (slug ~ '^[a-z0-9_]{2,40}$'),   -- 파일 이름 (hifu)
  title           text not null check (char_length(title) between 1 and 80),
  principle_code  text references public.procedure_principles (code) on update cascade,
  source_urls     text[] not null check (cardinality(source_urls) >= 1),
  content_hash    text not null,  -- 파일 내용 해시. 바뀐 문서만 다시 임베딩하려고 둔다.
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);
create index knowledge_documents_principle_idx on public.knowledge_documents (principle_code);

-- -----------------------------------------------------------------------------
-- 2. 조각 (문서의 "## 소제목" 1개 = 1행). 검색과 인용의 단위.
-- -----------------------------------------------------------------------------
create table public.knowledge_chunks (
  id              uuid primary key default gen_random_uuid(),
  document_id     uuid not null references public.knowledge_documents (id) on delete cascade,
  chunk_index     smallint not null check (chunk_index >= 0),
  section         text not null check (char_length(section) between 1 and 40),  -- 원리, 회복 경과 …
  content         text not null check (char_length(content) between 1 and 4000),
  source_url      text not null check (source_url ~ '^https://'),
  -- 온톨로지 연결: 조각이 설명하는 원리. 원리 → 카탈로그(제품 이름) 는 procedure_catalog 로 이어진다.
  principle_code  text references public.procedure_principles (code) on update cascade,
  -- 키워드 검색용. 소제목 + 본문을 공백 단위로 자른 단어 목록 (자동 계산, 직접 넣지 않음)
  tsv             tsvector generated always as
                    (to_tsvector('simple'::regconfig, section || ' ' || content)) stored,
  -- 의미 검색용 임베딩 (적재 스크립트가 채운다. 키가 없으면 null 로 두고 키워드 검색만 쓴다)
  embedding       extensions.vector(1536),
  embedding_model text,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  unique (document_id, chunk_index)
);
create index knowledge_chunks_principle_idx on public.knowledge_chunks (principle_code);
create index knowledge_chunks_tsv_idx on public.knowledge_chunks using gin (tsv);
create index knowledge_chunks_trgm_idx on public.knowledge_chunks
  using gin (content extensions.gin_trgm_ops);
-- HNSW: 근사 최근접 이웃 인덱스. 조각이 수천 개가 넘어가도 의미 검색이 빠르게 유지된다.
create index knowledge_chunks_embedding_idx on public.knowledge_chunks
  using hnsw (embedding extensions.vector_cosine_ops);

create trigger set_updated_at before update on public.knowledge_documents
  for each row execute function public.set_updated_at();
create trigger set_updated_at before update on public.knowledge_chunks
  for each row execute function public.set_updated_at();

-- -----------------------------------------------------------------------------
-- 3. RLS: 로그인 사용자는 읽기만. 쓰기 정책을 만들지 않으므로 service_role 만 쓸 수 있다.
-- -----------------------------------------------------------------------------
alter table public.knowledge_documents enable row level security;
alter table public.knowledge_chunks enable row level security;

create policy "read for signed-in users" on public.knowledge_documents
  for select to authenticated using (true);
create policy "read for signed-in users" on public.knowledge_chunks
  for select to authenticated using (true);

-- 정책이 없어 이미 막히지만, 권한 자체도 회수해 이중으로 막는다.
revoke all on public.knowledge_documents, public.knowledge_chunks from anon;
revoke insert, update, delete, truncate on public.knowledge_documents, public.knowledge_chunks
  from authenticated;

-- -----------------------------------------------------------------------------
-- 4. 검색 함수 (PostgREST 에서 /rest/v1/rpc/<이름> 으로 부른다)
--    security invoker(기본값) 라서 부르는 사용자의 RLS 가 그대로 적용된다.
-- -----------------------------------------------------------------------------

-- 키워드 검색: 단어 일치(ts_rank) + 글자 3개 묶음 유사도(word_similarity) 를 더한 점수.
--   p_principles 가 있으면 그 원리 조각만 본다 (온톨로지로 좁히기).
create or replace function public.search_knowledge_keyword(
  p_query text,
  p_principles text[] default null,
  p_limit integer default 5
)
returns table (
  chunk_id uuid, document_slug text, title text, section text, content text,
  source_url text, principle_code text, score real
)
language sql
stable
set search_path = ''
as $$
  -- 질문을 단어로 잘라 "단어1:* | 단어2:* | ..." (OR + 앞부분 일치) 검색식을 만든다.
  --   OR: 질문의 단어가 전부 들어 있지 않아도 찾게 (websearch 는 AND 라 한국어 질문에 너무 엄격하다)
  --   :* : '붓기' 가 '붓기가', '붓기는' 에도 맞게 (조사가 뒤에 붙는 한국어에 잘 맞는다)
  with words as (
    select distinct w
    from regexp_split_to_table(
           regexp_replace(lower(p_query), '[^[:alnum:]가-힣]+', ' ', 'g'), '\s+') as w
    where char_length(w) >= 1 and w <> ''
  ),
  q as (
    select to_tsquery('simple'::regconfig,
             (select string_agg(quote_literal(w) || ':*', ' | ') from words)) as tsq
  ),
  scored as (
    select c.*, d.slug, d.title,
           coalesce(ts_rank(c.tsv, q.tsq), 0)
             + extensions.word_similarity(p_query, c.section || ' ' || c.content) as s,
           coalesce(c.tsv @@ q.tsq, false) as hit
    from public.knowledge_chunks c
    join public.knowledge_documents d on d.id = c.document_id
    cross join q
    where p_principles is null or c.principle_code = any (p_principles)
  )
  select id, slug, title, section, content, source_url, principle_code, s::real
  from scored
  where hit or s > 0.3
  order by s desc, id
  limit least(greatest(p_limit, 1), 20);
$$;

-- 의미 검색: 질문 임베딩과 조각 임베딩의 코사인 유사도(1 - 코사인 거리) 순.
create or replace function public.match_knowledge_chunks(
  p_embedding extensions.vector(1536),
  p_principles text[] default null,
  p_limit integer default 5
)
returns table (
  chunk_id uuid, document_slug text, title text, section text, content text,
  source_url text, principle_code text, score real
)
language sql
stable
set search_path = ''
as $$
  select c.id, d.slug, d.title, c.section, c.content, c.source_url, c.principle_code,
         (1 - (c.embedding operator(extensions.<=>) p_embedding))::real as score
  from public.knowledge_chunks c
  join public.knowledge_documents d on d.id = c.document_id
  where c.embedding is not null
    and (p_principles is null or c.principle_code = any (p_principles))
  order by c.embedding operator(extensions.<=>) p_embedding, c.id
  limit least(greatest(p_limit, 1), 20);
$$;

revoke execute on function public.search_knowledge_keyword(text, text[], integer) from public, anon;
revoke execute on function public.match_knowledge_chunks(extensions.vector, text[], integer)
  from public, anon;
grant execute on function public.search_knowledge_keyword(text, text[], integer)
  to authenticated, service_role;
grant execute on function public.match_knowledge_chunks(extensions.vector, text[], integer)
  to authenticated, service_role;
