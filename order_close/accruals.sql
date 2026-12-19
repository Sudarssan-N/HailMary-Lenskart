-- A supported, unposted clearing reclassification. Count a shared batch
-- once, and require complete source evidence on every underlying order.
create or replace table accruals as
select s.batch, s.provider, s.orders, s.expected_net,
       if(s.expected_net>0,'SETTLEMENT_RECEIVABLE','SALES_CLEARING') debit_account,
       if(s.expected_net>0,'SALES_CLEARING','SETTLEMENT_PAYABLE') credit_account,
       abs(s.expected_net) amount_paise,
       string_agg(distinct l.evidence,';' order by l.evidence) evidence
from settlements s join legs l using(batch) left join orders o on o.order_id=l.oid
where s.result='BANK_MISSING' and s.incomplete=0 and s.expected_net<>0
group by s.batch,s.provider,s.orders,s.expected_net
having bool_and(coalesce(o.status='PENDING' and o.gaps='BANK_MISSING'
    and l.evidence is not null and l.net is not null and l.errors='' and l.gaps='',false))
    and sum(l.net)=s.expected_net;
