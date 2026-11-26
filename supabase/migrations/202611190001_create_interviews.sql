-- Run once in the Supabase SQL editor, or apply with your normal migration workflow.
begin;

create table public.interviews (
    id uuid primary key,
    state jsonb not null,
    revision integer not null default 0 check (revision >= 0),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint interview_state_object check (jsonb_typeof(state) = 'object'),
    constraint interview_id_matches_state check (
        state ->> 'id' is not null and state ->> 'id' = id::text
    )
);

alter table public.interviews enable row level security;
-- Only FastAPI may access this table. Unity never holds an administrative key.
revoke all on public.interviews from public, anon, authenticated;
grant usage on schema public to service_role;
grant select, insert, update on public.interviews to service_role;

create function public.touch_interview_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

revoke all on function public.touch_interview_updated_at() from public, anon, authenticated;

create trigger interviews_updated_at
before update on public.interviews
for each row execute function public.touch_interview_updated_at();

commit;
