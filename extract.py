"""Classify documents in docs/ and extract invoice data, using `claude -p` as the engine.

Usage:
    python3 extract.py              # every file in docs/
    python3 extract.py doc_04.txt   # one file (name or path)
"""
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import validate

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"
RUNS = ROOT / "runs"

CLASSIFY_PROMPT = (
    "Classify this document as invoice, credit_note, delivery_note or other, "
    "and give a short reason."
)
# Baseline instruction (scored in runs/20261208-184105). To re-run it, set EXTRACT_PROMPT to this.
EXTRACT_PROMPT_BASELINE = "Extract the invoice data from this document. Dates in ISO form (YYYY-MM-DD)."
EXTRACT_PROMPT_STRICT = (
    "Extract the invoice data from this document. Dates in ISO form (YYYY-MM-DD). "
    "Use only what the document itself states. If a value is not written on the document, "
    "return null for it. Do not calculate, infer or assume a value from other fields or from "
    "general knowledge. A value the document explicitly states as zero, for example "
    "'no VAT charged', is 0, not null."
)
# Strict rule (scored in runs/20261208-184649) plus the stated-total / conflict rule.
EXTRACT_PROMPT_CONFLICT = (
    EXTRACT_PROMPT_STRICT + " "
    "Report the total exactly as stated on the document and never correct it. Also compute "
    "calculated_total as the sum of the line amounts plus tax (null tax counts as 0), and set "
    "conflict_detected to true if the stated total differs from calculated_total, or if any "
    "line's amount differs from its quantity times unit price."
)
EXTRACT_PROMPT = EXTRACT_PROMPT_CONFLICT

CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "doc_type": {"type": "string", "enum": ["invoice", "credit_note", "delivery_note", "other"]},
        "reason": {"type": "string"},
    },
    "required": ["doc_type", "reason"],
    "additionalProperties": False,
}

NULLABLE_STR = {"type": ["string", "null"]}
NULLABLE_NUM = {"type": ["number", "null"]}

INVOICE_SCHEMA = {
    "type": "object",
    "properties": {
        "invoice_number": {"type": "string"},
        "supplier_name": {"type": "string"},
        "invoice_date": NULLABLE_STR,
        "due_date": NULLABLE_STR,
        "po_number": NULLABLE_STR,
        "currency": {"type": "string", "enum": ["USD", "EUR", "GBP", "other"]},
        "line_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "quantity": NULLABLE_NUM,
                    "unit_price": NULLABLE_NUM,
                    "amount": {"type": "number"},
                },
                "required": ["description", "quantity", "unit_price", "amount"],
                "additionalProperties": False,
            },
        },
        "subtotal": NULLABLE_NUM,
        "tax": NULLABLE_NUM,
        "total": NULLABLE_NUM,
        "payment_terms": NULLABLE_STR,
        "calculated_total": NULLABLE_NUM,
        "conflict_detected": {"type": "boolean"},
    },
    "required": [
        "invoice_number", "supplier_name", "invoice_date", "due_date", "po_number",
        "currency", "line_items", "subtotal", "tax", "total", "payment_terms",
        "calculated_total", "conflict_detected",
    ],
    "additionalProperties": False,
}


# Keep unrelated CLAUDE.md files (~/.claude/CLAUDE.md and any in parent folders such as
# ~/Downloads) out of the model's context. Documented at
# https://code.claude.com/docs/en/env-vars ; works with subscription login, unlike --bare.
CLAUDE_ENV_OVERRIDES = {"CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1"}


class ClaudeError(RuntimeError):
    pass


def ask_claude(instruction: str, document: str, schema: dict) -> tuple[dict, float]:
    """Run one `claude -p` call (no shell, no tools) and return (structured_output, cost_usd)."""
    cmd = [
        "claude", "-p",
        "--tools", "",
        "--output-format", "json",
        "--json-schema", json.dumps(schema),
    ]
    prompt = f"{instruction}\n\n{document}"
    env = {**os.environ, **CLAUDE_ENV_OVERRIDES}
    proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        raise ClaudeError(
            f"claude exited with code {proc.returncode}\nstderr: {proc.stderr.strip()}\n"
            f"stdout: {proc.stdout.strip()[:2000]}"
        )
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise ClaudeError(f"claude did not return JSON ({e}): {proc.stdout[:2000]}") from e
    if result.get("is_error"):
        raise ClaudeError(f"claude reported an error: {json.dumps(result)[:2000]}")
    structured = result.get("structured_output")
    if not structured:
        raise ClaudeError(f"claude returned no structured_output: {json.dumps(result)[:2000]}")
    return structured, float(result.get("total_cost_usd") or 0.0)


def process(path: Path, out_dir: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    classification, cost = ask_claude(CLASSIFY_PROMPT, text, CLASSIFY_SCHEMA)
    extraction = None
    if classification["doc_type"] == "invoice":
        extraction, extract_cost = ask_claude(EXTRACT_PROMPT, text, INVOICE_SCHEMA)
        cost += extract_cost
    record = {
        "doc_type": classification["doc_type"],
        "reason": classification["reason"],
        "extraction": extraction,
        "validation": validate.validate(extraction) if extraction else None,
        "cost_usd": round(cost, 6),
    }
    (out_dir / f"{path.name}.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    return record


def main(argv: list[str]) -> int:
    if len(argv) > 1:
        raise SystemExit("usage: extract.py [document]")
    if argv:
        p = Path(argv[0])
        path = p if p.exists() else DOCS / p.name
        if not path.is_file():
            raise SystemExit(f"no such document: {argv[0]}")
        paths = [path]
    else:
        paths = sorted(p for p in DOCS.iterdir() if p.is_file() and not p.name.startswith("."))

    out_dir = RUNS / datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=False)

    total_cost = 0.0
    for path in paths:
        record = process(path, out_dir)  # ClaudeError propagates: fail loudly
        total_cost += record["cost_usd"]
        ex = record["extraction"]
        detail = (
            f"{ex['invoice_number']} | {ex['supplier_name']} | total={ex['total']} {ex['currency']}"
            if ex else record["reason"]
        )
        print(f"{path.name:<12} {record['doc_type']:<14} ${record['cost_usd']:.4f}  {detail}")
    print(f"\n{len(paths)} document(s), total cost ${total_cost:.4f}, results in {out_dir.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
