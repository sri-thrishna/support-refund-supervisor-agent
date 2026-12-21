-- Supabase (free tier) orders table for ORDERS_BACKEND=supabase.
-- Run in the Supabase dashboard: SQL Editor -> New query -> paste -> Run.

create table if not exists public.orders (
  id           text primary key,
  customer_id  text not null,
  item         text not null,
  amount       numeric(10,2) not null check (amount >= 0),
  status       text not null check (status in ('processing','shipped','delivered','cancelled')),
  ordered_at   timestamptz not null,
  delivered_at timestamptz,
  tracking     text
);
create index if not exists orders_customer_idx on public.orders (customer_id, ordered_at desc);

-- Least privilege: the API key the app uses (anon) may only SELECT. No insert/update/delete policy exists,
-- so with RLS on, every write through that key is refused.
alter table public.orders enable row level security;
drop policy if exists "orders read-only" on public.orders;
create policy "orders read-only" on public.orders for select to anon using (true);

-- Same demo data as the SQLite seed (dates relative to now, so refund windows behave the same).
insert into public.orders values
  ('ORD-1001','C-001','Wireless Headphones',129.99,'delivered', now()-interval '8 days',  now()-interval '5 days', 'TRK1001'),
  ('ORD-1002','C-001','Phone Case',          35.00,'delivered', now()-interval '50 days', now()-interval '45 days','TRK1002'),
  ('ORD-1003','C-002','Standing Desk',      399.00,'shipped',   now()-interval '3 days',  null,                    'TRK1003'),
  ('ORD-1004','C-002','USB-C Cable',         19.99,'delivered', now()-interval '6 days',  now()-interval '3 days', 'TRK1004'),
  ('ORD-1005','C-003','Mechanical Keyboard', 89.00,'delivered', now()-interval '12 days', now()-interval '9 days', 'TRK1005'),
  ('ORD-1006','C-003','Mouse Pad',           15.00,'delivered', now()-interval '40 days', now()-interval '35 days','TRK1006'),
  ('ORD-1007','C-003','Webcam',              60.00,'delivered', now()-interval '30 days', now()-interval '25 days','TRK1007'),
  ('ORD-1008','C-003','Monitor Arm',         75.00,'delivered', now()-interval '60 days', now()-interval '55 days','TRK1008'),
  ('ORD-1009','C-003','Laptop Stand',        45.00,'delivered', now()-interval '22 days', now()-interval '20 days','TRK1009')
on conflict (id) do nothing;
