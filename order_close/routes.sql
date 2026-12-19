-- Match by airway bill first. A second payment for the same AWB is evidence, not a replay.
create or replace table remit as
with reports as (
 select 'VELOCITY' partner,awbno awb,null reported_order,p(amount) net,utr_no utr,
 strptime(utr_date,'%d/%m/%Y')::date settled,loc(src,rn) evidence from cod_velocity
 union all
 select 'SHADOWFAX',awb,client_order_id,p(cod_amount),utr,date_of_payment::date,
 loc(src,rn) from cod_shadowfax
 union all
 select 'BLUEDART',awbno,custorderrefno,p(custpayamt),null,
 regexp_extract(src,'[0-9]{4}-[0-9]{2}-[0-9]{2}')::date,loc(src,rn) from cod_bluedart
 union all
 select 'DELHIVERY',waybill_number,order_number,p(amount_payable),null,
 regexp_extract(src,'[0-9]{4}-[0-9]{2}-[0-9]{2}')::date,loc(src,rn) from cod_delhivery
)
select *,coalesce(utr,partner||'|'||settled) batch,
 count(*) over(partition by partner,awb) payments,
 sum(net) over(partition by partner,settled) total,
 count(*) over(partition by partner,settled) items
from reports;

create or replace table cod as
with schedules as (
 select partner,dt from cod_partner_rules cross join days
 where remit_days='DAILY' or contains(string_split(remit_days,','),(isodow(dt)-1)::varchar)
), scheduled as (
 select f.*,p(tolerance) tol,s.dt scheduled
 from cod_fsr f join cod_partner_rules r using(partner)
 asof left join schedules s on f.partner=s.partner
 and f.delivered_at::date+r.lag_days::int<=s.dt
), delivery as (
 select f.order_id oid,f.partner,f.awb,f.order_status,p(f.order_value) expected,
 f.tol,d.dt due_date,loc(f.src,f.rn) delivery_source
 from scheduled f asof left join (select * from days where working) d on f.scheduled<=d.dt
)
select f.*,m.net,m.settled,m.batch,m.evidence,loc(s.src,s.rn) summary_source,
 concat_ws('|',issue(m.payments>1,'DUPLICATE_REMIT'),
 issue(m.reported_order<>f.oid or f.awb<>b.awb,'AWB_ORDER'),
 issue(f.expected<>b.due or abs(m.net-f.expected)>f.tol,'COD_AMOUNT'),
 issue((f.order_status='RTO')<>(b.rto>0) or (f.order_status='RTO' and m.net is not null),'RTO_CONFLICT'),
 issue(p(s.neft_amt)<>m.total or s.awb_count::int<>m.items,'COD_SUMMARY')) errors,
 concat_ws('|',issue(m.net is null and f.order_status='Delivered','COD_REMIT_MISSING'),
 issue(m.partner='BLUEDART' and s.src is null,'COD_SUMMARY_MISSING')) gaps
from delivery f left join remit m using(partner,awb)
left join cod_summary s on m.partner='BLUEDART' and m.settled=strptime(s.payment_date,'%d/%m/%Y')::date
join base b using(oid);

create or replace table cash as
with details as (
 select dealskart_order_id oid,facility_code,business_date,p(net_cash_amount) net,
 sum(p(net_cash_amount)) over(partition by facility_code,business_date) total,
 loc(src,rn) evidence from cash_lines where is_deleted='0'
)
select l.*,d.cms_collected_1_collection_date::date settled,
 l.facility_code||'|'||settled batch,loc(d.src,d.rn) day_source,loc(c.src,c.rn) pickup_source,
 loc(m.src,m.rn) manual_source,
 concat_ws('|',issue(l.net<>if(b.rail='CASH',b.due,b.split2),'CASH_AMOUNT'),
 issue(l.facility_code<>b.store,'CASH_STORE'),
 issue(l.total<>p(d.order_values_amount),'CASH_DAY'),
 issue(l.total<>p(d.cms_collected_1_amount) or l.total<>p(c.amount),'PICKUP_AMOUNT')) errors,
 concat_ws('|',issue(p(d.pending_amount)>0 or c.status is distinct from 'Success'
 or settled is null,'PICKUP_PENDING'),issue(m.orderid is not null,'MANUAL_REVIEW')) gaps
from details l left join cash_day d using(facility_code,business_date)
left join pickup c on d.cms_collected_1_order_id=c.cms_order_id and l.facility_code=c.facility_code
left join manual m on l.oid=m.orderid join base b on l.oid=b.oid;

-- The bank pays the gross package. Estimate contracted commercial charges separately.
create or replace table insurance as
with package as (
 select *,upper(insurance_vendor)||'|'||left(order_date,7) batch,
 sum(p(taxable_value)) over(partition by insurance_vendor,left(order_date,7)) period_base
 from ins_orders
)
select oid,insurance_vendor vendor,batch,p(total_package_value) net,
 loc(i.src,i.rn) evidence,loc(c.src,c.rn) policy_source,loc(r.src,r.rn) terms_source,
 if(rule_type='SERVICE_FEE',p(rate_or_service_fee),
 round(p(taxable_value)*rate_or_service_fee::decimal(8,4))::bigint) terms_estimate,
 concat_ws('|',issue(abs(net-b.due)>2 or p(taxable_value)+p(gst_value)<>net,'INSURANCE_AMOUNT'),
 issue(replace(lower(insurance_vendor),' ','')<>b.route,'INSURANCE_VENDOR')) errors,
 concat_ws('|',issue(c.src is null,'POLICY_MISSING'),issue(r.src is null,'TERMS_MISSING')) gaps
from package i join base b on b.oid=i.order_id
left join ins_cd c on c.proposal_no='PROP'||i.order_id
left join ins_rules r on i.insurance_vendor=r.vendor
 and i.order_date::date between r.effective_from::date and coalesce(r.effective_to::date,date '9999-12-31')
 and (rule_type='COMMISSION' or
 (rule_type='COMMISSION_SLAB' and period_base between p(min_period_value) and coalesce(p(max_period_value),999999999999))
 or (rule_type='SERVICE_FEE' and i.particular=r.particular
 and p(i.insurance_benefit_discount)=p(r.insurance_benefit_discount)));
