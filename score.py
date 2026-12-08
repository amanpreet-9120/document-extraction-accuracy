"""Score an extract.py run against expected/. Never calls the model.

Usage:
    python3 score.py               # latest folder in runs/
    python3 score.py runs/<stamp>  # a specific run

Table marks: ok = pass, FAB = fabrication (expected null, extraction has a value),
MISS = expected value present but extraction is null or wrong.
"""
import json
import re
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXPECTED = ROOT / "expected"
RUNS = ROOT / "runs"

STRING_FIELDS = ["invoice_number", "supplier_name", "po_number", "currency", "invoice_date", "due_date"]
NUMBER_FIELDS = ["subtotal", "tax", "total", "calculated_total"]
BOOL_FIELDS = ["conflict_detected"]
FIELDS = [
    "invoice_number", "supplier_name", "invoice_date", "due_date", "po_number", "currency",
    "line_items", "subtotal", "tax", "total", "payment_terms",
    "calculated_total", "conflict_detected",
]
SHORT = {
    "invoice_number": "inv#", "supplier_name": "supplier", "invoice_date": "date",
    "due_date": "due", "po_number": "po", "currency": "cur", "line_items": "lines",
    "subtotal": "subtot", "tax": "tax", "total": "total", "payment_terms": "terms",
    "calculated_total": "calc", "conflict_detected": "confl",
}


def cents(x):
    return None if x is None else Decimal(str(x)).quantize(Decimal("0.01"))


def norm_str(s):
    return s.strip().lower()


def norm_terms(s):
    s = re.sub(r"[^\w\s]", "", s.lower())
    return " ".join(s.split())


def values_equal(field, exp, got):
    """Both values are non-null here."""
    if field in STRING_FIELDS:
        return norm_str(str(exp)) == norm_str(str(got))
    if field in NUMBER_FIELDS:
        return cents(exp) == cents(got)
    if field in BOOL_FIELDS:
        return exp is got
    if field == "payment_terms":
        e, g = norm_terms(exp), norm_terms(got)
        return e in g or g in e
    raise ValueError(field)


def compare_lines(exp_lines, got_lines):
    """Return 'ok', 'FAB' or 'MISS'. Lines are matched by amount; quantity and
    unit_price must then be equal (null only matches null). Description is ignored."""
    got_lines = list(got_lines or [])
    if len(exp_lines) != len(got_lines):
        return "MISS"
    fabricated = False
    for e in exp_lines:
        match = next((g for g in got_lines if cents(g.get("amount")) == cents(e["amount"])), None)
        if match is None:
            return "MISS"
        got_lines.remove(match)
        for k in ("quantity", "unit_price"):
            ev, gv = e[k], match.get(k)
            if ev is None and gv is not None:
                fabricated = True
            elif ev is not None and (gv is None or cents(ev) != cents(gv)):
                return "MISS"
    return "FAB" if fabricated else "ok"


def compare_field(field, exp, got):
    if field == "line_items":
        return compare_lines(exp, got)
    if exp is None:
        return "ok" if got is None else "FAB"
    if got is None or not values_equal(field, exp, got):
        return "MISS"
    return "ok"


def latest_run():
    runs = sorted(p for p in RUNS.iterdir() if p.is_dir()) if RUNS.exists() else []
    if not runs:
        raise SystemExit("no runs found in runs/")
    return runs[-1]


def main(argv):
    run = Path(argv[0]) if argv else latest_run()
    if not run.is_dir():
        raise SystemExit(f"not a folder: {run}")
    index = json.loads((EXPECTED / "index.json").read_text())

    print(f"Run: {run.relative_to(ROOT) if run.is_relative_to(ROOT) else run}\n")

    # --- classification -------------------------------------------------
    results, total_cost, correct = {}, 0.0, 0
    print("CLASSIFICATION")
    for doc, exp_type in sorted(index.items()):
        f = run / f"{doc}.json"
        if f.exists():
            results[doc] = json.loads(f.read_text())
            total_cost += float(results[doc].get("cost_usd") or 0)
            got_type = results[doc]["doc_type"]
        else:
            got_type = "(no result)"
        ok = got_type == exp_type
        correct += ok
        print(f"  {doc:<12} expected {exp_type:<14} got {got_type:<14} {'ok' if ok else 'WRONG'}")
    print(f"  accuracy: {correct}/{len(index)} ({100 * correct / len(index):.0f}%)\n")

    # --- invoice fields -------------------------------------------------
    invoices = sorted(d for d, t in index.items() if t == "invoice")
    marks = {}
    for doc in invoices:
        exp = json.loads((EXPECTED / f"{Path(doc).stem}.json").read_text())
        got = (results.get(doc) or {}).get("extraction") or {}
        if not got:
            # No extraction at all: every stated value is missed, nulls trivially hold.
            marks[doc] = {f: ("ok" if exp[f] is None else "MISS") for f in FIELDS}
            marks[doc]["line_items"] = "MISS"
        else:
            marks[doc] = {f: compare_field(f, exp[f], got.get(f)) for f in FIELDS}

    print("FIELDS PER INVOICE  (ok = pass, FAB = fabrication, MISS = missed or wrong)")
    widths = {f: max(len(SHORT[f]), 4) for f in FIELDS}
    header = f"  {'document':<12} " + " ".join(f"{SHORT[f]:<{widths[f]}}" for f in FIELDS)
    print(header)
    print("  " + "-" * (len(header) - 2))
    for doc in invoices:
        print(f"  {doc:<12} " + " ".join(f"{marks[doc][f]:<{widths[f]}}" for f in FIELDS))
    print()

    print("ACCURACY PER FIELD")
    all_ok = 0
    for f in FIELDS:
        n = sum(marks[d][f] == "ok" for d in invoices)
        all_ok += n
        print(f"  {f:<16} {n}/{len(invoices)}  {100 * n / len(invoices):5.1f}%")
    cells = len(FIELDS) * len(invoices)
    print(f"  {'overall':<16} {all_ok}/{cells}  {100 * all_ok / cells:5.1f}%")
    perfect = sum(all(m == "ok" for m in marks[d].values()) for d in invoices)
    print(f"  invoices fully correct: {perfect}/{len(invoices)}\n")

    fabs = [(d, f) for d in invoices for f in FIELDS if marks[d][f] == "FAB"]
    misses = [(d, f) for d in invoices for f in FIELDS if marks[d][f] == "MISS"]
    print(f"FABRICATIONS: {len(fabs)}")
    for d, f in fabs:
        print(f"  {d}  {f}")
    print(f"MISSES: {len(misses)}")
    for d, f in misses:
        print(f"  {d}  {f}")

    # --- conflicts --------------------------------------------------------
    print("\nCONFLICTS")
    keys = {d: json.loads((EXPECTED / f"{Path(d).stem}.json").read_text()) for d in invoices}
    real = [d for d in invoices if keys[d]["conflict_detected"] is True]
    exts = {d: (results.get(d) or {}).get("extraction") or {} for d in invoices}
    found = [d for d in real if exts[d].get("conflict_detected") is True]
    false_alarms = [d for d in invoices if not keys[d]["conflict_detected"] and exts[d].get("conflict_detected") is True]
    print(f"  found by the model: {len(found)}/{len(real)}  ({', '.join(found) or '-'})")
    missed = [d for d in real if d not in found]
    if missed:
        print(f"  missed by the model: {', '.join(missed)}")
    print(f"  model false alarms: {len(false_alarms)}  ({', '.join(false_alarms) or '-'})")
    vals = {d: (results.get(d) or {}).get("validation") for d in invoices}
    with_val = [d for d in invoices if vals[d]]
    agree = [d for d in with_val if vals[d]["agree"]]
    disagree = [d for d in with_val if not vals[d]["agree"]]
    print(f"  code check and model agree: {len(agree)}/{len(with_val)}"
          + (f"  (disagree: {', '.join(disagree)})" if disagree else ""))
    code_extra = [d for d in with_val if vals[d]["code_conflict"] and not keys[d]["conflict_detected"]]
    print(f"  code check flagged, not a conflict in the keys: {len(code_extra)}  ({', '.join(code_extra) or '-'})")
    failed_val = [d for d in with_val if not vals[d]["passed"]]
    print(f"  validation failed: {len(failed_val)}/{len(with_val)}")
    for d in failed_val:
        for f in vals[d]["failures"]:
            print(f"    {d}  {f}")
    if len(with_val) < len(invoices):
        print(f"  (no validation block for: {', '.join(d for d in invoices if not vals[d])})")

    stray = [d for d, t in index.items() if t != "invoice" and (results.get(d) or {}).get("extraction")]
    if stray:
        print(f"\nNon-invoices that were extracted anyway: {', '.join(sorted(stray))}")

    print(f"\nTOTAL COST: ${total_cost:.4f} across {len(results)} result file(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
