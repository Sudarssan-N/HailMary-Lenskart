"""Reconcile the July–December pack locally with no cloud or UI dependencies."""

import argparse
import hashlib
import json
import os
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
from ingest import ingest

HERE = Path(__file__).resolve().parent
DEFAULT = HERE.parent / "output" / "order-close"
STAGES = ("base", "gateways", "routes", "bank", "controls", "close", "accruals")
SNAPSHOT = date(2027, 1, 31)
DAY_ONE = date(2027, 1, 1)
TABLES = (
    "accruals",
    "stores",
    "daily",
    "orders",
    "settlements",
    "legs",
    "movements",
    "statements",
    "lines",
    "refunds",
    "pg",
    "insurance",
    "wallet_checks",
    "costs_monthly",
)


def rows(db, sql, params=()):
    cur = db.execute(sql, params)
    names = [c[0] for c in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def check(db):
    checks = {
        "store coverage": """select count(*)=count(distinct order_id) and count(*)=count(store_name)
           from orders left join stores using(store)""",
        "order coverage": """select (select count(*) from orders)=(select count(*) from oms_order)
            and count(*)=count(distinct order_id) and count(business_date)=count(*)
            and count(oms_source)=count(*) from orders""",
        "ERP repeats are equivalent": """select not exists(select 1 from sales
            group by sale_order_item_code,remark having count(distinct (display_order_code,barcode,
            grand_total,store_credit,date,net_cogs,net_sales,tax_collected,nav_channel))>1)""",
        "ERP line coverage": "select sum(copies)=(select count(*) from sales) from lines",
        "gateway keys": "select count(*)=count(distinct (provider,txn)) from pg_raw",
        "gateway evidence": "select count(evidence)=(select count(*) from pg_raw) from pg",
        "remittance coverage": "select count(evidence)=(select count(*) from remit) from cod",
        "refund coverage": "select count(refund_source)=(select count(*) from oms_refund) from refunds",
        "pickup coverage": "select count(*)=(select count(*) from cash_lines where is_deleted='0') from cash",
        "policy coverage": "select count(*)=(select count(*) from ins_orders) from insurance",
        "statement balances": "select count(*)>0 and max(abs(delta))=0 from statements",
        "posting coverage": """select sum(postings)=(select count(*) from bank where kind!='STO')
             and sum(bank_net)=(select sum(amt) from bank where kind!='STO') from settlements""",
        "single allocation": """select sum(matched_batch_net)=(select sum(bank_net)
             from settlements where result='MATCHED') from orders""",
        "closed evidence": """select count(*)=0 from orders where status='CLOSED' and
            (errors!='' or gaps!='' or (evidence_type='BANK' and matched_batch_net is null)
            or due is distinct from oms_total)""",
        "daily conservation": """select sum(orders)=(select count(*) from orders)
             and sum(due)=(select sum(oms_total) from base)
             and bool_and(orders=closed+pending+exceptions) from daily""",
    }
    checks["cutoff"] = """select not exists(select 1 from legs where settled>evidence_date())
        and not exists(select 1 from orders where last_bank_date>evidence_date() or paid_on>evidence_date())
        and not exists(select 1 from movements where dt>evidence_date())
        and not exists(select 1 from lines where dt>evidence_date())"""
    for name, sql in checks.items():
        if db.execute(sql).fetchone()[0] is not True:
            raise ValueError(f"Failed reconciliation check: {name}")
    return list(checks)


def report(db, archive, target, cutoff):
    checks = check(db)
    with archive.open("rb") as f:
        fingerprint = hashlib.file_digest(f, "sha256").hexdigest()
    summary = {
        "snapshot": cutoff.isoformat(),
        "accruals": rows(
            db,
            """select count(*) batches,coalesce(sum(expected_net),0) net,
            coalesce(sum(amount_paise),0) gross from accruals""",
        )[0],
        "quarter": rows(
            db,
            """select count(*) orders,count(*) filter(status='CLOSED') closed,
            count(*) filter(status='PENDING') pending,count(*) filter(status='EXCEPTION') exceptions
            from orders where business_date>=date '2026-10-01'""",
        )[0],
        "currency": "INR",
        "amount_unit": "paise",
        "archive_sha256": fingerprint,
        "archive": archive.name,
        "owners": rows(
            db,
            """select company,legal_owner,count(distinct oid) orders,
            count(distinct invoice_no) invoices from lines where remark='Sale' group by all""",
        ),
        "stores": rows(
            db,
            """select s.*,count(o.order_id) orders,
            count(*) filter(status='CLOSED') closed,count(*) filter(status='PENDING') pending,
            count(*) filter(status='EXCEPTION') exceptions,sum(due) due,sum(gross) gross,
            sum(matched_batch_net) matched_batch_net
            from stores s left join orders o using(store) group by all order by s.store""",
        ),
        "providers": rows(
            db,
            """select provider,count(*) batches,
            count(*) filter(result='MATCHED') matched,
            count(*) filter(result='BANK_MISSING') missing,
            count(*) filter(result='BANK_DIFFERENCE') differences,
            sum(bank_net) bank_net,sum(difference) difference from settlements
            group by provider order by bank_net desc""",
        ),
        "feeds": rows(
            db,
            """select feed,count(*) files,sum(records) records
            from read_csv_auto(?) group by feed order by 1""",
            [str((target if cutoff == SNAPSHOT else target.parent) / "manifest.csv")],
        ),
        "checks_passed": checks,
        "totals": rows(
            db,
            """select min(business_date) first_sale,max(business_date) last_sale,
         count(*) sale_days,sum(orders) orders,sum(closed) closed,sum(pending) pending,
         sum(exceptions) exceptions,sum(gross) gross,sum(due) due,sum(reversed) reversed,
         sum(matched_batch_net) matched_batch_net from daily""",
        )[0],
        "by_channel": rows(
            db,
            """select channel,status,count(*) orders,sum(due) due
         from orders group by all order by 1,2""",
        ),
        "by_evidence": rows(
            db,
            """select evidence_type,status,count(*) orders
         from orders group by all order by 1,2""",
        ),
        "reasons": rows(
            db,
            """select reason,count(distinct order_id) orders from
          (select order_id,unnest(string_split(errors||'|'||gaps,'|')) reason from orders)
          where reason!='' group by reason order by 2 desc,1""",
        ),
        "batches": rows(
            db,
            """select result,count(*) batches,sum(expected_net) expected_net,
          sum(bank_net) bank_net,sum(difference) difference from settlements group by all order by 1""",
        ),
        "statement_count": db.execute("select count(*) from statements").fetchone()[0],
        "missing_statement_days": [
            str(x[0])
            for x in db.execute("""select dt from days
          where working and dt<=evidence_date() and dt>=date '2026-07-01' and dt not in (select dt from bank)
          order by dt""").fetchall()
        ],
        "repeated_erp_lines": db.execute("select sum(duplicates) from orders").fetchone()[0],
    }
    for name, query in {
        "accruals": "select * from accruals order by batch",
        "orders": "select * from orders order by order_id",
        "daily": "select * from daily order by business_date",
        "exceptions": "select * from orders where status='EXCEPTION' order by business_date,order_id",
        "pending": "select * from orders where status='PENDING' order by business_date,order_id",
        "settlements": "select * from settlements order by batch",
        "legs": "select * from legs order by oid,leg,txn,batch",
        "costs_monthly": "select * from costs_monthly order by period,pid,facility",
    }.items():
        if cutoff != SNAPSHOT and name != "accruals":
            continue
        db.execute(f"copy ({query}) to ? (format csv, header)", [str(target / (name + ".csv"))])
    (target / "daily.json").write_text(
        json.dumps(rows(db, "select * from daily order by business_date"), default=str)
    )
    db.execute("attach ? as published", [str(target / "close.duckdb")])
    for table in TABLES:
        db.execute(f"create table published.{table} as select * from main.{table}")
    db.execute("detach published")
    (target / "summary.json").write_text(json.dumps(summary, default=str, indent=2) + "\n")
    print(json.dumps(summary["totals"], default=str), flush=True)


def lookup(path, oid):
    with duckdb.connect(str(path / "close.duckdb"), read_only=True) as db:
        result = rows(db, "select * from orders where order_id=?", [oid])
        if not result:
            raise SystemExit("Order not found")
        record = {"order": result[0]}
        for table in ("lines", "legs", "pg", "refunds", "insurance", "wallet_checks"):
            record[table] = rows(db, f"select * from {table} where oid=?", [oid])
        record["settlements"] = rows(
            db,
            """select * from settlements
          where batch in (select batch from legs where oid=?)""",
            [oid],
        )
        print(json.dumps(record, default=str, indent=2))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", type=Path)
    parser.add_argument("--output", type=Path, default=DEFAULT)
    parser.add_argument("--order", help="Look up one order in the published results")
    args = parser.parse_args()
    if args.order:
        return lookup(args.output, args.order)
    matches = (
        [args.archive] if args.archive else list(HERE.parent.glob("lenskart-0-day-close-*.zip"))
    )
    if len(matches) != 1:
        parser.error("Specify one input ZIP")
    dest = args.output.resolve()
    if dest.exists():
        parser.error("Output already exists. Choose --output with a new directory.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent, prefix=".close-") as tmp:
        target = Path(tmp) / "publish"
        target.mkdir()
        with duckdb.connect(
            str(Path(tmp) / "raw.db"), config={"threads": 2, "memory_limit": "1600MB"}
        ) as db:
            ingest(db, matches[0], target)
            for cutoff in (SNAPSHOT, DAY_ONE):
                db.execute(f"create or replace macro evidence_date() as (date '{cutoff}')")
                folder = target
                if cutoff != SNAPSHOT:
                    folder = target / cutoff.isoformat()
                    folder.mkdir()
                    db.execute((HERE / "cutoff.sql").read_text())
                for stage in STAGES:
                    print(cutoff, stage, flush=True)
                    db.execute((HERE / (stage + ".sql")).read_text())
                report(db, matches[0], folder, cutoff)
        target.rename(dest)
    print(dest)


if __name__ == "__main__":
    main()
