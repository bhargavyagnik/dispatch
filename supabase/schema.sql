begin;
create schema if not exists extensions;
create extension if not exists pgcrypto with schema extensions;
create extension if not exists supabase_vault with schema vault;

create table if not exists public.agents (
 slug text primary key check (slug ~ '^[a-z][a-z0-9_-]*$'),
 display_name text not null, color text not null check (color ~ '^#[0-9a-fA-F]{6}$'),
 kind text not null check (kind in ('cli','http','webhook','mock')),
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
create table if not exists public.tasks (
 id uuid primary key default gen_random_uuid(), device_id uuid references public.devices on delete set null,
 source text not null default 'watch' check(source in ('watch','phone','curl')),
 transcript text not null check(char_length(trim(transcript)) between 1 and 4000),
 prompt text, requested_agent text not null default 'auto', routed_agent text references public.agents,
 status text not null default 'queued' check(status in ('queued','running','completed','failed')),
 simulated boolean not null default false, summary text check(char_length(summary)<=140),
 full_report text, error text, created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create index if not exists tasks_queue on public.tasks(status,created_at);
create index if not exists tasks_recent on public.tasks(created_at desc);
create table if not exists public.task_events (
 id bigserial primary key, task_id uuid not null references public.tasks on delete cascade,
 ts timestamptz not null default now(), level text not null default 'info', message text not null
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
revoke all on public.agents,public.devices,public.tasks,public.task_events from public,anon,authenticated;
grant select on public.agents,public.tasks,public.task_events to anon;
grant all on public.agents,public.devices,public.tasks,public.task_events to service_role;
grant usage,select on sequence public.task_events_id_seq to service_role;
drop policy if exists enabled_read on public.agents;
create policy enabled_read on public.agents for select to anon using(enabled);
drop policy if exists feed_read on public.tasks;
create policy feed_read on public.tasks for select to anon using(true);
drop policy if exists events_read on public.task_events;
create policy events_read on public.task_events for select to anon using(true);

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
