-- Whoop Accountability Bot: Supabase schema
-- Draai dit één keer in de Supabase SQL editor van je project.

create table if not exists steps_log (
    id bigint generated always as identity primary key,
    created_at timestamptz not null default now(),
    step_count integer not null
);

create index if not exists steps_log_created_at_idx on steps_log (created_at desc);

create table if not exists accountability_log (
    id bigint generated always as identity primary key,
    created_at timestamptz not null default now(),
    event_type text not null,       -- bv 'nudge_sent', 'goal_reached_check', 'reply_confirmed'
    details jsonb
);

create index if not exists accountability_log_created_at_idx on accountability_log (created_at desc);
create index if not exists accountability_log_event_type_idx on accountability_log (event_type);

-- Deze tabellen worden alleen benaderd via de service_role key (vanuit het
-- script en vanuit de iPhone Shortcut), dus Row Level Security kan uitstaan
-- of je zet 'm aan met een policy die alleen service_role toelaat:
alter table steps_log enable row level security;
alter table accountability_log enable row level security;

create policy "service role only - steps_log"
    on steps_log for all
    using (auth.role() = 'service_role')
    with check (auth.role() = 'service_role');

create policy "service role only - accountability_log"
    on accountability_log for all
    using (auth.role() = 'service_role')
    with check (auth.role() = 'service_role');

-- Alleen-lezen toegang voor de anon key (nodig voor het streak-dashboard,
-- dashboard/index.html, dat rechtstreeks vanuit de browser leest). De anon
-- key mag NOOIT schrijven, dat blijft voorbehouden aan de service_role key
-- (gebruikt door het script en de telegram-webhook Edge Function).
create policy "anon read only - steps_log"
    on steps_log for select
    to anon
    using (true);

create policy "anon read only - accountability_log"
    on accountability_log for select
    to anon
    using (true);
