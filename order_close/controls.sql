-- No cost imputation. Missing costs remain visible even if all cash was received.
create or replace table costs_monthly as
with detail as (
 select left(date,7) period,pid,facility,sum(p(net_cogs)) barcode_cost,
 sum(net_qty::decimal(18,3)) barcode_qty from costs group by all
), reported as (
 select regexp_extract(src,'[0-9]{4}-[0-9]{2}') period,pid,facility,
 sum(p(net_cogs)) reported_cost,sum(net_qty::decimal(18,3)) reported_qty,
 string_agg(loc(src,rn),';' order by rn) evidence from cost_rollup group by all
)
select *,barcode_cost-reported_cost difference from detail full join reported using(period,pid,facility);

create or replace table franchise as
select oid, min(facility_margin) plan_id,count(*) filter(fld_margin_percentage is null) missing_rates,
 sum(round(l.revenue*fld_margin_percentage::decimal(8,4)/100)) margin_estimate,
 sum(l.cost) filter(remark='Sale' and brand!='Free') billed_cost,
 count(*) filter(l.cost is null) unpriced,
 string_agg(distinct loc(m.src,m.rn),';' order by loc(m.src,m.rn)) rate_sources
from lines l left join franchise_franchise_master f on l.store=f.facility_code
left join franchise_franchise_brand_margin m on f.facility_margin=m.fld_margin_id
 and lower(l.brand)=m.fld_brand where l.channel like 'FOFO%' group by oid;

create or replace table wallet_checks as
with postings as (
 select w.dealskart_order_id oid,transaction_type_description reason,
 w.amount::decimal(20,3) amount,w.facility_code store,
 new_wallet_balance::decimal(20,3)-old_wallet_balance::decimal(20,3) movement,
 if(operation_type='CREDIT',1,-1) direction,loc(w.src,w.rn) evidence,
 case when reason='STORE_ORDER_REFUND' then abs(l.cost)*1.18
 when reason in ('BULK_ORDER_REFUND','CUSTOMER_ORDER_REFUND') then l.gross end item_expected
 from wallet w left join lines l on l.line_id=w.uw_item_id and l.oid=w.dealskart_order_id
 and l.remark!='Sale' and l.barcode=w.barcode
 where dealskart_order_id is not null and dealskart_order_id!='0'
), totals as (
 select oid,min(store) store,
 bool_or(movement<>direction*amount) balance_error,
 bool_or(reason like '%REFUND' and (item_expected is null or abs(item_expected-amount*100)>1)) item_error,
 p(sum(amount) filter(reason='JIT_ORDER_DEDUCTION')) jit,
 p(sum(amount) filter(reason='BULK_ORDER_DEDUCTION')) bulk_debit,
 p(sum(amount) filter(reason='COLLECTION_DEDUCTION')) collection,
 p(sum(amount) filter(reason='COLLECTION_REIMBURSEMENT')) reimbursement,
 p(sum(amount) filter(reason='BULK_ORDER_REFUND')) bulk_return,
 p(sum(amount) filter(reason='STORE_ORDER_REFUND')) store_return,
 p(sum(amount) filter(reason='CUSTOMER_ORDER_REFUND')) customer_return,
 string_agg(evidence,';' order by evidence) wallet_sources
 from postings group by oid
)
select oid,t.* exclude(oid,store),f.* exclude(oid),
 if(unpriced=0,round(billed_cost*1.18)::bigint,null) expected_jit,
 concat_ws('|',issue(t.store<>b.store,'WALLET_STORE'),issue(balance_error,'WALLET_BALANCE'),
 issue(item_error,'WALLET_ITEM'),issue(abs(jit-expected_jit)>1,'JIT_AMOUNT'),
 issue(bulk_debit<>gross,'BULK_AMOUNT'),issue(collection<>due or reimbursement<>due,'COLLECTION_AMOUNT'),
 issue(bulk_return<>reversed or customer_return<>reversed or abs(store_return-expected_jit)>1,'WALLET_REFUND')) errors,
 concat_ws('|',issue(channel='FOFOOTC' and jit is null,'JIT_MISSING'),
 issue(channel='FOFOOTC' and rail='GATEWAY' and reimbursement is null,'REIMBURSEMENT_MISSING'),
 issue(channel='FOFODTC' and route='storecash' and collection is null,'COLLECTION_MISSING'),
 issue(channel='FOFOBulk' and bulk_debit is null,'BULK_MISSING'),
 issue(reversed>0 and ((channel='FOFOBulk' and bulk_return is null)
 or (channel='FOFOOTC' and (store_return is null or (rail='GATEWAY' and customer_return is null)))),'WALLET_REFUND_MISSING'),
 issue(missing_rates>0,'MARGIN_RULE_MISSING')) gaps
from base b join franchise f using(oid) left join totals t using(oid);

create or replace table refunds as
select l.oid,l.line_id,l.gross expected_amount,l.evidence erp_source,loc(r.src,r.rn) refund_source,
 r.pg_txn_id,r.refund_event_type,p(r.item_refund_amount) requested,p(r.refund_amount) refunded,
 loc(c.src,c.rn) cred_source,
 concat_ws('|',issue(pg_refund_status='FAILED','REFUND_FAILED'),
 issue(requested<>l.gross or refunded<>l.gross or p(r.pg_refund_amount)<>l.gross,'REFUND_AMOUNT'),
 issue(c.status<>pg_refund_status and not (c.status='COMPLETED' and pg_refund_status='SUCCESS'),'REFUND_CONFLICT')) errors,
 issue(r.refund_event_type is null,'REFUND_PENDING') gaps
from lines l join base b using(oid) left join oms_refund r on l.line_id=r.item_uw_item_id and l.oid=r.order_id
left join pg_cred_events c on c.refund_tracking_id=r.pg_txn_id
where l.remark!='Sale' and (b.rail='GATEWAY' or b.channel='FOFOOTC') and l.gross>0;
