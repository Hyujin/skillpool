BEGIN READ ONLY;
SELECT 'tables',count(*) FROM pg_tables WHERE schemaname='public';
SELECT 'null dates/allocations',count(*) FROM employee_projects WHERE assignment_status='ACTIVE' AND (start_date IS NULL OR end_date IS NULL OR allocation_percent IS NULL);
SELECT 'unvalidated',count(*) FROM pg_constraint WHERE connamespace='public'::regnamespace AND NOT convalidated;
SELECT 'employee number duplicates',count(*) FROM (SELECT lower(employee_number) FROM employee_employment WHERE employee_number IS NOT NULL GROUP BY 1 HAVING count(*)>1) x;
SELECT 'missing number claims',count(*) FROM employee_employment e WHERE employee_number IS NOT NULL AND NOT EXISTS (SELECT FROM hr_employee_number_claims WHERE number_key=lower(e.employee_number));
SELECT 'overlapping episodes',count(*) FROM hr_employment_episodes a JOIN hr_employment_episodes b ON a.id<b.id AND a.personnel_id=b.personnel_id AND daterange(a.starts_on,a.ends_before) && daterange(b.starts_on,b.ends_before);
SELECT 'classification differences',count(*) FROM ((SELECT personnel_id,id,starts_on,ends_before,classification FROM hr_employment_episodes EXCEPT ALL SELECT * FROM hr_classification_periods) UNION ALL (SELECT * FROM hr_classification_periods EXCEPT ALL SELECT personnel_id,id,starts_on,ends_before,classification FROM hr_employment_episodes)) diff;
SELECT 'legacy graph differences',count(*) FROM ((SELECT employee_id,reporting_manager_id,daterange(hire_date,separation_date,'[)') FROM employee_employment WHERE reporting_manager_id IS NOT NULL AND hire_date IS NOT NULL EXCEPT ALL SELECT * FROM hr_reporting_graph_edges) UNION ALL (SELECT * FROM hr_reporting_graph_edges EXCEPT ALL SELECT employee_id,reporting_manager_id,daterange(hire_date,separation_date,'[)') FROM employee_employment WHERE reporting_manager_id IS NOT NULL AND hire_date IS NOT NULL)) diff;
WITH RECURSIVE paths(node,seen,d,cycle) AS (
 SELECT reporting_manager_id,ARRAY[subject_id],valid_during,subject_id=reporting_manager_id FROM hr_reporting_graph_edges
 UNION ALL SELECT g.reporting_manager_id,seen||node,d*g.valid_during,g.reporting_manager_id=ANY(seen||node) FROM paths JOIN hr_reporting_graph_edges g ON g.subject_id=node AND g.valid_during && d WHERE NOT cycle
) SELECT 'historical cycles',count(*) FROM paths WHERE cycle;
SELECT 'eligible scoped HR',count(distinct e.id) FROM hr_scope_grants g JOIN employees e ON e.id=g.actor_id CROSS JOIN LATERAL skillpool_account_access(e.id,(now() AT TIME ZONE 'Asia/Manila')::date) a WHERE e.role='hr' AND a.account_active AND a.eligibility='ELIGIBLE';
SELECT e.role,a.account_active,a.eligibility,count(*) FROM employees e CROSS JOIN LATERAL skillpool_account_access(e.id,(now() AT TIME ZONE 'Asia/Manila')::date) a GROUP BY 1,2,3 ORDER BY 1,2,3;
COMMIT;
