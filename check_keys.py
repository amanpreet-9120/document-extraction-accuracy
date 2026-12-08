"""Verify the expected invoice keys in expected/.

Per invoice key:
  * exactly the required fields are present (11 extraction fields + 2 derived)
  * line amounts sum to the subtotal (when the document states one)
  * calculated_total and conflict_detected are recomputed independently and
    must equal the stored values:
      calculated_total  = sum of line amounts + tax (null tax as 0), rounded to cents
      conflict_detected = stated total != calculated_total, or any line where
                          quantity x unit_price != amount
Across all keys:
  * exactly doc_11 and doc_12 are flagged as conflicts (the deliberate mistakes)
"""
import json
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXPECTED = ROOT / "expected"
FIELDS = {
    "invoice_number", "supplier_name", "invoice_date", "due_date", "po_number",
    "currency", "line_items", "subtotal", "tax", "total", "payment_terms",
    "calculated_total", "conflict_detected",
}
LINE_FIELDS = {"description", "quantity", "unit_price", "amount"}
EXPECTED_CONFLICTS = {"doc_11.txt", "doc_12.txt"}


def d(x):
    return None if x is None else Decimal(str(x))


def cents(x):
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def recompute(inv):
    """Return (calculated_total, conflict_detected, reasons)."""
    line_sum = sum((d(l["amount"]) for l in inv["line_items"]), Decimal("0"))
    calc = cents(line_sum + (d(inv["tax"]) or 0))
    reasons = []
    total = d(inv["total"])
    if total is None or cents(total) != calc:
        reasons.append(f"stated total {total} != calculated {calc}")
    for i, l in enumerate(inv["line_items"], 1):
        q, p, a = d(l["quantity"]), d(l["unit_price"]), d(l["amount"])
        if q is not None and p is not None and cents(q * p) != cents(a):
            reasons.append(f"line {i}: {q} x {p} = {cents(q * p)}, printed {a}")
    return calc, bool(reasons), reasons


def check(inv):
    """Return (problems, conflict_detected, reasons). problems are key errors."""
    problems = []
    if set(inv) != FIELDS:
        return [f"fields mismatch: missing {sorted(FIELDS - set(inv))}, extra {sorted(set(inv) - FIELDS)}"], None, []
    for i, l in enumerate(inv["line_items"], 1):
        if set(l) != LINE_FIELDS:
            problems.append(f"line {i}: fields mismatch")
    if problems:
        return problems, None, []

    line_sum = sum((d(l["amount"]) for l in inv["line_items"]), Decimal("0"))
    if inv["subtotal"] is not None and cents(line_sum) != cents(d(inv["subtotal"])):
        problems.append(f"lines sum to {line_sum}, subtotal is {inv['subtotal']}")

    calc, conflict, reasons = recompute(inv)
    stored_calc = d(inv["calculated_total"])
    if stored_calc is None or cents(stored_calc) != calc:
        problems.append(f"stored calculated_total {inv['calculated_total']} != recomputed {calc}")
    if inv["conflict_detected"] is not conflict:
        problems.append(f"stored conflict_detected {inv['conflict_detected']} != recomputed {conflict}")
    return problems, conflict, reasons


def main():
    index = json.loads((EXPECTED / "index.json").read_text())
    invoices = sorted(f for f, t in index.items() if t == "invoice")
    failures, flagged = 0, set()
    for doc in invoices:
        path = EXPECTED / (Path(doc).stem + ".json")
        if not path.exists():
            print(f"FAIL {doc}: missing {path.name}")
            failures += 1
            continue
        inv = json.loads(path.read_text())
        problems, conflict, reasons = check(inv)
        if conflict:
            flagged.add(doc)
        if problems:
            failures += 1
            print(f"FAIL {doc}:")
            for p in problems:
                print(f"     - {p}")
            continue
        status = "CONFLICT" if conflict else "consistent"
        print(f"OK   {doc}: total={inv['total']} calculated_total={inv['calculated_total']} "
              f"{inv['currency']}  -> {status}")
        for r in reasons:
            print(f"         {r}")

    print(f"\n{len(invoices) - failures}/{len(invoices)} keys pass (fields, subtotal, stored derived fields).")
    if flagged == EXPECTED_CONFLICTS:
        print(f"Conflicts: exactly {', '.join(sorted(flagged))}, as intended.")
    else:
        failures += 1
        print(f"FAIL conflicts: flagged {sorted(flagged)}, expected {sorted(EXPECTED_CONFLICTS)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
