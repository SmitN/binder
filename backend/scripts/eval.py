"""Accuracy eval for page classification and field extraction.

    make eval-classify          # python -m scripts.eval --stage classify
    make eval-extract           # python -m scripts.eval --stage extract

Runs the configured LLM client (LLM_PROVIDER) over a labeled set built from the
synthetic SAMPLE forms in app/devtools/synthetic_docs.py: every supported doc type,
a second tax year, forms with blank boxes, an illegible box, a 1099-B continuation
page and a blank page. Labels come from the generator, so no real client data is
involved and nothing here is PII.

With LLM_PROVIDER=fake the numbers only prove the harness and the plumbing (the
fake client reads the PDF text layer). With LLM_PROVIDER=anthropic every case is a
billed API call: the script prints how many calls it will make and asks for --yes.

Calls are attributed in llm_calls to a firm named "Binder Eval (synthetic)", created
on first use, so their cost shows up like any other firm's.

The report prints counts, rates and field keys only: never extracted values.
``--out report.json`` also writes the per-case results (still no values).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.config import get_settings
from app.db import async_session_factory
from app.devtools import synthetic_docs as docs
from app.models.enums import DocType
from app.repos.firms import create_firm, get_firm_by_name
from app.repos.llm_calls import list_llm_calls
from app.schemas.doctypes import get_schema
from app.services import imaging
from app.services.llm import LLMClient, get_llm
from app.services.normalize import normalize
from app.services.validation import LOW_CONFIDENCE_THRESHOLD

EVAL_FIRM = "Binder Eval (synthetic)"


@dataclass
class Case:
    """One labeled document: its PDF and, per page, the expected classification."""

    name: str
    doc_type: DocType
    tax_year: int | None
    pdf: bytes
    continuation_pages: tuple[int, ...] = ()  # 0-based indexes of continuation pages
    # Expected printed value per schema key (None = blank box, ILLEGIBLE = unreadable).
    values: dict[str, str | None] = field(default_factory=dict)


def build_cases() -> list[Case]:
    cases: list[Case] = []
    for doc_type, make in docs.MAKERS.items():
        values = docs.default_values(doc_type)
        cont = (1,) if doc_type == DocType.FORM_1099_B else ()
        cases.append(Case(f"{doc_type.value}/default", doc_type, 2025, make(), cont, values))
        # A different tax year: the year must come from the page, not a default.
        cases.append(
            Case(f"{doc_type.value}/2024", doc_type, 2024, make(tax_year=2024), cont, values)
        )
    # Blank boxes: drop every optional amount the form prints.
    for doc_type in (DocType.W2, DocType.FORM_1099_INT, DocType.FORM_1099_R):
        schema = get_schema(doc_type)
        if schema is None:
            continue
        values = docs.default_values(doc_type)
        blanked = {
            s.key: None for s in schema.fields if not s.required and values.get(s.key) is not None
        }
        # Keep at least half of them so the form still reads as that form.
        keys = sorted(blanked)[: max(1, len(blanked) // 2)]
        overrides: dict[str, str | None] = {k: None for k in keys}
        cases.append(
            Case(
                f"{doc_type.value}/blank-boxes",
                doc_type,
                2025,
                docs.MAKERS[doc_type](**overrides),
                values={**values, **overrides},
            )
        )
    # An illegible box must come back unreadable, never guessed.
    w2 = docs.default_values(DocType.W2)
    cases.append(
        Case(
            "W2/illegible-wages",
            DocType.W2,
            2025,
            docs.make_w2(wages=docs.UNREADABLE),
            values={**w2, "wages": docs.UNREADABLE},
        )
    )
    cases.append(Case("BLANK/page", DocType.BLANK, None, docs.make_blank_page()))
    return cases


# --- scoring ------------------------------------------------------------------------


@dataclass
class PageResult:
    case: str
    page: int
    expected: str
    got: str
    year_ok: bool
    continuation_ok: bool
    confidence: float


@dataclass
class FieldResult:
    case: str
    doc_type: str
    key: str
    expected_status: str
    got_status: str
    value_ok: bool
    confidence: float

    @property
    def correct(self) -> bool:
        return self.expected_status == self.got_status and self.value_ok


def _expected_status(raw: str | None) -> str:
    if raw is None:
        return "blank"
    if raw == docs.UNREADABLE:
        return "unreadable"
    return "present"


async def _render(pdf: bytes) -> list[imaging.RenderedPage]:
    return await asyncio.to_thread(imaging.split_to_pages, pdf, imaging.FileKind.PDF)


async def eval_classify(
    llm: LLMClient, session: Any, firm_id: UUID, cases: list[Case]
) -> dict[str, Any]:
    results: list[PageResult] = []
    for case in cases:
        for index, page in enumerate(await _render(case.pdf)):
            got = await llm.classify_page(
                session, firm_id, image_png=page.png, text_layer=page.text
            )
            continuation = index in case.continuation_pages
            # A continuation page is labeled with its parent's type.
            results.append(
                PageResult(
                    case=case.name,
                    page=index,
                    expected=case.doc_type.value,
                    got=got.doc_type.value,
                    year_ok=case.tax_year is None or got.tax_year == case.tax_year,
                    continuation_ok=got.is_continuation == continuation,
                    confidence=got.confidence,
                )
            )
    by_type: dict[str, list[PageResult]] = defaultdict(list)
    for r in results:
        by_type[r.expected].append(r)
    confusion = Counter((r.expected, r.got) for r in results if r.expected != r.got)
    correct = [r for r in results if r.expected == r.got]
    return {
        "pages": len(results),
        "doc_type_accuracy": _rate(len(correct), len(results)),
        "tax_year_accuracy": _rate(sum(r.year_ok for r in results), len(results)),
        "continuation_accuracy": _rate(sum(r.continuation_ok for r in results), len(results)),
        # Wrong AND confident is the expensive failure: it skips the low-confidence queue.
        "confident_wrong": sum(
            1 for r in results if r.expected != r.got and r.confidence >= LOW_CONFIDENCE_THRESHOLD
        ),
        # Choosing OTHER when unsure is the documented, acceptable failure mode.
        "wrong_as_other": sum(1 for r in results if r.expected != r.got and r.got == "OTHER"),
        "by_type": {
            t: _rate(sum(r.expected == r.got for r in rs), len(rs))
            for t, rs in sorted(by_type.items())
        },
        "confusion": [
            {"expected": e, "got": g, "count": n} for (e, g), n in confusion.most_common()
        ],
        "cases": [asdict(r) for r in results],
    }


async def eval_extract(
    llm: LLMClient, session: Any, firm_id: UUID, cases: list[Case]
) -> dict[str, Any]:
    results: list[FieldResult] = []
    for case in cases:
        schema = get_schema(case.doc_type)
        if schema is None or not case.values:
            continue
        pages = await _render(case.pdf)
        got = await llm.extract_fields(
            session,
            firm_id,
            doc_type=case.doc_type,
            schema=schema,
            images_png=[p.png for p in pages],
            text_layers=[p.text for p in pages],
        )
        for spec in schema.fields:
            raw = case.values.get(spec.key)
            expected_status = _expected_status(raw)
            extracted = got.fields.get(spec.key)
            got_status = extracted.status if extracted else "blank"
            value_ok = True
            if expected_status == "present":
                got_value = extracted.value if extracted else None
                value_ok = normalize(spec.kind, got_value) == normalize(spec.kind, raw)
            results.append(
                FieldResult(
                    case=case.name,
                    doc_type=case.doc_type.value,
                    key=spec.key,
                    expected_status=expected_status,
                    got_status=got_status,
                    value_ok=value_ok,
                    confidence=extracted.confidence if extracted else 0.0,
                )
            )
    present = [r for r in results if r.expected_status == "present"]
    by_type: dict[str, list[FieldResult]] = defaultdict(list)
    for r in results:
        by_type[r.doc_type].append(r)
    wrong = [r for r in results if not r.correct]
    return {
        "fields": len(results),
        "field_accuracy": _rate(len(results) - len(wrong), len(results)),
        "present_value_accuracy": _rate(sum(r.correct for r in present), len(present)),
        "status_accuracy": _rate(
            sum(r.expected_status == r.got_status for r in results), len(results)
        ),
        # A guess where the box was illegible or empty breaks "never guess".
        "guessed": sum(
            1 for r in results if r.expected_status != "present" and r.got_status == "present"
        ),
        "confident_wrong": sum(1 for r in wrong if r.confidence >= LOW_CONFIDENCE_THRESHOLD),
        "by_type": {
            t: _rate(sum(r.correct for r in rs), len(rs)) for t, rs in sorted(by_type.items())
        },
        "wrong_fields": [
            {
                "case": r.case,
                "key": r.key,
                "expected": r.expected_status,
                "got": r.got_status,
                "value_ok": r.value_ok,
                "confidence": r.confidence,
            }
            for r in wrong
        ],
        "cases": [asdict(r) for r in results],
    }


def _rate(n: int, d: int) -> float:
    return round(n / d, 4) if d else 0.0


def _print(stage: str, report: dict[str, Any]) -> None:
    print(f"\n== {stage} ==")
    for key, value in report.items():
        if key in ("cases", "by_type", "confusion", "wrong_fields"):
            continue
        print(f"  {key:24} {value}")
    print("  by type:")
    for t, rate in report["by_type"].items():
        print(f"    {t:20} {rate:.2%}")
    for row in report.get("confusion", [])[:10]:
        print(f"  confused {row['expected']} -> {row['got']} x{row['count']}")
    for row in report.get("wrong_fields", [])[:20]:
        print(
            f"  wrong {row['case']}:{row['key']} expected={row['expected']} got={row['got']} "
            f"value_ok={row['value_ok']} conf={row['confidence']:.2f}"
        )


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--stage", choices=["classify", "extract", "all"], default="all")
    parser.add_argument("--limit", type=int, default=None, help="only the first N cases")
    parser.add_argument("--yes", action="store_true", help="allow billed API calls")
    parser.add_argument("--out", help="write the full JSON report here")
    args = parser.parse_args(argv)

    settings = get_settings()
    cases = build_cases()[: args.limit]
    stages = ["classify", "extract"] if args.stage == "all" else [args.stage]
    if settings.llm_provider == "anthropic":
        pages = 0
        for c in cases:
            pages += len(await _render(c.pdf))
        calls = (pages if "classify" in stages else 0) + (
            sum(1 for c in cases if c.values) if "extract" in stages else 0
        )
        print(f"LLM_PROVIDER=anthropic, model {settings.llm_model}: about {calls} billed calls.")
        if not args.yes:
            print("Re-run with --yes to spend them.", file=sys.stderr)
            return 2
    else:
        print("LLM_PROVIDER=fake: this checks the harness, not model accuracy.")

    llm = get_llm()
    report: dict[str, Any] = {"provider": settings.llm_provider, "cases": len(cases)}
    async with async_session_factory() as session:
        firm = await get_firm_by_name(session, EVAL_FIRM) or await create_firm(
            session, name=EVAL_FIRM
        )
        await session.commit()
        started = datetime.now(UTC)
        if "classify" in stages:
            report["classify"] = await eval_classify(llm, session, firm.id, cases)
            await session.commit()
        if "extract" in stages:
            report["extract"] = await eval_extract(llm, session, firm.id, cases)
            await session.commit()
        spent = [c for c in await list_llm_calls(session, firm.id) if c.ts >= started]
        report["llm_calls"] = len(spent)
        report["input_tokens"] = sum(c.input_tokens for c in spent)
        report["output_tokens"] = sum(c.output_tokens for c in spent)

    for stage in stages:
        _print(stage, report[stage])
    print(
        f"\n{report['llm_calls']} LLM calls, {report['input_tokens']} input / "
        f"{report['output_tokens']} output tokens"
    )
    if args.out:
        with open(args.out, "w") as fh:
            json.dump(report, fh, indent=2)
        print(f"report written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
