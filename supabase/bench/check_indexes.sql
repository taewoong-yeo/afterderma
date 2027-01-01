-- =============================================================================
-- 인덱스 점검 SQL (읽기 전용, 어느 DB 에서 돌려도 안전하다 — 호스팅 Supabase SQL Editor 포함)
--   1) 인덱스가 없는 외래 키 컬럼
--   2) 다른 인덱스의 "앞부분"과 똑같아서 겹치는 인덱스
--   3) 한 번도 안 쓰인 인덱스 (통계 초기화 이후 기준, 운영 DB 에서 의미가 있음)
-- =============================================================================

-- 1) 외래 키인데, 그 컬럼(들)로 "시작하는" 일반 인덱스가 없는 것.
--    없으면 부모 행 삭제(cascade) 때마다 자식 테이블 전체를 훑는다.
--    부분 인덱스(where ...)는 모든 행을 담지 않으므로 인정하지 않는다.
select c.conrelid::regclass as "테이블",
       string_agg(a.attname, ', ' order by k.ord) as "외래 키 컬럼",
       c.confrelid::regclass as "가리키는 테이블"
from pg_constraint c
cross join lateral unnest(c.conkey) with ordinality k(attnum, ord)
join pg_attribute a on a.attrelid = c.conrelid and a.attnum = k.attnum
where c.contype = 'f'
  and c.connamespace = 'public'::regnamespace
  and not exists (
    select 1 from pg_index i
    where i.indrelid = c.conrelid
      and i.indpred is null
      and (i.indkey::int2[])[0:cardinality(c.conkey) - 1] @> c.conkey
      and (i.indkey::int2[])[0:cardinality(c.conkey) - 1] <@ c.conkey
  )
group by c.conrelid, c.confrelid, c.conname
order by 1;

-- 2) 겹치는 인덱스: A 의 컬럼 목록이 B 의 컬럼 목록 앞부분과 같으면 A 는 보통 필요 없다.
--    (예외: A 가 unique/PK 라서 "중복 금지" 역할을 할 때, 부분 인덱스일 때)
select a.indrelid::regclass as "테이블",
       a.indexrelid::regclass as "겹치는 인덱스(지워도 되는 쪽)",
       b.indexrelid::regclass as "대신할 수 있는 인덱스"
from pg_index a
join pg_index b on a.indrelid = b.indrelid and a.indexrelid <> b.indexrelid
join pg_class ac on ac.oid = a.indexrelid
where ac.relnamespace = 'public'::regnamespace
  and not a.indisunique
  and a.indpred is null and b.indpred is null
  and a.indexprs is null and b.indexprs is null
  and (select amname from pg_am where oid = ac.relam) = 'btree'
  and cardinality(a.indkey::int2[]) <= cardinality(b.indkey::int2[])
  -- 슬라이스([0:n-1])끼리 비교해야 배열 시작 번호가 같아져서 = 비교가 된다
  and (b.indkey::int2[])[0:cardinality(a.indkey::int2[]) - 1] = (a.indkey::int2[])[0:cardinality(a.indkey::int2[]) - 1]
  and (b.indoption::int2[])[0:cardinality(a.indkey::int2[]) - 1] = (a.indoption::int2[])[0:cardinality(a.indkey::int2[]) - 1]
order by 1;

-- 3) 통계 초기화 이후 한 번도 스캔되지 않은 인덱스 (PK/unique 제외). 운영 DB 에서 몇 주 지난 뒤 보면 좋다.
select s.relname as "테이블", s.indexrelname as "인덱스", s.idx_scan as "스캔 횟수",
       pg_size_pretty(pg_relation_size(s.indexrelid)) as "크기"
from pg_stat_user_indexes s
join pg_index i on i.indexrelid = s.indexrelid
where s.schemaname = 'public' and not i.indisunique and s.idx_scan = 0
order by pg_relation_size(s.indexrelid) desc;
