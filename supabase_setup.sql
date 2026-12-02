create table if not exists public.results (
  roll_no text primary key,
  name text not null,
  enrolment_no text,
  pdf_path text,
  fetched_at timestamptz default now()
);
alter table public.results enable row level security;
insert into storage.buckets (id, name, public) values ('results','results', false) on conflict do nothing;
