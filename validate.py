"""Code-only checks on one invoice extraction. No model calls.

validate(extraction) returns:
    passed                  True when no check failed
    failures                list of human-readable failed checks
    code_calculated_total   sum of line amounts + tax (null tax as 0), to the cent
    code_conflict           stated total != code_calculated_total, or a line where
                            quantity x unit_price != amount
    model_conflict          the model's conflict_detected
    agree                   code_conflict == model_conflict

Usage as a script: python3 validate.py runs/<stamp>/doc_11.txt.json [...]
"""
import json
import sys
from datetime import date
from decimal import ROUND_HALF_UP, Decimal


def _d(x):
    return None if x is None else Decimal(str(x))


def _cents(x):
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _iso(value, field, failures):
    if value is None:
        return None
    try:
        if len(value) != 10:
            raise ValueError
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        failures.append(f"{field} {value!r} is not a valid ISO date (YYYY-MM-DD)")
        return None


def validate(ex: dict) -> dict:
    failures = []
    lines = ex.get("line_items") or []
    subtotal, tax, total = _d(ex.get("subtotal")), _d(ex.get("tax")), _d(ex.get("total"))

    # Required values
    for field in ("invoice_number", "supplier_name"):
        if not (ex.get(field) or "").strip():
            failures.append(f"{field} is missing")
    if total is None:
        failures.append("total is missing")

    # Line arithmetic
    line_mismatch = False
    for i, line in enumerate(lines, 1):
        q, p, a = _d(line.get("quantity")), _d(line.get("unit_price")), _d(line.get("amount"))
        if a is None:
            failures.append(f"line {i}: amount is missing")
            continue
        if q is not None and p is not None and _cents(q * p) != _cents(a):
            line_mismatch = True
            failures.append(f"line {i}: {q} x {p} = {_cents(q * p)}, but amount is {a}")

    line_sum = sum((_d(l.get("amount")) or Decimal(0) for l in lines), Decimal(0))
    if subtotal is not None and _cents(line_sum) != _cents(subtotal):
        failures.append(f"line amounts sum to {_cents(line_sum)}, but subtotal is {subtotal}")
    if subtotal is not None and total is not None and _cents(subtotal + (tax or 0)) != _cents(total):
        failures.append(f"subtotal {subtotal} + tax {tax or 0} = {_cents(subtotal + (tax or 0))}, but total is {total}")

    # Dates
    inv_date = _iso(ex.get("invoice_date"), "invoice_date", failures)
    due_date = _iso(ex.get("due_date"), "due_date", failures)
    if inv_date and due_date and due_date < inv_date:
        failures.append(f"due_date {due_date} is before invoice_date {inv_date}")

    # Independent conflict computation
    calc = _cents(line_sum + (tax or 0))
    code_conflict = line_mismatch or total is None or _cents(total) != calc
    model_conflict = ex.get("conflict_detected")

    return {
        "passed": not failures,
        "failures": failures,
        "code_calculated_total": float(calc),
        "code_conflict": code_conflict,
        "model_conflict": model_conflict,
        "agree": code_conflict == model_conflict,
    }


if __name__ == "__main__":
    for path in sys.argv[1:]:
        record = json.load(open(path))
        ex = record.get("extraction", record)
        print(path, json.dumps(validate(ex), indent=2) if ex else "(no extraction)")
