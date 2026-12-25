-- Scratch databases only: inserts synthetic workspaces, projects and 50 000 tasks (PB-1201 measurements).
-- 200 workspaces, 1000 members, 500 projects, 50 000 tasks, plans, subtasks, prerequisites, 2000 repositories
insert into workspace(id,name) select gen_random_uuid(),'WS '||g from generate_series(1,200) g;
insert into membership(id,workspace_id,subject,role) select gen_random_uuid(),w.id,'user'||(row_number() over ()) ,'member' from workspace w, generate_series(1,5);
insert into project(id,workspace_id,key,name,description,status,next_task_number)
  select gen_random_uuid(),w.id,'P'||g,'Project '||md5(random()::text),'', 'active',101 from workspace w, generate_series(1,(select 2.5)::int+0) g limit 500;
insert into task(id,project_id,number,title,description,status,priority)
  select gen_random_uuid(),p.id,g,'Task '||md5(random()::text),'Body '||md5(random()::text)||' '||md5(random()::text),
         (array['inbox','backlog','ready','in_progress','verification','done'])[1+g%6],'normal'
  from project p, generate_series(1,100) g;
insert into task_plan(task_id,assignee,due_date) select id,'user'||(1+(abs(hashtext(id::text))%1000)),current_date+(abs(hashtext(id::text))%30) from task where number%3=0;
update task t set parent_id=(select id from task s where s.project_id=t.project_id and s.number=1) where number between 2 and 6;
insert into task_dependency(task_id,prerequisite_id) select t.id,s.id from task t join task s on s.project_id=t.project_id and s.number=t.number-1 where t.number%10=0;
insert into repository(id,workspace_id,provider,instance,external_id,full_name,default_branch,private)
  select gen_random_uuid(),w.id,'gitea','https://git.example.test',w.id::text||g,'org/repo-'||md5(random()::text),'main',false from workspace w, generate_series(1,10) g;
analyze;
select (select count(*) from task) tasks,(select count(*) from task_plan) plans,(select count(*) from membership) members,(select count(*) from project) projects,(select count(*) from repository) repos;
