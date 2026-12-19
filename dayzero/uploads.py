"""Read untrusted bills as review evidence, outside the payment ledger."""

from functools import partial
from hashlib import sha256

from dayzero.skills.bill_fields import PRIVATE, bedrock_fields, labelled
from dayzero.skills.intake_quarantine import BANK, DIRECTIVE, MAX_BYTES, _clean, _pages

SIGNATURES = {b"%PDF-": ".pdf", b"\x89PNG\r\n\x1a\n": ".png", b"\xff\xd8\xff": ".jpg"}


def read_bill(raw, name, invoices, router):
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
    if DIRECTIVE.search(full) or BANK.search(full):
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
                warnings.append(f"Bedrock disagrees on {key}. Check the original bill.")
            else:
                fields[key] = proposal
    if any(s["provider"] == "textract" and s["status"] != "received" for s in steps):
        warnings.append("Textract unavailable or skipped. Used Tesseract for those pages.")
    number = fields.get("number", {}).get("value")
    po = fields.get("po", {}).get("value")
    matches = [i for i in invoices if i.number == number]
    if len(matches) > 1 and po:
        matches = [i for i in matches if any(po in line.references for line in i.lines)]
    match = matches[0] if len(matches) == 1 else None
    if not match:
        warnings.append("No unique invoice number match in this batch.")
    elif po and not any(po in line.references for line in match.lines):
        warnings.append("Purchase order differs from the batch.")
    if match and "gross" in fields and match.gross_paise != fields["gross"]["value"]:
        warnings.append("Bill total differs from the batch.")
    if not number or "gross" not in fields:
        warnings.append("Invoice number or total missing. Check the original bill.")
    return {
        "id": digest,
        "name": name,
        "pages": max(line[1] for line in lines),
        "methods": sorted({line[3] for line in lines}),
        "fields": fields,
        "warnings": list(dict.fromkeys(warnings)),
        "match": match.invoice_id if match else None,
        "steps": steps,
    }
