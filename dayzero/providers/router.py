"""Opt-in, bounded cloud advice. The payment pipeline has no provider dependency."""

import json
import os
import re
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from time import perf_counter_ns

from dayzero.providers import aws


@dataclass(frozen=True)
class Reply:
    text: str
    input_tokens: int
    output_tokens: int


class Bedrock:
    name = "bedrock"

    def __init__(self, model):
        self.model = model
        self.client = None

    def generate(self, prompt):
        if self.client is None:
            self.client = aws.client("bedrock-runtime")
        result = self.client.converse(
            modelId=self.model,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 128, "temperature": 0.0},
        )
        return Reply(
            result["output"]["message"]["content"][0]["text"],
            result["usage"]["inputTokens"],
            result["usage"]["outputTokens"],
        )


class Vertex:
    name = "vertex"

    def __init__(self, model, project, location):
        self.model, self.project, self.location = model, project, location
        self.client = None

    def generate(self, prompt):
        if self.client is None:
            from google import genai

            self.client = genai.Client(
                vertexai=True,
                project=self.project,
                location=self.location,
                http_options={"timeout": 12000, "retry_options": {"attempts": 1}},
            )
        response = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config={
                "max_output_tokens": 128,
                "temperature": 0,
                "response_mime_type": "application/json",
                "automatic_function_calling": {"disable": True},
            },
        )
        usage = response.usage_metadata
        return Reply(
            response.text,
            usage.prompt_token_count,
            usage.total_token_count - usage.prompt_token_count,
        )


def error_code(exc):
    response = getattr(exc, "response", None)
    code = response.get("Error", {}).get("Code", "") if isinstance(response, dict) else ""
    return (
        code
        if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", code)
        else type(exc).__name__
    )


class Router:
    """Reserve an operator-supplied maximum per attempt, including ambiguous failures."""

    def __init__(
        self, draft=None, verify=None, *, limit=Decimal(0), reserve=Decimal(0), rates=None
    ):
        self.providers = {"draft": draft, "verify": verify}
        self.limit, self.reserve, self.rates = limit, reserve, rates
        self.spent = Decimal(0)
        self.reserved = Decimal(0)
        self.calls = 0
        self.tokens = 0
        self.disabled = False
        self.textract = None
        self.guide_enabled = False
        self.ocr_disabled = False
        self.cache = {}
        self.events = Counter()

    @classmethod
    def aws_only(cls, *, guide_only=False):
        try:
            limit = Decimal(os.getenv("DAYZERO_BUDGET_USD", "0.50"))
        except ArithmeticError as exc:
            raise ValueError("Invalid DAYZERO_BUDGET_USD") from exc
        if not limit.is_finite() or limit <= 0:
            raise ValueError("Invalid DAYZERO_BUDGET_USD")
        profile = os.getenv("DAYZERO_AWS_PROFILE") or "vision-hack-mfa"
        draft, verify = Bedrock(aws.MICRO), Bedrock(aws.LITE)
        router = cls(draft, verify, limit=limit, reserve=Decimal("0.001"), rates=aws.RATES)
        router.guide_enabled = True
        if guide_only:
            # The ZIP assistant creates its Bedrock client only after a submitted opt-in question.
            return router
        try:
            draft.client = verify.client = aws.client("bedrock-runtime", profile)
            router.textract = aws.client("textract", profile)
        except Exception as exc:
            raise ValueError(
                "AWS client setup failed. Check the MFA profile and run ./scripts/aws-mfa.sh"
            ) from exc
        return router

    def ocr(self, image, width, height, page, *, invoice_id, log):
        start = perf_counter_ns()
        status = "skipped"
        cost = Decimal(0)
        error = None
        try:
            if (
                self.ocr_disabled
                or self.spent + aws.PAGE_USD > self.limit
                or len(image) > 5 * 1024 * 1024
            ):
                return None
            self.calls += 1
            cost = aws.PAGE_USD
            lines = aws.read_lines(self.textract, image, width, height)
            status = "received"
            return lines
        except Exception as exc:  # noqa: BLE001 - fall back to local OCR without leaking SDK data
            status = "unavailable"
            error = error_code(exc)
            self.ocr_disabled = True
            return None
        finally:
            self.spent += cost
            if status == "unavailable":
                self.reserved += cost
            self.events["textract_" + status] += 1
            log(
                "ocr_page",
                start,
                invoice_id=invoice_id,
                page=page,
                provider="textract",
                status=status,
                error=error,
                inference_usd=0 if status == "unavailable" else float(cost),
                reserved_usd=float(cost) if status == "unavailable" else 0,
            )

    @classmethod
    def configured(cls):
        def env(key):
            value = os.getenv("DAYZERO_" + key, "").strip()
            if not value:
                raise ValueError(f"Missing DAYZERO_{key} for --cloud")
            return value

        def positive(key):
            try:
                value = Decimal(env(key))
            except ArithmeticError as exc:
                raise ValueError(f"Invalid DAYZERO_{key}") from exc
            if not value.is_finite() or value <= 0:
                raise ValueError(f"Invalid DAYZERO_{key}")
            return value

        return cls(
            Bedrock(env("BEDROCK_MODEL")),
            Vertex(env("VERTEX_MODEL"), env("GCP_PROJECT"), env("GCP_LOCATION")),
            limit=positive("BUDGET_USD"),
            reserve=positive("RESERVE_USD"),
            rates={
                p: (positive(p.upper() + "_INPUT_PER_M"), positive(p.upper() + "_OUTPUT_PER_M"))
                for p in ("bedrock", "vertex")
            },
        )

    @property
    def dual_bedrock(self):
        return all(isinstance(p, Bedrock) for p in self.providers.values())

    @property
    def enabled(self):
        return self.providers["draft"] is not None

    def request(self, role, prompt, invoice_id, log):
        provider = self.providers[role]
        start = perf_counter_ns()
        key = (role, prompt)
        if key in self.cache:
            self.events[provider.name + "_cached"] += 1
            log(
                "explanation_" + role,
                start,
                invoice_id=invoice_id,
                status="cached",
                provider=provider.name,
                model=provider.model,
            )
            return self.cache[key]
        if (
            not provider
            or self.disabled
            or self.reserve <= 0
            or self.spent + self.reserve > self.limit
            or len(prompt) > 4096
        ):
            name = provider.name if provider else "local"
            self.events[name + "_skipped"] += 1
            log(
                "explanation_" + role,
                start,
                invoice_id=invoice_id,
                provider=name,
                status="skipped",
                model=provider.model if provider else None,
                skip_reason=(
                    "disabled"
                    if self.disabled or not provider
                    else "prompt_limit"
                    if len(prompt) > 4096
                    else "budget"
                ),
            )
            return None
        self.calls += 1
        cost = self.reserve
        tokens = 0
        error = None
        reply = None
        status = "unavailable"
        try:
            reply = provider.generate(prompt)
            if not (reply.input_tokens > 0 and reply.output_tokens >= 0):
                raise ValueError("Invalid usage")
            tokens = reply.input_tokens + reply.output_tokens
            self.tokens += tokens
            price_in, price_out = self.rates[
                provider.model if provider.model in self.rates else provider.name
            ]
            cost = (reply.input_tokens * price_in + reply.output_tokens * price_out) / Decimal(
                1000000
            )
            if cost > self.reserve:
                self.disabled = True
                status = "reserve_exceeded"
                return None
            status = "invalid_response"
            # Some Bedrock models wrap the complete object in a Markdown code block.
            text = reply.text.strip()
            fenced = re.fullmatch(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL | re.IGNORECASE)
            payload = json.loads(fenced[1] if fenced else text)
            if isinstance(payload, dict):
                status = "received"
                self.cache[key] = payload
                return payload
        except json.JSONDecodeError:
            return None
        except Exception as exc:  # noqa: BLE001 - SDK exceptions must never bypass local fallback
            error = error_code(exc)
            # Do not log SDK errors, which may contain sensitive request material.
            self.disabled = True
        finally:
            self.spent += cost
            if status == "unavailable":
                self.reserved += cost
            self.events[provider.name + "_" + status] += 1
            log(
                "explanation_" + role,
                start,
                invoice_id=invoice_id,
                provider=provider.name,
                model=provider.model,
                tokens=tokens,
                error=error,
                tokens_in=reply.input_tokens if reply else 0,
                tokens_out=reply.output_tokens if reply else 0,
                inference_usd=0 if status == "unavailable" else float(cost),
                reserved_usd=float(cost) if status == "unavailable" else 0,
                status=status,
            )
        return None
