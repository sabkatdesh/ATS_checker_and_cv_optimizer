-- Fails the restore if the money does not add up or a person cannot sign in.
\set ON_ERROR_STOP on
do $$
declare bad int;
begin
  select count(*) into bad
  from public.credit_balances b
  full join (select user_id, sum(delta_balance) as balance, sum(delta_held) as held
               from public.credit_ledger where user_id is not null group by user_id) l
    using (user_id)
  where coalesce(b.balance, 0) <> coalesce(l.balance, 0)
     or coalesce(b.held, 0) <> coalesce(l.held, 0);
  if bad > 0 then
    raise exception 'ledger does not match the balance for % users', bad;
  end if;

  select count(*) into bad from public.profiles p
   where not exists (select 1 from auth.users u where u.id = p.user_id);
  if bad > 0 then
    raise exception '% profiles have no sign-in account', bad;
  end if;
end $$;

select 'auth.users' as name, count(*) from auth.users
union all select 'public.profiles', count(*) from public.profiles
union all select 'public.credit_ledger', count(*) from public.credit_ledger
order by 1;
