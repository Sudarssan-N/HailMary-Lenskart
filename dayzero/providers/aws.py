"""Single-region AWS clients. Construct only when explicitly requested."""

import os
from decimal import Decimal

REGION = "us-east-1"
MICRO = "amazon.nova-micro-v1:0"
LITE = "amazon.nova-lite-v1:0"
# AWS regional standard on-demand prices in USD per million tokens and per OCR page.
RATES = {MICRO: (Decimal("0.035"), Decimal("0.14")), LITE: (Decimal("0.06"), Decimal("0.24"))}
PAGE_USD = Decimal("0.0015")


def client(service, profile=None):
    import boto3
    from botocore.config import Config

    # Explicit profile overrides any long-lived credentials sourced by the starter kit.
    session = boto3.Session(profile_name=profile or os.getenv("DAYZERO_AWS_PROFILE") or None)
    return session.client(
        service,
        region_name=REGION,
        config=Config(
            connect_timeout=4,
            read_timeout=15,
            retries={"total_max_attempts": 1},
            ignore_configured_endpoint_urls=True,
        ),
    )


def read_lines(textract, image, width, height):
    response = textract.detect_document_text(Document={"Bytes": image})
    lines = []
    for block in response["Blocks"]:
        if block["BlockType"] != "LINE":
            continue
        rect = block["Geometry"]["BoundingBox"]
        x, y = rect["Left"] * width, rect["Top"] * height
        bbox = [round(v, 2) for v in [x, y, x + rect["Width"] * width, y + rect["Height"] * height]]
        lines.append((block["Text"], bbox, "textract", round(block["Confidence"], 2)))
    if not lines:
        raise ValueError("No OCR lines")
    return lines
