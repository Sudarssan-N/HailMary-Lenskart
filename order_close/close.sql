-- Missing evidence never outranks a confirmed error. A short shared batch
-- blocks allocation but is not charged to each customer order.
create or replace table orders as
with leg_status as (
 select l.oid,
 string_agg(distinct l.batch,';' order by l.batch) batches,
 string_agg(distinct l.provider,';' order by l.provider) counterparties,
 sum(l.net) reported_net, count(*) filter(s.result='NET_ZERO') netted_legs, sum(l.fee) fees,sum(l.tax) fee_tax,
 sum(l.net) filter(s.result='MATCHED') matched_batch_net,
 max(s.bank_date) last_bank_date,
 min(l.due_date) filter(l.evidence is null) pending_due_date,
 count(*) filter(l.settled>l.due_date) late_legs,
 count(*) filter(leg='CAPTURE') captures,count(*) filter(leg='CASH') cash_legs,
 count(*) filter(leg in ('RTO','COD','INSURANCE')) other_legs,
 string_agg(distinct nullif(l.errors,''),'|' order by nullif(l.errors,'')) errors,
 string_agg(distinct nullif(l.gaps,''),'|' order by nullif(l.gaps,'')) gaps,
 string_agg(distinct s.result,'|' order by s.result)
   filter(s.result not in ('MATCHED','NET_ZERO')) bank_gaps
 from legs l left join settlements s using(batch) group by l.oid
), refund_status as (
 select oid,sum(refunded) filter(refund_event_type like '%COMPLETED') refunded,
 string_agg(distinct nullif(errors,''),'|' order by nullif(errors,'')) errors,
 string_agg(distinct gaps,'|' order by gaps) gaps from refunds group by oid
), verdict as (
 select b.oid order_id,b.business_date,b.channel,b.store,b.rail,b.route,b.invoices,
 b.gross,b.shipping,b.sc store_credit,b.due,b.reversed,b.revenue,
 if(b.missing_cost+b.bad_cost=0,b.cost,null) verified_cost,b.oms_total,b.paid,b.paid_on,
 b.duplicates,b.oms_source,b.payment_sources,l.* exclude(oid,errors,gaps,bank_gaps),
 w.wallet_sources,r.refunded,
 case when b.rail='INTERNAL' then 'INTERNAL_BULK'
 when b.rail='WALLET' then 'FRANCHISE_WALLET'
 when b.rail='ZERO' then 'ZERO_VALUE'
 when b.rail='COD' and b.rto>0 then 'RTO'
 when l.netted_legs>0 and l.matched_batch_net is null then 'NETTED'
 else 'BANK' end evidence_type,
 concat_ws('|',issue(b.due<>b.oms_total,'OMS_TOTAL'),issue(b.paid<>b.due,'PAYMENT_TOTAL'),
 issue(b.sc<>coalesce(b.credits,0),'STORE_CREDIT'),issue(b.bad_cost>0,'COST_DIFFERENCE'),
 issue(b.bad_tax>0,'TAX_AMOUNT'),issue(b.rail='ZERO' and b.due<>0,'NONZERO_DUE'),
 l.errors,r.errors,nullif(w.errors,'')) errors,
 concat_ws('|',issue(b.rail='UNKNOWN','UNKNOWN_ROUTE'),issue(b.oms_total is null,'OMS_MISSING'),
 issue(b.due is null,'ERP_INCOMPLETE'),issue(b.paid is null and b.channel not like '%Bulk','PAYMENT_MISSING'),
 issue(b.missing_cost>0,'COST_MISSING'),
 issue(b.rail='GATEWAY' and coalesce(l.captures,0)<>if(b.split2 is not null and b.channel='WebDTC',2,1),'CAPTURE_COUNT'),
 issue((b.rail='CASH' or (b.split2 is not null and b.channel='COCODTC')) and coalesce(l.cash_legs,0)=0,'CASH_LINE_MISSING'),
 issue(b.rail in ('COD','INSURANCE') and coalesce(l.other_legs,0)=0,'PARTNER_MISSING'),
 l.gaps,l.bank_gaps,r.gaps,nullif(w.gaps,'')) gaps
 from base b left join leg_status l using(oid) left join wallet_checks w using(oid)
 left join refund_status r using(oid)
)
select *,case when errors<>'' then 'EXCEPTION' when gaps<>'' then 'PENDING' else 'CLOSED' end status
from verdict;

create or replace table daily as
select business_date,count(*) orders,count(*) filter(status='CLOSED') closed,
 count(*) filter(status='PENDING') pending,count(*) filter(status='EXCEPTION') exceptions,
 count(*) filter(status='CLOSED' and evidence_type='BANK') closed_bank,
 sum(gross) gross,sum(shipping) shipping,sum(store_credit) store_credit,
 sum(due) due,sum(reversed) reversed,sum(revenue) revenue,sum(matched_batch_net) matched_batch_net,
 sum(due) filter(status='PENDING') pending_order_value,
 sum(due) filter(status='EXCEPTION') exception_order_value
from orders group by business_date;
