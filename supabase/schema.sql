-- ==============================================================================
-- Claim Arbiter · SaaS Database Schema
-- Run in Supabase SQL Editor: Dashboard -> SQL Editor -> New Query -> Paste & Run
-- ==============================================================================

-- 1. Profiles Table (User Tier & Credits)
create table if not exists public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  email text,
  full_name text,
  plan_tier text not null default 'free', -- 'free', 'pro', 'enterprise'
  credits int not null default 10,       -- 10 free fact-checking runs on signup
  stripe_customer_id text,
  stripe_subscription_id text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.profiles enable row level security;

drop policy if exists "Users can view own profile" on public.profiles;
create policy "Users can view own profile"
  on public.profiles for select
  using (auth.uid() = id);

drop policy if exists "Users can update own profile name" on public.profiles;
create policy "Users can update own profile name"
  on public.profiles for update
  using (auth.uid() = id)
  with check (auth.uid() = id);

-- Auto-provision profile on user sign up
create or replace function public.handle_new_user()
returns trigger as $$
begin
  insert into public.profiles (id, email, credits, plan_tier)
  values (new.id, new.email, 10, 'free')
  on conflict (id) do nothing;
  return new;
end;
$$ language plpgsql security definer;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute procedure public.handle_new_user();


-- 2. Projects Table (Workspaces / Folders)
create table if not exists public.projects (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  name text not null,
  description text default '',
  created_at timestamptz not null default now()
);

alter table public.projects enable row level security;

drop policy if exists "Users manage their own projects" on public.projects;
create policy "Users manage their own projects"
  on public.projects for all
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);


-- 3. Tasks Table (Adjudication Runs)
create table if not exists public.tasks (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  project_id uuid references public.projects (id) on delete set null,
  title text not null,
  claim text not null,                     -- Core claim or questions to verify
  corpus jsonb not null default '[]'::jsonb, -- Raw articles/passages: [{"id": "...", "text": "...", "source": "..."}]
  mode text not null default 'multi',     -- 'multi' (9-agent debate) or 'single' (fast direct check)
  status text not null default 'pending', -- 'pending', 'running', 'completed', 'failed'
  stage text not null default 'queued',   -- 'queued', 'screen', 'extract', 'advocate', 'checker', 'arbiter', 'selector', 'calibrator', 'done'
  progress int not null default 0,        -- 0 to 100
  conclusion jsonb default '{}'::jsonb,   -- Final adjudication results
  confidence numeric(4, 3),               -- e.g. 0.885
  confidence_grade text,                  -- 'HIGH', 'MEDIUM', 'LOW'
  audit_hash text,                        -- SHA-256 tamper-proof ledger head hash
  audit_count int default 0,              -- Number of cryptographic audit records
  evidence_count int default 0,           -- Number of verified quotes extracted
  error text,
  started_at timestamptz,
  completed_at timestamptz,
  created_at timestamptz not null default now()
);

alter table public.tasks enable row level security;

drop policy if exists "Users manage their own tasks" on public.tasks;
create policy "Users manage their own tasks"
  on public.tasks for all
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

create index if not exists idx_tasks_status on public.tasks(status);
create index if not exists idx_tasks_user_id on public.tasks(user_id);


-- 4. Evidence Items Table (Detailed Provenance Quotes)
create table if not exists public.evidence_items (
  id uuid primary key default gen_random_uuid(),
  task_id uuid not null references public.tasks (id) on delete cascade,
  user_id uuid not null references auth.users (id) on delete cascade,
  question_id text,
  stance text not null,                   -- 'support', 'conflict', 'both'
  quote text not null,                    -- Exact verbatim quote
  para_id text,
  source_title text,
  source_url text,
  source_credibility numeric(4, 2),
  reason text,
  created_at timestamptz not null default now()
);

alter table public.evidence_items enable row level security;

drop policy if exists "Users view their own evidence" on public.evidence_items;
create policy "Users view their own evidence"
  on public.evidence_items for all
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

create index if not exists idx_evidence_task_id on public.evidence_items(task_id);


-- 5. Realtime Subscriptions
-- Enables the frontend to receive live status & progress updates without polling
alter publication supabase_realtime add table public.tasks;
alter publication supabase_realtime add table public.profiles;
