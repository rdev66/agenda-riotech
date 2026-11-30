-- Suporte multi-cidade no feedback anônimo.
alter table public.feedback
  add column if not exists cidade text default 'rio';
grant insert (cidade) on public.feedback to anon, authenticated;
