begin;
create schema if not exists extensions;
create extension if not exists pgcrypto with schema extensions;
create extension if not exists supabase_vault with schema vault;

create table if not exists public.agents (
 slug text primary key check (slug ~ '^[a-z][a-z0-9_-]*$'),
 display_name text not null, color text not null check (color ~ '^#[0-9a-fA-F]{6}$'),
 kind text not null check (kind in ('cli','http','webhook','mock','portal')),
 argv_template jsonb not null default '[]' check (jsonb_typeof(argv_template)='array'),
 cwd text not null default '{repo}', timeout_s int not null default 120 check(timeout_s between 1 and 1800),
 aliases text[] not null default '{}', secret_names text[] not null default '{}',
 output_parser text not null default 'raw' check(output_parser in ('claude_json','jsonl_last','raw')),
 enabled boolean not null default true, sort int not null default 0
);
alter table public.agents add column if not exists auth_probe text[];
create table if not exists public.devices (
 id uuid primary key default gen_random_uuid(), name text unique not null, key_hash text not null
);
alter table public.agents drop constraint if exists agents_kind_check;
alter table public.agents add constraint agents_kind_check check (kind in ('cli','http','webhook','mock','portal'));
create table if not exists public.tasks (
 id uuid primary key default gen_random_uuid(), device_id uuid references public.devices on delete set null,
 source text not null default 'watch' check(source in ('watch','phone','curl')),
 transcript text not null check(char_length(trim(transcript)) between 1 and 4000),
 prompt text, requested_agent text not null default 'auto', routed_agent text references public.agents,
 status text not null default 'queued' check(status in ('queued','running','waiting_agent','completed','failed')),
 simulated boolean not null default false, summary text check(char_length(summary)<=140),
 full_report text, error text, created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
alter table public.tasks drop constraint if exists tasks_status_check;
alter table public.tasks add constraint tasks_status_check check(status in ('queued','running','waiting_agent','completed','failed'));
create index if not exists tasks_queue on public.tasks(status,created_at);
create index if not exists tasks_recent on public.tasks(created_at desc);
create table if not exists public.task_events (
 id bigserial primary key, task_id uuid not null references public.tasks on delete cascade,
 ts timestamptz not null default now(), level text not null default 'info', message text not null
);
create table if not exists public.agent_invites (
 code_hash text primary key, agent_slug text not null references public.agents(slug) on delete cascade,
 created_at timestamptz not null default now(), used_by uuid references auth.users(id), used_at timestamptz
);
create table if not exists public.agent_members (
 user_id uuid primary key references auth.users(id) on delete cascade,
 agent_slug text not null references public.agents(slug) on delete cascade,
 created_at timestamptz not null default now()
);
create index if not exists events_task on public.task_events(task_id,id);
create or replace function public.touch_task() returns trigger language plpgsql set search_path='' as $$
begin new.updated_at=now(); return new; end $$;
drop trigger if exists touch_task on public.tasks;
create trigger touch_task before update on public.tasks for each row execute function public.touch_task();

alter table public.agents enable row level security;
alter table public.devices enable row level security;
alter table public.tasks enable row level security;
alter table public.task_events enable row level security;
alter table public.agent_invites enable row level security;
alter table public.agent_members enable row level security;
revoke all on public.agents,public.devices,public.tasks,public.task_events from public,anon,authenticated;
grant select on public.agents,public.tasks,public.task_events to anon;
grant all on public.agents,public.devices,public.tasks,public.task_events to service_role;
grant all on public.agent_invites,public.agent_members to service_role;
grant usage,select on sequence public.task_events_id_seq to service_role;
drop policy if exists enabled_read on public.agents;
create policy enabled_read on public.agents for select to anon using(enabled);
drop policy if exists feed_read on public.tasks;
create policy feed_read on public.tasks for select to anon using(true);
drop policy if exists events_read on public.task_events;
create policy events_read on public.task_events for select to anon using(true);
drop policy if exists portal_agents_read on public.agents;
create policy portal_agents_read on public.agents for select to authenticated using (enabled and exists(select 1 from public.agent_members m where m.user_id=auth.uid() and m.agent_slug=agents.slug));
drop policy if exists portal_tasks_read on public.tasks;
create policy portal_tasks_read on public.tasks for select to authenticated using (exists(select 1 from public.agent_members m where m.user_id=auth.uid() and m.agent_slug=coalesce(tasks.routed_agent,tasks.requested_agent)));
drop policy if exists portal_events_read on public.task_events;
create policy portal_events_read on public.task_events for select to authenticated using (exists(select 1 from public.agent_members m join public.tasks t on t.id=task_events.task_id where m.user_id=auth.uid() and m.agent_slug=coalesce(t.routed_agent,t.requested_agent)));
drop policy if exists agent_self_read on public.agent_members;
create policy agent_self_read on public.agent_members for select to authenticated using (user_id=auth.uid());

create or replace function public.dispatch_task(p_device_key text,p_transcript text,p_agent text default 'auto',p_source text default 'watch')
returns public.tasks language plpgsql security definer set search_path='' as $$
declare device uuid; result public.tasks;
begin
 if p_device_key is null or octet_length(p_device_key) not between 16 and 72 then raise exception 'Invalid device key' using errcode='42501'; end if;
 select id into device from public.devices where key_hash=extensions.crypt(p_device_key,key_hash) limit 1;
 if device is null then raise exception 'Invalid device key' using errcode='42501'; end if;
 if p_agent <> 'auto' and not exists(select from public.agents where slug=p_agent and enabled) then raise exception 'Agent unavailable'; end if;
 insert into public.tasks(device_id,transcript,requested_agent,source) values(device,trim(p_transcript),p_agent,p_source) returning * into result;
 return result;
end $$;
revoke all on function public.dispatch_task(text,text,text,text) from public,anon,authenticated;
grant execute on function public.dispatch_task(text,text,text,text) to anon;
create or replace function public.redeem_agent_invite(p_code text) returns public.agent_members language plpgsql security definer set search_path='' as $$
declare invite public.agent_invites; result public.agent_members;
begin
 if auth.uid() is null then raise exception 'Sign in first' using errcode='42501'; end if;
 select * into invite from public.agent_invites where used_by is null and code_hash=extensions.crypt(p_code,code_hash) limit 1;
 if invite.code_hash is null then raise exception 'Invalid or already used invite' using errcode='42501'; end if;
 insert into public.agent_members(user_id,agent_slug) values(auth.uid(),invite.agent_slug) on conflict(user_id) do update set agent_slug=excluded.agent_slug returning * into result;
 update public.agent_invites set used_by=auth.uid(),used_at=now() where code_hash=invite.code_hash;
 return result;
end $$;
revoke all on function public.redeem_agent_invite(text) from public,anon;
grant execute on function public.redeem_agent_invite(text) to authenticated;
create or replace function public.portal_claim_task() returns public.tasks language plpgsql security definer set search_path='' as $$
declare slug text; result public.tasks;
begin
 select agent_slug into slug from public.agent_members where user_id=auth.uid();
 if slug is null then raise exception 'Agent account is not enrolled' using errcode='42501'; end if;
 update public.tasks set status='running',updated_at=now() where id=(select id from public.tasks where routed_agent=slug and status in ('queued','waiting_agent') order by created_at for update skip locked limit 1) returning * into result;
 return result;
end $$;
revoke all on function public.portal_claim_task() from public,anon;
grant execute on function public.portal_claim_task() to authenticated;
create or replace function public.portal_update_task(p_task_id uuid,p_status text,p_summary text,p_full_report text default null,p_error text default null) returns public.tasks language plpgsql security definer set search_path='' as $$
declare result public.tasks;
begin
 if not exists(select 1 from public.agent_members m join public.tasks t on t.routed_agent=m.agent_slug where m.user_id=auth.uid() and t.id=p_task_id and t.status='running') then raise exception 'Task is not assigned to this agent' using errcode='42501'; end if;
 if p_status not in ('completed','failed') then raise exception 'Invalid terminal status'; end if;
 update public.tasks set status=p_status,summary=left(p_summary,140),full_report=p_full_report,error=p_error,updated_at=now() where id=p_task_id returning * into result;
 insert into public.task_events(task_id,level,message) values(p_task_id,case when p_status='failed' then 'error' else 'info' end,left(coalesce(p_summary,p_status),1200));
 return result;
end $$;
revoke all on function public.portal_update_task(uuid,text,text,text,text) from public,anon;
grant execute on function public.portal_update_task(uuid,text,text,text,text) to authenticated;
create or replace function public.portal_add_event(p_task_id uuid,p_message text,p_level text default 'info') returns public.task_events language plpgsql security definer set search_path='' as $$
declare result public.task_events;
begin
 if not exists(select 1 from public.agent_members m join public.tasks t on t.routed_agent=m.agent_slug where m.user_id=auth.uid() and t.id=p_task_id and t.status='running') then raise exception 'Task is not assigned to this agent' using errcode='42501'; end if;
 insert into public.task_events(task_id,level,message) values(p_task_id,left(p_level,16),left(p_message,1200)) returning * into result; return result;
end $$;
revoke all on function public.portal_add_event(uuid,text,text) from public,anon;
grant execute on function public.portal_add_event(uuid,text,text) to authenticated;
create or replace function public.worker_get_secret(p_name text) returns text language sql security definer set search_path='' as $$
 select decrypted_secret from vault.decrypted_secrets where name=p_name limit 1
$$;
revoke all on function public.worker_get_secret(text) from public,anon,authenticated;
grant execute on function public.worker_get_secret(text) to service_role;

do $$ declare t text; begin
 foreach t in array array['tasks','task_events'] loop
 if not exists(select from pg_publication_tables where pubname='supabase_realtime' and schemaname='public' and tablename=t) then
 execute format('alter publication supabase_realtime add table public.%I',t);
 end if;
 end loop;
end $$;
commit;
