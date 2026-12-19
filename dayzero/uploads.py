"""Read untrusted bills as review evidence, outside the payment ledger."""

import json
import sqlite3
from contextlib import closing
from functools import partial
from hashlib import sha256

from dayzero.skills.bill_fields import PRIVATE, bedrock_fields, labelled
from dayzero.skills.intake_quarantine import BANK, DIRECTIVE, MAX_BYTES, _clean, _pages

SIGNATURES = {b"%PDF-": ".pdf", b"\x89PNG\r\n\x1a\n": ".png", b"\xff\xd8\xff": ".jpg"}


def order_evidence(output, po, company):
    """Read only public purchasing facts. A PO match does not establish invoice identity."""
    if not output or not po or not (output / "sandbox.sqlite").is_file():
        return None
    uri = (output / "sandbox.sqlite").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        row = db.execute("SELECT body FROM orders WHERE id=?", (po,)).fetchone()
        if not row:
            return None
        order = json.loads(row[0])
        if company and order["entity_id"] != company:
            return None
        receipts = [key for (key,) in db.execute("SELECT id FROM receipts WHERE po_id=?", (po,))]
        remaining = None
        if pr := order.get("pr_id"):
            budget = json.loads(
                db.execute("SELECT body FROM requisitions WHERE id=?", (pr,)).fetchone()[0]
            )
            used = db.execute(
                "SELECT coalesce(sum(gross),0) FROM commitments WHERE pr_id=?", (pr,)
            ).fetchone()[0]
            remaining = max(0, budget["approved_paise"] - budget["prior_spent_paise"] - used)
        return {
            "buyer": order["entity_id"],
            "vendor": order["vendor_id"],
            "pr": pr,
            "receipts": receipts,
            "open": order["open"],
            "remaining": remaining,
        }


def read_bill(raw, name, invoices, router, *, output=None, company=None):
    ext = next((kind for magic, kind in SIGNATURES.items() if raw.startswith(magic)), None)
    if not ext or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("Choose a PDF, PNG or JPEG up to 8 MiB.")
    digest = sha256(raw).hexdigest()
    steps, warnings = [], []

    def log(step, start, **event):
        steps.append({"step": step.replace("explanation_", "extraction_"), **event})

    request = {"invoice_id": digest[:12], "log": log}
    remote = partial(router.ocr, **request) if router.textract is not None else None
    lines = []
    for text, *info in _pages(raw, ext, remote, upload=True):
        if len(lines) >= 5000 or len(text) > 4096:
            raise ValueError("Document too complex")
        if text := _clean(text):
            lines.append((text, *info))
    if not lines:
        raise ValueError("Empty bill")
    full = " ".join(line[0] for line in lines)
    safe = [line for line in lines if not PRIVATE.search(line[0])]
    fields, conflicts = labelled(safe, warnings)
    instruction = bool(DIRECTIVE.search(full) or BANK.search(full))
    hold = instruction or bool(conflicts)
    if instruction:
        warnings.append(
            "Possible instructions or bank change. Check independently. Bedrock skipped."
        )
    elif router.enabled:
        proposals = bedrock_fields(safe, router, request)
        if not proposals:
            warnings.append("Bedrock could not verify fields. Showing local extraction only.")
        for key, proposal in proposals.items():
            if key in conflicts:
                continue
            if key in fields and fields[key]["value"] != proposal["value"]:
                hold = True
                warnings.append(f"Bedrock disagrees on {key}. Check the original bill.")
            else:
                fields[key] = proposal
    if any(s["provider"] == "textract" and s["status"] != "received" for s in steps):
        warnings.append("Textract unavailable or skipped. Used Tesseract for those pages.")
    number = fields.get("number", {}).get("value")
    po = fields.get("po", {}).get("value")
    matches = [
        i for i in invoices if i.number == number and (not company or i.entity_id == company)
    ]
    if len(matches) > 1 and po:
        matches = [i for i in matches if any(po in line.references for line in i.lines)]
    match = matches[0] if len(matches) == 1 else None
    if not match:
        warnings.append("No unique invoice number match in this batch.")
    elif po and not any(po in line.references for line in match.lines):
        hold = True
        warnings.append("Purchase order differs from the batch.")
    if match and "gross" in fields and match.gross_paise != fields["gross"]["value"]:
        hold = True
        warnings.append("Bill total differs from the batch.")
    if not number or "gross" not in fields:
        warnings.append("Invoice number or total missing. Check the original bill.")
    evidence = order_evidence(output, po, company)
    if evidence:
        grn = fields.get("grn", {}).get("value")
        if not evidence["open"]:
            hold = True
            warnings.append("The purchase order is closed.")
        if "pr" in fields and fields["pr"]["value"] != evidence["pr"]:
            hold = True
            warnings.append("Requisition does not match the PO.")
        if grn and (
            grn not in evidence["receipts"]
            or (match and match.receipt_id and grn != match.receipt_id)
        ):
            hold = True
            warnings.append("The receipt reference conflicts with purchasing records.")
        if (
            not match
            and evidence["remaining"] is not None
            and "gross" in fields
            and fields["gross"]["value"] > evidence["remaining"]
        ):
            hold = True
            warnings.append("Total exceeds the remaining PR budget after this batch.")
    elif po and output:
        warnings.append("No matching PO in scope. Ask purchasing to verify the reference.")
    return {
        "company": company or getattr(match, "entity_id", None) or (evidence or {}).get("buyer"),
        "order": evidence,
        "intake": "HOLD" if hold else "ASK",
        "id": digest,
        "name": name,
        "pages": max(line[1] for line in lines),
        "methods": sorted({line[3] for line in lines}),
        "fields": fields,
        "warnings": list(dict.fromkeys(warnings)),
        "match": match.invoice_id if match else None,
        "steps": steps,
    }
