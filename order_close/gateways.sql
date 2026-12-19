-- A capture and its refunds can land in entirely different bank batches.
create or replace table expected as
with parts as (
 select order_id oid, unnest(coalesce(
   (payments::json->'splitPaymentInfo')::json[],
   [(payments::json->'$.paymentList[-1]')])) leg from oms_order
)
select oid, provider, leg->>'transactionId' txn, upper(leg->>'mode') method,
 coalesce(p(leg->>'amount'),due) gross, false refund, paid_on, oms_source source_ref
from parts join base using(oid) where rail='GATEWAY' and (leg->>'method')!='offlinecash'
union all
select order_id, upper(refund_method),pg_txn_id,null,p(pg_refund_amount),true,
 event_created_at::timestamptz::date,loc(src,rn)
from oms_refund where pg_refund_status='SUCCESS';

create or replace table pg_raw as
select udf_1 oid,'PAYU' provider,payu_id txn,requested_action='refund' refund,
 p(amount) gross,p(payment_processing_fee) fee,p(service_tax) tax,p(net_amount) net,
 payment_type1 method,settlement_date::date settled,merchant_utr batch,loc(src,rn) evidence from pg_payu
union all
select order_id,'PLURAL',transaction_id,trxn_type='REFUND',p(gross_txn_amount),
 p(total_fee1234additional_fees),p(total_taxesabc),p(paid_to_merchant_ac),instrument_type,
 strptime(settlement_date,'%d-%m-%Y')::date,utr_no,loc(src,rn) from pg_plural
union all
select order_id,'RAZORPAY',entity_id,transaction_entity='refund',p(amount),p(fee_exclusive_tax),
 p(tax),p(credit)-p(debit),upper(payment_method),to_timestamp(settled_at::bigint)::date,
 settlement_utr,loc(src,rn) from pg_razorpay
union all
select udf1,'EASEBUZZ',coalesce(ebz_refund_id,easebuzz_id),transaction_type='refund',
 p(amount),p(service_charge),p(gst),p(settlement_amount),card_type,settlement_date::date,
 settlement_id,loc(src,rn) from pg_easebuzz where transaction_status!='refund_failed'
union all
select split_part(merchant_order_id,'-',2),'CRED',entity_id,entity_type='refund',
 p(amount),p(cred_revenue_share),p(tax),p(credit)-p(debit),
 if(payment_method_1 like 'UPI%','UPI','CARD'),settlement_time::timestamptz::date,
 settlement_utr,loc(src,rn) from pg_cred
union all
select merchantorderid,'PHONEPE',phonepereferenceid,paymenttype='REFUND',abs(p(amount)),
 p(fee),p(igst)+p(cgst)+p(sgst),p(amount)-p(fee)-p(igst)-p(cgst)-p(sgst),
 'UPI',settlementdate::date,bankreferenceno,loc(src,rn) from pg_phonepe
union all
select dealskart_order_id,'PINELAB',tran_id,debitcredit_type='DEBIT',p(domestic_amt),
 p(msf),p(serv_tax),p(net_amount),if(card_type='UPI','UPI','CARD'),settle_date::date,
 terminal_number||'|'||settle_date::date,loc(src,rn) from pg_pinelabs
union all
select lenskart_order_id,'RAZORPAY_POS',txn_id,debitcredit_type='DEBIT',p(gross_amt),
 p(mdr_amt),p(cgst_amt)+p(sgst_amt)+p(igst_amt),p(net_amount),payment_mode,settle_date::date,
 tid||'|'||settle_date::date,loc(src,rn) from pg_razorpay_pos;

delete from pg_raw where settled>evidence_date() or
 (evidence_date()<date '2027-01-31' and (settled is null or
 regexp_extract(evidence,'[0-9]{4}-[0-9]{2}-[0-9]{2}')::date>evidence_date()));

create or replace table pg as
with unique_pg as (
 select *, count(*) over(partition by provider,txn) copies from pg_raw
 qualify row_number() over(partition by provider,txn order by evidence)=1
), matched as (
 select oid,provider,txn,refund,e.paid_on,e.source_ref,e.gross expected_gross,
 e.method expected_method, g.gross,g.method,g.settled,g.batch,g.evidence,g.net,g.copies,
 if(refund,coalesce(g.fee,0),g.fee) fee,if(refund,coalesce(g.tax,0),g.tax) tax
 from expected e full join unique_pg g using(oid,provider,txn,refund)
), rules as (
 select m.*,rule_id, if(refund,0,round(gross*_value::decimal(8,4)/100)::bigint) expected_fee,
 if(refund,0,round(fee*tax_rate::int/100)::bigint) expected_tax,
 b.dt due_date
 from matched m
 left join mdr_pg_commercials r on replace(upper(r.provider),' ','')=replace(replace(m.provider,'PINELAB','PINELABS'),'_','')
   and r.payment_mode=coalesce(m.expected_method,m.method) and active='true'
   and paid_on between effective_from::date and coalesce(effective_to::date,date '9999-12-31')
 left join days a on paid_on=a.dt
 left join days b on b.working and b.seq=a.seq+right(r.settlement_cycle,1)::int
)
select *,concat_ws('|',issue(source_ref is null,'UNEXPECTED_PG'),
 issue(expected_gross<>gross,'PG_AMOUNT'),issue(expected_method<>method,'PG_METHOD'),
 issue(abs(fee-expected_fee)>1,'MDR'),issue(abs(tax-expected_tax)>1,'MDR_TAX'),
 issue(net<>if(refund,-gross,gross)-fee-tax,'NET_MATH')) errors,
 concat_ws('|',issue(evidence is null,if(refund,'REFUND_SETTLEMENT_MISSING','CAPTURE_MISSING')),
 issue(not refund and rule_id is null,'MDR_RULE_MISSING'),
 issue(evidence is not null and (net is null or gross is null or fee is null or tax is null or batch is null),'INCOMPLETE_PG')) gaps
from rules;
