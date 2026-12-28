-- RokSponsor database v4 (Supabase / Postgres 15+).
-- Run once in the Supabase SQL editor on a NEW project (or after a backup). Then, optionally, seed demo accounts:
--   SUPABASE_URL=… SUPABASE_SERVICE_ROLE_KEY=… node database/seed/seed.mjs
--
-- Where the rules live: in the FastAPI backend (backend/app/services). The backend connects with DATABASE_URL and is
-- the only thing that reads or writes these tables. The browser uses Supabase only to sign in and to upload files
-- into its own org folder, so every table below is closed to the browser (no grants to anon/authenticated).
-- Row-level security stays switched on with no policies as a second lock.
-- Money is stored in US dollars. Timestamps are timestamptz.

create extension if not exists pgcrypto;

-- ---------- types ----------
do $$ begin create type user_role as enum ('organizer', 'sponsor'); exception when duplicate_object then null; end $$;
do $$ begin create type request_status as enum ('sent', 'opened', 'talking', 'agreed', 'done', 'not_a_fit', 'withdrawn'); exception when duplicate_object then null; end $$;
alter type request_status add value if not exists 'cancelled';   -- the event was cancelled, or its new date didn't work
do $$ begin create type status_source as enum ('web', 'telegram', 'system'); exception when duplicate_object then null; end $$;

-- ---------- organizations and people ----------
create table if not exists orgs (
  id uuid primary key default gen_random_uuid(),
  kind user_role not null,
  name text not null,
  short text,
  mark text,                                   -- 1–3 letters in the logo square
  color text not null default '#0F1A16',
  kind_label text,                             -- "Rides and delivery"
  size text,                                   -- Small | Medium | Large
  city text,
  about text,
  cover text,                                  -- image URL or storage path
  reply_days int,
  delivered int not null default 0,            -- organizers: reports sent
  policy jsonb,                                -- sponsors: {name, pages, path, uploadedAt}
  contact_public jsonb not null default '{}',  -- {name, role}: shown to everyone signed in
  team jsonb not null default '[]',            -- [{name, role, mark}]
  desk_status text not null default 'none' check (desk_status in ('none', 'waiting', 'connected')),
  desk_chat_id bigint,                         -- Telegram staff group, set by the bot
  desk_group_name text,
  desk_connected_at timestamptz,
  demo boolean not null default false,
  created_at timestamptz not null default now()
);

-- contact details are private: see can_see_contact() below
create table if not exists org_contacts (
  org_id uuid primary key references orgs (id) on delete cascade,
  telegram text, phone text, email text
);

create table if not exists profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  org_id uuid not null references orgs (id) on delete cascade,
  role user_role not null,
  name text not null,
  email text,
  currency text not null default 'USD' check (currency in ('USD', 'KHR')),
  telegram_username text,
  telegram_user_id bigint,
  telegram_linked boolean not null default false,
  phone text,
  demo boolean not null default false,
  demo_key text unique,                -- seed id ("u-sokha") so the sign-in page's demo buttons work
  created_at timestamptz not null default now()
);
create index if not exists profiles_org on profiles (org_id);
create unique index if not exists profiles_tg on profiles (telegram_user_id) where telegram_user_id is not null;

create table if not exists telegram_link_tokens (
  token text primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  org_id uuid not null references orgs (id) on delete cascade,
  purpose text not null check (purpose in ('person', 'desk')),
  created_at timestamptz not null default now(),
  used_at timestamptz,
  expires_at timestamptz not null default now() + interval '1 day'
);

-- ---------- events (organizers) ----------
create table if not exists events (
  id uuid primary key default gen_random_uuid(),
  org_id uuid not null references orgs (id) on delete cascade,
  name text not null,
  type text, description text, city text, venue text,
  date_kind text not null default 'one' check (date_kind in ('one', 'range', 'not_fixed')),
  start_date date, end_date date,
  guests int, guests_last int,
  audience text, age text, cover text,
  needs jsonb not null default '[]',      -- [{label, on, source:{page}}]
  offers jsonb not null default '[]',     -- ["Logo on the backdrop", ...]
  proposal jsonb,                         -- {name, pages, size, path}
  fields jsonb not null default '{}',     -- AI provenance per field
  extra jsonb not null default '[]',      -- organizer's own fields [{label, value}]
  photos jsonb not null default '[]',
  listed boolean not null default true,
  past boolean not null default false,
  demo boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
-- the event's own sponsor packages, and "deleted" events that sponsors still keep in their history
alter table events add column if not exists tiers jsonb not null default '[]';
  -- [{id, name, price, currency, kind: cash|in_kind, places, addon, note, benefits: [{label, detail, group}], source: {page}}]
alter table events add column if not exists package_note text;   -- applies to every package, e.g. "Prices exclude 10% VAT"
alter table events add column if not exists deleted_at timestamptz;
create index if not exists events_org on events (org_id);
create index if not exists events_open on events (listed, past, start_date);

-- ---------- listings (one per sponsor) ----------
create table if not exists listings (
  id uuid primary key default gen_random_uuid(),
  org_id uuid not null unique references orgs (id) on delete cascade,
  title text not null default '',
  about text, objective text,
  closes_days int not null default 30,
  published boolean not null default false,
  published_at timestamptz,
  gives jsonb not null default '[]',
  wants jsonb not null default '[]',
  requirements jsonb not null default '[]',
  criteria jsonb not null default '[]',
  tiers jsonb not null default '[]',
  past jsonb not null default '[]',
  demo boolean not null default false,
  updated_at timestamptz not null default now()
);
create or replace function criteria_total(c jsonb) returns int language sql immutable as
$$ select coalesce(sum((x->>'weight')::int), 0)::int from jsonb_array_elements(coalesce(c, '[]')) x $$;
do $$ begin
  alter table listings add constraint criteria_total check (jsonb_array_length(criteria) = 0 or criteria_total(criteria) = 100);
exception when duplicate_object then null; end $$;

-- the sponsor's budget is private, so it lives apart from the public listing
create table if not exists listing_budgets (
  org_id uuid primary key references orgs (id) on delete cascade,
  period text not null default 'This quarter',
  cash numeric(12,2) not null default 0,
  inkind numeric(12,2) not null default 0,
  since timestamptz not null default now()
);

-- ---------- requests ----------
create table if not exists requests (
  id uuid primary key default gen_random_uuid(),
  event_id uuid not null references events (id) on delete cascade,
  listing_id uuid not null references listings (id) on delete cascade,
  org_id uuid not null references orgs (id),          -- organizer
  sponsor_org_id uuid not null references orgs (id),  -- sponsor
  status request_status not null default 'sent',
  tiers jsonb not null default '[]',
  items jsonb not null default '[]',      -- the main tier, copied for rule checks
  returns jsonb not null default '[]',
  answers jsonb not null default '{}',
  currency text not null default 'USD' check (currency in ('USD', 'KHR')),
  note text,
  files jsonb not null default '[]',
  paid_fc int not null default 0,
  refunded boolean not null default false,
  talk_mode text check (talk_mode in ('link', 'desk')),
  talk_thread_id bigint,
  first_message text,
  agreed jsonb, report jsonb, decline jsonb,
  rules_snapshot jsonb,
  demo boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists requests_org on requests (org_id, updated_at desc);
-- the profile and company pages: a website or Facebook page, and a logo (storage path or URL)
alter table orgs add column if not exists web text;
alter table orgs add column if not exists logo text;
-- offers going back and forth (services/offers.py), the one reminder and the return after 14 days
alter table requests add column if not exists offer jsonb;
alter table requests add column if not exists reminded_at timestamptz;
alter table requests add column if not exists returned_at timestamptz;
create index if not exists requests_sponsor on requests (sponsor_org_id, status, updated_at desc);
create unique index if not exists requests_one_open on requests (event_id, listing_id) where status <> 'withdrawn';

-- the organizer's Telegram and phone for this request: the sponsor sees them only once they're talking
create table if not exists request_contacts (
  request_id uuid primary key references requests (id) on delete cascade,
  telegram text, phone text
);

create table if not exists request_status_history (
  id bigint generated always as identity primary key,
  request_id uuid not null references requests (id) on delete cascade,
  from_status request_status,
  to_status request_status not null,
  by_side text not null default 'system' check (by_side in ('organizer', 'sponsor', 'system')),
  by_user uuid,
  source status_source not null default 'web',
  note text,
  at timestamptz not null default now()
);
create index if not exists rsh_request on request_status_history (request_id, at);

create table if not exists request_drafts (
  org_id uuid not null references orgs (id) on delete cascade,
  event_id uuid not null references events (id) on delete cascade,
  listing_id uuid not null references listings (id) on delete cascade,
  draft jsonb not null,
  updated_at timestamptz not null default now(),
  primary key (org_id, event_id, listing_id)
);

create table if not exists invites (
  id uuid primary key default gen_random_uuid(),
  event_id uuid not null references events (id) on delete cascade,
  sponsor_org_id uuid not null references orgs (id) on delete cascade,
  at timestamptz not null default now(),
  unique (event_id, sponsor_org_id)
);
alter table invites add column if not exists declined_at timestamptz;
alter table requests add column if not exists change jsonb;   -- the event moved or was cancelled: {kind: moved|off, was, now, words, at, answer}

create table if not exists notifications (
  id bigint generated always as identity primary key,
  org_id uuid not null references orgs (id) on delete cascade,
  text text not null,
  href text,
  read boolean not null default false,
  telegram_sent boolean not null default false,  -- unused since the Telegram bot was removed
  email jsonb,                                     -- {subject, html, text}: sent by the worker to the whole org
  emailed_at timestamptz,
  at timestamptz not null default now()
);
alter table notifications add column if not exists email jsonb;
alter table notifications add column if not exists emailed_at timestamptz;
create index if not exists notifications_org on notifications (org_id, at desc);
create index if not exists notifications_outbox on notifications (id) where email is not null and emailed_at is null;

-- ---------- credits (organizers) and plans (sponsors) ----------
-- Keep in step with public/js/config.js PRICING.
create table if not exists settings (key text primary key, value jsonb not null);
insert into settings (key, value) values
  ('per_request_fc', '10'), ('welcome_fc', '30'), ('refund_days', '14'),
  ('packs', '[{"id":"p50","fc":50,"bonus":0,"price":5},{"id":"p120","fc":120,"bonus":20,"price":10},{"id":"p260","fc":260,"bonus":60,"price":20},{"id":"p500","fc":500,"bonus":150,"price":35}]'),
  ('simulated_payments', 'true'),
  ('demo_accounts', 'true')            -- set to false to hide the demo sign-in buttons on a real launch
on conflict (key) do nothing;
create or replace function setting(k text) returns jsonb language sql stable as $$ select value from settings where key = k $$;

create table if not exists wallets (
  org_id uuid primary key references orgs (id) on delete cascade,
  fc int not null default 0 check (fc >= 0)
);
create table if not exists credit_ledger (
  id bigint generated always as identity primary key,
  org_id uuid not null references orgs (id) on delete cascade,
  n int not null,
  balance int not null,
  text text not null,
  request_id uuid references requests (id) on delete set null,
  payment_ref text,
  at timestamptz not null default now()
);
create index if not exists ledger_org on credit_ledger (org_id, at desc);
create table if not exists billing (
  org_id uuid primary key references orgs (id) on delete cascade,
  plan text not null default 'explorer' check (plan in ('explorer', 'starter', 'professional', 'enterprise')),
  next_plan text check (next_plan in ('explorer', 'starter', 'professional', 'enterprise')),
  renews_on date not null default (current_date + 30)
);
-- payments (services/payments.py): KHQR or card; TEST MODE until a provider is connected
create sequence if not exists receipt_no start 131;
create table if not exists payments (
  id uuid primary key default gen_random_uuid(),
  org_id uuid not null references orgs (id) on delete cascade,
  user_id uuid,
  what text not null check (what in ('credits', 'plan')),
  n int,
  plan text,
  amount numeric(10,2) not null check (amount > 0),
  way text not null check (way in ('khqr', 'card')),
  status text not null default 'pending' check (status in ('pending', 'paid', 'failed', 'expired')),
  test boolean not null default true,
  provider_ref text,
  receipt text,
  expires_at timestamptz,
  paid_at timestamptz,
  created_at timestamptz not null default now()
);
create index if not exists payments_org on payments (org_id, created_at desc);
alter table payments enable row level security;

create table if not exists invoices (
  id bigint generated always as identity primary key,
  org_id uuid not null references orgs (id) on delete cascade,
  plan text not null,
  amount numeric(10,2) not null,
  status text not null default 'paid',
  payment_ref text,
  at timestamptz not null default now()
);

-- ---------- helpers ----------
create or replace function my_org() returns uuid language sql stable security definer set search_path = public as
$$ select org_id from profiles where id = auth.uid() $$;
create or replace function my_role() returns user_role language sql stable security definer set search_path = public as
$$ select role from profiles where id = auth.uid() $$;

-- Anyone signed in may see an org's Telegram username and email (they're on its listing or event). The phone stays
-- private until the two orgs are talking on a request.
create or replace function can_see_contact(p_org uuid) returns boolean language sql stable security definer set search_path = public as $$
  select auth.uid() is not null
$$;

create or replace function touch_updated_at() returns trigger language plpgsql as $$ begin new.updated_at := now(); return new; end $$;
drop trigger if exists events_touch on events;
create trigger events_touch before update on events for each row execute function touch_updated_at();
drop trigger if exists listings_touch on listings;
create trigger listings_touch before update on listings for each row execute function touch_updated_at();

-- a new auth user gets an org, a profile, and credits (organizers) or a free plan (sponsors).
-- The app passes {role, org_name, name} as user metadata in auth.signUp.
create or replace function handle_new_user() returns trigger language plpgsql security definer set search_path = public as $$
declare
  meta jsonb := coalesce(new.raw_user_meta_data, '{}');
  r user_role;
  o uuid;
  oname text := nullif(trim(meta->>'org_name'), '');
  pname text := coalesce(nullif(trim(meta->>'name'), ''), split_part(new.email, '@', 1));
  words text[];
  welcome int := (setting('welcome_fc'))::int;
begin
  if meta->>'role' not in ('organizer', 'sponsor') or oname is null then return new; end if; -- created some other way (e.g. the seed script)
  r := (meta->>'role')::user_role;
  words := regexp_split_to_array(oname, '\s+');
  insert into orgs (kind, name, short, mark, color, city, contact_public, team, reply_days)
  values (r, oname, oname,
          upper(case when array_length(words, 1) > 1 then left(words[1], 1) || left(words[2], 1) else left(words[1], 2) end),
          case when r = 'sponsor' then '#0E8F5A' else '#0F1A16' end, 'Phnom Penh',
          jsonb_build_object('name', pname, 'role', ''),
          case when r = 'sponsor' then jsonb_build_array(jsonb_build_object('name', pname, 'role', 'Owner', 'mark', upper(left(pname, 2)))) else '[]'::jsonb end,
          case when r = 'sponsor' then 3 else null end)
  returning id into o;
  insert into org_contacts (org_id, email) values (o, new.email);
  insert into profiles (id, org_id, role, name, email) values (new.id, o, r, pname, new.email);
  if r = 'organizer' then
    insert into wallets (org_id, fc) values (o, welcome);
    insert into credit_ledger (org_id, n, balance, text) values (o, welcome, welcome, 'Welcome credits');
  else
    insert into billing (org_id) values (o);
  end if;
  return new;
end $$;
drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users for each row execute function handle_new_user();

-- ---------- v4: AI, jobs and learning ----------
-- pgvector for similarity search (Supabase: Database → Extensions → vector). Without it, embeddings are kept as
-- real[] and compared in Python, which is fine for a few thousand events.
do $$ begin create extension if not exists vector; exception when others then null; end $$;

-- what the AI concluded about a request when it arrived (the sponsor sees it in their inbox)
alter table requests add column if not exists screening jsonb;
alter table requests add column if not exists screened_at timestamptz;
alter table requests add column if not exists last_nudge_at timestamptz;
alter table requests add column if not exists nudges int not null default 0;

-- the job queue: workers take jobs with FOR UPDATE SKIP LOCKED, so several workers can run safely
create table if not exists jobs (
  id bigint generated always as identity primary key,
  kind text not null,
  payload jsonb not null default '{}',
  status text not null default 'queued' check (status in ('queued', 'running', 'done', 'failed')),
  dedupe_key text,
  run_at timestamptz not null default now(),
  attempts int not null default 0,
  max_attempts int not null default 3,
  last_error text,
  locked_at timestamptz,
  created_at timestamptz not null default now(),
  done_at timestamptz
);
create index if not exists jobs_ready on jobs (status, run_at) where status = 'queued';
create unique index if not exists jobs_dedupe on jobs (dedupe_key) where dedupe_key is not null and status in ('queued', 'running');

-- every AI call: which task, which model, prompt version, time, size and result (the model gateway writes these)
create table if not exists ai_calls (
  id bigint generated always as identity primary key,
  at timestamptz not null default now(),
  task text not null,
  provider text, model text, prompt_version text,
  org_id uuid, user_id uuid, job_id bigint,
  ms int, ok boolean not null, error text,
  input_chars int, output_chars int, tokens_in int, tokens_out int
);
create index if not exists ai_calls_at on ai_calls (at desc);
create index if not exists ai_calls_task on ai_calls (task, at desc);

-- matches the system found on its own (a new listing fits your event; a new event fits your listing)
create table if not exists suggestions (
  id uuid primary key default gen_random_uuid(),
  org_id uuid not null references orgs (id) on delete cascade,      -- who sees it
  kind text not null check (kind in ('listing_for_event', 'event_for_listing')),
  event_id uuid not null references events (id) on delete cascade,
  listing_id uuid not null references listings (id) on delete cascade,
  score int not null, band text not null, similarity real,
  reasons jsonb not null default '[]',
  status text not null default 'new' check (status in ('new', 'seen', 'dismissed', 'acted')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (org_id, event_id, listing_id)
);
create index if not exists suggestions_org on suggestions (org_id, status, score desc);

-- work an AI agent prepared that a person must approve (e.g. a follow-up message). This row is the agent's saved
-- state: it pauses here and resumes when someone approves or dismisses it.
create table if not exists approvals (
  id uuid primary key default gen_random_uuid(),
  org_id uuid not null references orgs (id) on delete cascade,      -- who approves
  kind text not null check (kind in ('follow_up')),
  request_id uuid references requests (id) on delete cascade,
  status text not null default 'pending' check (status in ('pending', 'sent', 'dismissed', 'expired')),
  draft jsonb not null,                                            -- {text, reason}
  final_text text,
  created_at timestamptz not null default now(),
  decided_at timestamptz,
  decided_by uuid
);
create index if not exists approvals_org on approvals (org_id, status, created_at desc);
create unique index if not exists approvals_one_pending on approvals (request_id, kind) where status = 'pending';

-- embeddings for "events like this one" (vec as real[] works everywhere; see the vector column below)
create table if not exists embeddings (
  owner_kind text not null check (owner_kind in ('event', 'listing')),
  owner_id uuid not null,
  model text not null,
  content_hash text not null,
  vec real[] not null,
  updated_at timestamptz not null default now(),
  primary key (owner_kind, owner_id)
);

-- everything that happened, for learning which pitches, tiers and prices get agreed
create table if not exists activity (
  id bigint generated always as identity primary key,
  at timestamptz not null default now(),
  org_id uuid, user_id uuid,
  kind text not null,              -- request_sent, status_changed, suggestion_shown, suggestion_acted, follow_up_sent, ...
  ref_id uuid,
  data jsonb not null default '{}'
);
create index if not exists activity_kind on activity (kind, at desc);
create index if not exists activity_org on activity (org_id, at desc);

-- ---------- read helper: an org as another org may see it ----------
-- Contacts: the org itself sees all of them. Anyone signed in (p_viewer set) sees the Telegram username and email,
-- so they can reach out from a listing or an event. The phone shows once the two orgs are talking on a request.
-- Visitors who aren't signed in (p_viewer null) see none.
create or replace function org_view(p_org uuid, p_viewer uuid) returns jsonb language sql stable as $$
  select to_jsonb(o) || jsonb_build_object('org_contacts',
    case
      when p_org = p_viewer then (select to_jsonb(c) - 'org_id' from org_contacts c where c.org_id = p_org)
      when p_viewer is not null then (select jsonb_build_object('telegram', c.telegram, 'email', c.email,
          'phone', case when exists (select 1 from requests r where r.status in ('talking', 'agreed', 'done')
                      and ((r.org_id = p_viewer and r.sponsor_org_id = p_org) or (r.sponsor_org_id = p_viewer and r.org_id = p_org)))
                    then c.phone end) from org_contacts c where c.org_id = p_org)
      else null end)
  from orgs o where o.id = p_org
$$;

-- ---------- the browser gets no table access: everything goes through the backend ----------
do $$ declare t text; begin
  for t in select tablename from pg_tables where schemaname = 'public' loop
    execute format('alter table public.%I enable row level security', t);
    begin execute format('revoke all on public.%I from anon, authenticated', t); exception when undefined_object then null; end;
  end loop;
end $$;
do $$ begin
  revoke execute on all functions in schema public from anon, authenticated;
  grant execute on function my_org() to authenticated;   -- used by the storage rules below
exception when undefined_object then null; end $$;

-- ---------- storage: private `files` bucket, one folder per org: files/<org id>/... ----------
do $$ begin
  insert into storage.buckets (id, name, public) values ('files', 'files', false) on conflict (id) do nothing;
exception when undefined_table or invalid_schema_name then null; end $$;
do $$ begin
  drop policy if exists files_own_read on storage.objects;
  create policy files_own_read on storage.objects for select to authenticated using (bucket_id = 'files' and (storage.foldername(name))[1] = my_org()::text);
  drop policy if exists files_own_write on storage.objects;
  create policy files_own_write on storage.objects for insert to authenticated with check (bucket_id = 'files' and (storage.foldername(name))[1] = my_org()::text);
exception when undefined_table or invalid_schema_name or undefined_function then null; end $$;
