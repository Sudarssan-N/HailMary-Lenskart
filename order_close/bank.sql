-- Bank dates can be later than settlement dates. Use terminal and collection
-- dates from narration. Two couriers omit UTRs and post the next working day.
create or replace table movements as
with parsed as (
 select b.*,case
 when kind='MSC' then regexp_extract(narr,'HK[0-9]+')||'|'||
   coalesce(try_strptime(right(narr,8),'%d/%m/%y'),try_strptime(right(narr,6),'%d%m%y'))::date
 when kind='COL' then 'HKC'||regexp_extract(narr,'LKHACK +([0-9]+)',1)||'|'||
   strptime(regexp_extract(narr,'[0-9]{2}/[0-9]{2}')||'/'||
     if(month(b.dt)=1 and contains(narr,'/12-'),year(b.dt)-1,year(b.dt)),'%d/%m/%Y')::date
 when ref like 'EASEHACK%' then regexp_extract(narr,'EASEBUZZ-[0-9]+-[0-9]+')
 when ref like 'INSHACK%' then regexp_extract(narr,'MEDIBUDDY|VISIT HEALTH|VISION SURE')
   ||'|'||strftime(b.dt-interval 1 month,'%Y-%m')
 when ref like 'CODHACK%' and contains(narr,'BLUE DART') then 'BLUEDART|'||d.dt
 when ref like 'CODHACK%' and contains(narr,'DELHIVERY') then 'DELHIVERY|'||d.dt
 when kind='STO' then null else ref end batch
 from bank b join days a on b.dt=a.dt left join days d on d.working and d.seq=a.seq-1
)
select *,loc(src,rn) evidence from parsed;

create or replace table legs as
select oid,if(refund,'REFUND','CAPTURE') leg,provider,txn,expected_gross expected_amount,
 gross observed_amount,fee,tax,net,due_date,settled,batch,errors,gaps,evidence,source_ref support
from pg
union all
select oid,if(order_status='RTO','RTO','COD'),partner,awb,
 if(order_status='RTO',0,expected),net,null,null,net,due_date,settled,batch,errors,gaps,evidence,
 concat_ws(';',delivery_source,summary_source) from cod
union all
select c.oid,'CASH',facility_code,null,if(b.rail='CASH',b.due,b.split2),
 net,null,null,net,null,settled,batch,errors,gaps,evidence,
 concat_ws(';',day_source,pickup_source,manual_source) from cash c join base b using(oid)
union all
select oid,'INSURANCE',vendor,null,due,net,null,null,net,null,null,batch,errors,gaps,evidence,
 concat_ws(';',policy_source,terms_source) from insurance join base using(oid);

create or replace table settlements as
with reports as (
 select batch,min(provider) provider,count(*) legs,count(distinct oid) orders,
 sum(net) expected_net,count(*) filter(net is null) incomplete,max(settled) settled
 from legs where batch is not null group by batch
), credits as (
 select batch,count(*) postings,sum(amt) bank_net,min(dt) bank_date,
 string_agg(evidence,';' order by evidence) bank_sources
 from movements where kind!='STO' group by batch
)
select *,bank_net-expected_net difference, case
 when legs is null then 'UNALLOCATED_BANK'
 when postings is null and expected_net=0 and incomplete=0 then 'NET_ZERO'
 when postings is null then 'BANK_MISSING'
 when postings<>1 then 'AMBIGUOUS_BANK'
 when incomplete>0 then 'BATCH_INCOMPLETE'
 when bank_net<>expected_net then 'BANK_DIFFERENCE'
 else 'MATCHED' end result
from reports full join credits using(batch);
