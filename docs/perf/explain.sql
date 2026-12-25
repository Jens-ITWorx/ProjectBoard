-- PB-1201: plans for the indexed query shapes. Run after docs/perf/bulk.sql on a scratch database.
\pset pager off
select id as pid from project limit 1 \gset
select id as parent from task where number=1 limit 1 \gset
select id as prereq from task where number=9 limit 1 \gset
\echo '== 1 focus/mine: task_plan.assignee'
explain (costs off) select t.id from task t join task_plan tp on tp.task_id=t.id where tp.assignee='user42';
\echo '== 2 subtask check: task.parent_id'
explain (costs off) select id,status from task where parent_id=:'parent';
\echo '== 3 dependants: task_dependency.prerequisite_id'
explain (costs off) select task_id from task_dependency where prerequisite_id=:'prereq';
\echo '== 4 board column: (project_id,status)'
explain (costs off) select id,board_position from task where project_id=:'pid' and status='ready';
\echo '== 5 workspaces of a user: membership.subject'
explain (costs off) select workspace_id,role from membership where subject='user42';
\echo '== 6 search task title/description'
explain (costs off) select id from task where title ilike '%3fa9%' or description ilike '%3fa9%';
\echo '== 7 search project name'
explain (costs off) select id from project where name ilike '%3fa9%';
\echo '== 8 search repository full_name'
explain (costs off) select id from repository where full_name ilike '%3fa9%';
\echo '== timing: search over 50k tasks'
explain (analyze, costs off, timing off, summary on) select id from task where title ilike '%3fa9%' or description ilike '%3fa9%';
