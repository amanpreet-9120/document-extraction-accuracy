"""Check the generated batch (batch/) without any model.

Prints PASS or FAIL per check and exits non-zero if any check fails.
"""
import json
import re
import sys
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BATCH = ROOT / "batch"
SEGMENTS = ("clean", "noisy", "foreign", "sparse")
FIELDS = {
    "invoice_number", "supplier_name", "invoice_date", "due_date", "po_number",
    "currency", "line_items", "subtotal", "tax", "total", "payment_terms",
    "calculated_total", "conflict_detected",
}
LINE_FIELDS = {"description", "quantity", "unit_price", "amount"}
# characters a scanner confuses, as unordered pairs (case-folded)
CONFUSABLE = {frozenset(p) for p in [("0", "o"), ("1", "l"), ("1", "i"), ("l", "i"), ("5", "s"), ("8", "b")]}

results = []


def report(name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  -- {detail}" if detail else ""))


def d(x):
    return None if x is None else Decimal(str(x))


def cents(x):
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def true_sum(k):
    return cents(sum((d(l["amount"]) for l in k["line_items"]), Decimal(0)) + (d(k["tax"]) or 0))


def iso_ok(s):
    try:
        return date.fromisoformat(s).isoformat() == s
    except (TypeError, ValueError):
        return False


def money_forms(x):
    x = cents(d(x))
    us = f"{x:,.2f}"
    eu = us.replace(",", "X").replace(".", ",").replace("X", ".")
    return {us, eu}


def is_ambiguous(true, printed):
    """True when every differing character is a scanner confusion and at least one of them sits in a
    group that mixes letters and digits, so context cannot say which reading is right."""
    if len(true) != len(printed) or true == printed:
        return False
    diffs = [i for i, (a, b) in enumerate(zip(true, printed)) if a != b]
    if any(frozenset((true[i].lower(), printed[i].lower())) not in CONFUSABLE for i in diffs):
        return False
    for i in diffs:
        start = max(true.rfind("-", 0, i), true.rfind("/", 0, i)) + 1
        end = min([j for j in (true.find("-", i), true.find("/", i)) if j != -1] or [len(true)])
        rest = true[start:i] + true[i + 1:end]
        if any(c.isalpha() for c in rest) and any(c.isdigit() for c in rest):
            return True
    return False


def main():
    docs = sorted((BATCH / "docs").glob("b_*.txt"))
    keys = sorted((BATCH / "expected").glob("b_*.json"))
    segments = json.loads((BATCH / "segments.json").read_text())
    names = [f"b_{i:03d}" for i in range(1, 41)]

    report("40 documents", [p.stem for p in docs] == names, f"found {len(docs)}")
    report("40 keys", [p.stem for p in keys] == names, f"found {len(keys)}")
    counts = {s: sum(1 for v in segments.values() if v == s) for s in SEGMENTS}
    report("segments.json covers all 40 files, 10 per segment",
           set(segments) == {f"{n}.txt" for n in names} and all(c == 10 for c in counts.values()), str(counts))

    K = {p.stem: json.loads(p.read_text()) for p in keys}
    T = {p.stem: p.read_text(encoding="utf-8") for p in docs}
    seg = {Path(f).stem: s for f, s in segments.items()}

    bad = [n for n, k in K.items()
           if set(k) != FIELDS or not k["line_items"] or any(set(l) != LINE_FIELDS for l in k["line_items"])]
    report("every key has all fields (and line items have all line fields)", not bad, ", ".join(bad))

    bad = []
    for n, k in K.items():
        if k["conflict_detected"]:
            continue
        lines_ok = all(d(l["quantity"]) is None or cents(d(l["quantity"]) * d(l["unit_price"])) == cents(d(l["amount"]))
                       for l in k["line_items"])
        sub_ok = k["subtotal"] is None or cents(d(k["subtotal"])) == cents(sum(d(l["amount"]) for l in k["line_items"]))
        if not (true_sum(k) == cents(d(k["total"])) == cents(d(k["calculated_total"])) and lines_ok and sub_ok):
            bad.append(n)
    report("non-conflict keys: lines + tax = total = calculated_total to the cent", not bad, ", ".join(bad))

    conflicts = sorted(n for n, k in K.items() if k["conflict_detected"])
    bad = [n for n in conflicts
           if cents(d(K[n]["total"])) == cents(d(K[n]["calculated_total"]))
           or cents(d(K[n]["calculated_total"])) != true_sum(K[n])]
    report("conflict keys: total differs from calculated_total (= lines + tax)", not bad, ", ".join(bad))
    per_seg = sorted(seg[n] for n in conflicts)
    report("exactly 4 conflicts, one per segment", per_seg == sorted(SEGMENTS),
           ", ".join(f"{n} ({seg[n]})" for n in conflicts))

    bad = [n for n, k in K.items()
           if not iso_ok(k["invoice_date"]) or (k["due_date"] is not None and
                                                (not iso_ok(k["due_date"]) or k["due_date"] < k["invoice_date"]))]
    report("dates are valid ISO dates (due on/after invoice date)", not bad, ", ".join(bad))

    nums = [k["invoice_number"] for k in K.values()]
    dupes = sorted({x for x in nums if nums.count(x) > 1})
    report("no two documents share an invoice number", not dupes, ", ".join(dupes))

    cur = [K[n]["currency"] for n in K if seg[n] == "foreign"]
    report("foreign segment has >= 3 EUR and >= 3 GBP", cur.count("EUR") >= 3 and cur.count("GBP") >= 3,
           f"EUR {cur.count('EUR')}, GBP {cur.count('GBP')}")

    taxes = [K[n]["tax"] for n in K if seg[n] == "sparse"]
    zero, null = sum(1 for t in taxes if t is not None and d(t) == 0), taxes.count(None)
    report("sparse segment has >= 2 keys with tax 0 and >= 2 with tax null", zero >= 2 and null >= 2,
           f"tax 0: {zero}, tax null: {null}")

    amb, bad = [], []
    for n in sorted(K):
        if seg[n] != "noisy":
            continue
        m = re.search(r"Invoice Number:\s*(\S+)", T[n])
        printed, true = (m.group(1) if m else None), K[n]["invoice_number"]
        if printed is None or printed == true:
            bad.append(n)
        elif is_ambiguous(true, printed):
            amb.append(f"{n} {printed}->{true}")
    report("noisy segment has >= 3 genuinely ambiguous invoice numbers", len(amb) >= 3 and not bad,
           f"{len(amb)}: " + "; ".join(amb) + (f"; no damaged number found in {bad}" if bad else ""))

    # cross-check: each key's stated total is printed in its document; non-noisy numbers appear verbatim
    bad = [n for n, k in K.items() if not any(f in T[n] for f in money_forms(k["total"]))]
    bad += [n for n, k in K.items() if seg[n] != "noisy" and k["invoice_number"] not in T[n]]
    report("stated total (and invoice number, outside noisy) appear in each document", not bad, ", ".join(bad))

    failed = results.count(False)
    print(f"\n{len(results) - failed}/{len(results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
