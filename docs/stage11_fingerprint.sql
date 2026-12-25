BEGIN READ ONLY;
SET TIME ZONE 'UTC';
select format('select %L,count(*),encode(sha256(convert_to(coalesce(string_agg(r,chr(10) order by r collate "C"),''''),''UTF8'')),''hex'') from (select (to_jsonb(t) - %L::text)::text r from (select * from %I.%I) t) z',relname,case when relkind='S' then 'log_cnt' else '__none__' end,nspname,relname)
from pg_class join pg_namespace on pg_namespace.oid=relnamespace where nspname='public' and relkind in ('r','S','p') order by relname
\gexec
COMMIT;
