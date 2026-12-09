"""Extract all documents in batch/docs/ with `claude -p`, with a confidence for every field.

Usage:
    python3 extract_batch.py

Reuses extract.py's claude -p call (no tools, CLAUDE_CODE_DISABLE_CLAUDE_MDS=1, JSON output,
--json-schema) and its strict extraction instruction with the stated-total / conflict rule.
Runs 4 documents at a time. Every document is extracted (the batch holds only invoices,
so there is no classification step). Writes runs/batch-<timestamp>.json with every
document's raw structured result, cost and seconds.
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from extract import EXTRACT_PROMPT_CONFLICT, ClaudeError, ask_claude

ROOT = Path(__file__).resolve().parent
BATCH = ROOT / "batch"
RUNS = ROOT / "runs"
WORKERS = 4

CONFIDENCE_RULE = (
    "For every field give a confidence from 0 to 100. 90 to 100 means the value is printed "
    "clearly and needs no decoding or conversion; 60 to 89 means it is readable but you had to "
    "decode a damaged character, convert a format (day-first dates, decimal commas) or accept "
    "some doubt; below 60 means you are guessing. Never give 90 or more to a value you had to "
    "decode, convert or infer. A field the document does not state is value null with a "
    "confidence that says how sure you are that it really is absent. Each line item has one "
    "confidence for the whole line."
)
ILLEGIBLE_RULE = 'A line description that cannot be read on the page (for example "[illegible]") is null.'
PROMPT = f"{EXTRACT_PROMPT_CONFLICT} {ILLEGIBLE_RULE} {CONFIDENCE_RULE}"

CONF = {"type": "integer", "description": "0 to 100"}


def scored(value_schema):
    return {
        "type": "object",
        "properties": {"value": value_schema, "confidence": CONF},
        "required": ["value", "confidence"],
        "additionalProperties": False,
    }


NSTR = {"type": ["string", "null"]}
NNUM = {"type": ["number", "null"]}

SCHEMA = {
    "type": "object",
    "properties": {
        "invoice_number": scored({"type": "string"}),
        "supplier_name": scored({"type": "string"}),
        "invoice_date": scored(NSTR),
        "due_date": scored(NSTR),
        "po_number": scored(NSTR),
        "currency": scored({"type": "string", "enum": ["USD", "EUR", "GBP", "other"]}),
        "line_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": NSTR,
                    "quantity": NNUM,
                    "unit_price": NNUM,
                    "amount": {"type": "number"},
                    "confidence": CONF,
                },
                "required": ["description", "quantity", "unit_price", "amount", "confidence"],
                "additionalProperties": False,
            },
        },
        "subtotal": scored(NNUM),
        "tax": scored(NNUM),
        "total": scored(NNUM),
        "payment_terms": scored(NSTR),
        "calculated_total": NNUM,
        "conflict_detected": {"type": "boolean"},
    },
    "required": [
        "invoice_number", "supplier_name", "invoice_date", "due_date", "po_number",
        "currency", "line_items", "subtotal", "tax", "total", "payment_terms",
        "calculated_total", "conflict_detected",
    ],
    "additionalProperties": False,
}


def run_one(path):
    start = time.monotonic()
    try:
        result, cost = ask_claude(PROMPT, path.read_text(encoding="utf-8"), SCHEMA)
        error = None
    except ClaudeError as e:  # record and keep going: one failure must not lose the batch
        result, cost, error = None, 0.0, str(e)
    return path.name, {"result": result, "cost_usd": round(cost, 6),
                       "seconds": round(time.monotonic() - start, 2), "error": error}


def main():
    segments = json.loads((BATCH / "segments.json").read_text())
    paths = sorted((BATCH / "docs").glob("b_*.txt"))
    RUNS.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = RUNS / f"batch-{stamp}.json"

    started = time.monotonic()
    docs = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for name, rec in pool.map(run_one, paths):
            rec = {"segment": segments[name], **rec}
            docs[name] = rec
            r = rec["result"]
            detail = (f"{r['invoice_number']['value']} | total={r['total']['value']} {r['currency']['value']}"
                      if r else f"ERROR {rec['error'][:120]}")
            print(f"{name:<10} {rec['segment']:<8} {rec['seconds']:6.1f}s ${rec['cost_usd']:.4f}  {detail}",
                  flush=True)
    wall = round(time.monotonic() - started, 2)

    run = {
        "stamp": stamp, "prompt": PROMPT, "schema": SCHEMA, "workers": WORKERS,
        "wall_seconds": wall, "total_cost_usd": round(sum(d["cost_usd"] for d in docs.values()), 6),
        "documents": docs,
    }
    out.write_text(json.dumps(run, indent=2, ensure_ascii=False) + "\n")
    errors = sum(1 for d in docs.values() if d["error"])
    print(f"\n{len(docs)} document(s), {errors} error(s), cost ${run['total_cost_usd']:.4f}, "
          f"wall {wall:.1f}s -> {out.relative_to(ROOT)}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
