-- 톡비서 휴대폰 동기화 준비 (Supabase SQL Editor에 통째로 붙여 넣고 Run)
-- 여러 번 실행해도 괜찮습니다. 표에는 암호문만 들어갑니다(대화 원본 없음).
create extension if not exists pgcrypto;

-- PC → 휴대폰: 요약·할 일·일정 후보·방 이름 목록(모두 암호문)
create table if not exists public.tb_items (
  id text primary key,
  kind text not null,
  cipher text not null,
  nonce text not null,
  updated_at timestamptz not null default now()
);

-- 휴대폰 → PC: 보내기 초안 대기열(암호문). 휴대폰은 넣기만, PC가 가져가서 처리
create table if not exists public.tb_queue (
  id uuid primary key default gen_random_uuid(),
  cipher text not null,
  nonce text not null,
  status text not null default 'pending',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.tb_items enable row level security;
alter table public.tb_queue enable row level security;

-- 권한: 공개 키(anon)는 tb_items 읽기, tb_queue 넣기만. 로그인 사용자(authenticated)는 아무것도 못 함.
revoke all on public.tb_items from anon, authenticated;
revoke all on public.tb_queue from anon, authenticated;
grant select on public.tb_items to anon;
grant insert (cipher, nonce, status) on public.tb_queue to anon;
-- PC(비밀 키 = service_role)는 모두 가능
grant all on public.tb_items to service_role;
grant all on public.tb_queue to service_role;

drop policy if exists tb_items_read on public.tb_items;
create policy tb_items_read on public.tb_items for select to anon using (true);

drop policy if exists tb_queue_insert on public.tb_queue;
create policy tb_queue_insert on public.tb_queue for insert to anon
  with check (status = 'pending' and length(cipher) < 20000 and length(nonce) < 64);
