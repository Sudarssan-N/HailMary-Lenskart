-- Roll the raw snapshot back before joining or allocating evidence. The archive
-- has business/event dates, and only the CMS exports have an export timestamp.
set timezone='Asia/Kolkata';
create or replace macro file_day(path) as
  (regexp_extract(path,'[0-9]{4}-[0-9]{2}-[0-9]{2}')::date);
create or replace macro visible_at(stamp) as
  (coalesce(stamp::timestamptz::date <= evidence_date(), false));

delete from sales where not visible_at(date) or file_day(src)>evidence_date()
    or not visible_at(last_updated_at) or not visible_at(updated_at);
delete from costs where not visible_at(date) or file_day(src)>evidence_date();
delete from cost_rollup where last_day((regexp_extract(src,'[0-9]{4}-[0-9]{2}')||'-01')::date)>evidence_date();
delete from oms_order where not visible_at(publish_time) or not visible_at(updatedat)
  or (paymenttransactiondate is not null and not visible_at(paymenttransactiondate));
delete from oms_payment where not visible_at(publish_time) or not visible_at(updatedat);
delete from oms_refund where not visible_at(event_created_at);
delete from wallet where not visible_at(created_date);
delete from cash_lines where not visible_at(exported_at) or not visible_at(source_updated_at)
  or not visible_at(business_date);
delete from cash_day where not visible_at(exported_at) or not visible_at(source_updated_at)
  or cms_collected_1_collection_date::date > evidence_date();
delete from pickup where not visible_at(exported_at) or not visible_at(source_updated_at);
-- Undated manual overrides are not evidence of receipt at an earlier cutoff.
delete from manual;
delete from ins_orders where not visible_at(order_date) or not visible_at(delivery_date);
delete from ins_cd where not visible_at(transaction_date);
delete from cod_fsr where not visible_at(if(order_status='RTO',rto_date,delivered_at));
delete from cod_bluedart where file_day(src)>evidence_date();
delete from cod_delhivery where file_day(src)>evidence_date();
delete from cod_summary where file_day(src)>evidence_date() or strptime(payment_date,'%d/%m/%Y')::date>evidence_date();
delete from cod_shadowfax where file_day(src)>evidence_date() or not visible_at(date_of_payment);
delete from cod_velocity where file_day(src)>evidence_date() or strptime(utr_date,'%d/%m/%Y')::date>evidence_date();
delete from pg_cred_events where file_day(src)>evidence_date() or not visible_at(refund_updated_at);
-- Provider settlement dates are normalized in gateways.sql.
delete from statements where statement_date>evidence_date()
   or src in (select src from bank where dt>evidence_date());
delete from bank where src not in (select src from statements);
