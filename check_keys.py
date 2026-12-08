"""Verify that every expected invoice extraction is internally consistent.

Checks per invoice:
  * all required fields are present (and no extras)
  * each line: quantity * unit_price == amount (when both are stated)
  * sum of line amounts == subtotal (or == total when subtotal is null)
  * subtotal + tax == total (tax null is treated as 0)
"""
import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXPECTED = ROOT / "expected"
FIELDS = {
    "invoice_number", "supplier_name", "invoice_date", "due_date", "po_number",
    "currency", "line_items", "subtotal", "tax", "total", "payment_terms",
}
LINE_FIELDS = {"description", "quantity", "unit_price", "amount"}


def d(x):
    return None if x is None else Decimal(str(x))


def check(name, inv):
    problems = []
    if set(inv) != FIELDS:
        problems.append(f"fields mismatch: missing {FIELDS - set(inv)}, extra {set(inv) - FIELDS}")
        return problems
    for i, line in enumerate(inv["line_items"], 1):
        if set(line) != LINE_FIELDS:
            problems.append(f"line {i}: fields mismatch")
            continue
        q, p, a = d(line["quantity"]), d(line["unit_price"]), d(line["amount"])
        if q is not None and p is not None and (q * p).quantize(Decimal("0.01")) != a:
            problems.append(f"line {i}: {q} x {p} = {q * p}, but amount is {a}")
    line_sum = sum((d(l["amount"]) for l in inv["line_items"]), Decimal("0"))
    subtotal, tax, total = d(inv["subtotal"]), d(inv["tax"]), d(inv["total"])
    if subtotal is not None:
        if line_sum != subtotal:
            problems.append(f"lines sum to {line_sum}, subtotal is {subtotal}")
        if subtotal + (tax or 0) != total:
            problems.append(f"subtotal {subtotal} + tax {tax or 0} = {subtotal + (tax or 0)}, total is {total}")
    else:
        if line_sum + (tax or 0) != total:
            problems.append(f"no subtotal: lines {line_sum} + tax {tax or 0} != total {total}")
    return problems


def main():
    index = json.loads((EXPECTED / "index.json").read_text())
    invoices = [f for f, t in index.items() if t == "invoice"]
    failures = 0
    for doc in sorted(invoices):
        path = EXPECTED / (Path(doc).stem + ".json")
        if not path.exists():
            print(f"FAIL {doc}: missing {path.name}")
            failures += 1
            continue
        inv = json.loads(path.read_text())
        problems = check(doc, inv)
        note = "" if inv["subtotal"] is not None else " (no subtotal; lines checked against total)"
        if problems:
            failures += 1
            print(f"FAIL {doc}:")
            for p in problems:
                print(f"     - {p}")
        else:
            print(f"OK   {doc}: {len(inv['line_items'])} line(s), "
                  f"subtotal={inv['subtotal']} tax={inv['tax']} total={inv['total']} {inv['currency']}{note}")
    print(f"\n{len(invoices) - failures}/{len(invoices)} invoices add up.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
