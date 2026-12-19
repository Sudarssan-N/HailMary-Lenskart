set timezone='Asia/Kolkata';
create or replace macro p(x) as (round(x::decimal(24,6)*100)::bigint);
create or replace macro loc(f,n) as (f||'#'||n);
create or replace macro issue(b,code) as (case when b then code end);
create or replace table days as
select d::date as dt, h.date is null as working,
    sum((h.date is null)::integer) over(order by d) as seq
from generate_series(date '2026-06-26', date '2027-01-31', interval 1 day) t(d)
left join mdr_bank_holidays h on d=h.date::date;

-- Preserve the exact source names and the order facility (distinct from fulfillment).
create or replace table stores as
select facility_code store, franchise_id, franchise_name store_name, city, region, _zone as sales_zone,
       franchise_channel, loc(src,rn) evidence
from franchise_franchise_master;

create or replace table lines as
with ranked as (
 select display_order_code oid, sale_order_item_code line_id, magento_item_id item,
   barcode,remark,date::date dt,nav_channel channel,order_facility_code store,
   facility_code facility,sku_code pid,brand,product_name,company,legal_owner,invoice_no,invoice_date,tracking_number awb,payment_gateway route,
   p(grand_total) gross,p(store_credit) sc,p(net_sales) revenue,p(tax_collected) tax,
   p(net_cogs) cost,loc(src,rn) evidence,
   count(*) over w copies, row_number() over w as idx
 from sales window w as (partition by sale_order_item_code,remark order by src,rn::int
 rows between unbounded preceding and unbounded following)
)
select r.* exclude(idx),p(c.net_cogs) ledger_cost,loc(c.src,c.rn) cost_source,
  c.pid<>r.pid or c.facility<>r.facility or p(c.net_cogs)<>cost as cost_diff
from ranked r left join costs c on r.barcode=c.barcode
 and c._type=if(remark='Sale','Sale','Return') where idx=1;

create or replace table payments as
with attempts as (
 select orderid oid, paymentgatewayinfo::json->>'gatewayId' provider,
  p(amount::json->>'total') paid,paymentstatus::json->>'status' payment_status,
  loc(src,rn) evidence
 from oms_payment
)
select oid, sum(paid) filter(provider='sc') credits,
 min(provider) filter(provider not in ('sc','offlinecash')) provider,
 sum(paid) filter(provider!='sc') paid,
 count(*) filter(payment_status='SUCCESS') successes,
 string_agg(evidence,';' order by evidence) payment_sources
from attempts group by oid;

create or replace table base as
with erp as (
 select oid,min(dt) filter(remark='Sale') business_date, min(channel) channel,
 min(store) store,min(route) route,min(awb) awb,
 sum(gross) filter(remark='Sale') gross,sum(sc) filter(remark='Sale') sc,
 sum(if(remark='Sale',0,gross)) reversed,sum(if(remark='RTO',gross,0)) rto,
 sum(revenue) revenue,sum(cost) cost,sum(if(remark='Sale',cost,0)) sale_cost,
 count(*) filter(ledger_cost is null) missing_cost, count(*) filter(cost_diff) bad_cost,
 sum(copies-1) duplicates, count(*) filter(abs(revenue)+tax<>gross) bad_tax,
 string_agg(distinct invoice_no, ';' order by invoice_no) invoices
 from lines group by oid
), oms as (
 select order_id oid, p(amount::json->>'total') oms_total,p(amount::json->>'shipping') shipping,
  p(payments::json->>'$.splitPaymentInfo[1].amount') split2,
  payments::json->>'$.paymentList[-1].transactionId' txn,
  upper(payments::json->>'$.paymentList[-1].mode') method,
  paymenttransactiondate::timestamptz::date paid_on, loc(src,rn) oms_source
 from oms_order
)
select *,gross-sc+shipping due,
 case when route in ('juspay','storephonepe','offlinecard','ezetapcard') then 'GATEWAY'
 when route='cashondelivery' then 'COD' when route='offlinecash' then 'CASH'
 when route in ('medibuddy','visionsure','visithealth') then 'INSURANCE'
 when route='payzero' then 'ZERO' when route='storecash' or channel='FOFOBulk' then 'WALLET'
 when channel in ('COCOBulk','HECBulk') then 'INTERNAL' else 'UNKNOWN' end rail
from erp full join oms using(oid) left join payments using(oid);
