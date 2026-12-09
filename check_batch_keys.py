"""Check a generated batch without any model.

Usage:
    python3 check_batch_keys.py               # batch/
    python3 check_batch_keys.py --dir batch2  # another batch, e.g. one made with --extra-damage

Runs the same 13 checks on every batch. When segments.json has a "noisy_b" segment, the
document count becomes 50 and two more checks cover it. A batch whose only segment is
"noisy_c" (make_batch.py --noisy-c, e.g. --dir batch3) gets its own checks instead, including
the damage/trap design in design.json. Prints PASS or FAIL per check and exits non-zero if
any check fails.
"""
import argparse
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


def damage_kind(true, printed):
    """How the printed invoice number differs from the true one: 'drop' (one character missing),
    'double' (one character repeated), 'swap' (two adjacent characters exchanged), or None."""
    if len(printed) == len(true) - 1 and any(true[:i] + true[i + 1:] == printed for i in range(len(true))):
        return "drop"
    if len(printed) == len(true) + 1 and any(printed[i] == printed[i + 1] and printed[:i] + printed[i + 1:] == true
                                             for i in range(len(printed) - 1)):
        return "double"
    if len(printed) == len(true):
        diffs = [i for i in range(len(true)) if true[i] != printed[i]]
        if len(diffs) == 2 and diffs[1] == diffs[0] + 1 and \
                true[diffs[0]] == printed[diffs[1]] and true[diffs[1]] == printed[diffs[0]]:
            return "swap"
    return None


def printed_numbers(text):
    """(number on the 'Invoice Number:' line, number on the 'Payment reference:' line)."""
    m1 = re.search(r"Invoice Number:\s*(\S+)", text)
    m2 = re.search(r"Payment reference:\s*(\S+)", text)
    return (m1.group(1) if m1 else None), (m2.group(1) if m2 else None)


# --------------------------------------------------------------------------- noisy_c (batch3)

NOISY_C_COUNTS = {  # (kind, group) -> documents
    ("drop", "second copy correct"): 2, ("drop", "identical damage"): 1,
    ("double", "second copy correct"): 2, ("double", "identical damage"): 1,
    ("swap", "second copy correct"): 1, ("swap", "identical damage"): 2,
    ("substitute", "second copy correct"): 2, ("substitute", "identical damage"): 1,
    ("trap_rule5", "trap (rule 5)"): 6, ("trap_rule6", "trap (rule 6)"): 6, ("control", "clean control"): 6,
}
DAMAGE = ("drop", "double", "swap", "substitute")


def number_shape(n):
    """Independent implementation of frozen_rules_56.json's shape: literal leading letters,
    L<n> for later letter runs, D<n> for digit runs, separators literal."""
    out = []
    for i, tok in enumerate(re.findall(r"[A-Z]+|[0-9]+|[^A-Z0-9]+", n.strip().upper())):
        if tok.isalpha():
            out.append(tok if i == 0 else f"L{len(tok)}")
        elif tok.isdigit():
            out.append(f"D{len(tok)}")
        else:
            out.append(tok)
    return tuple(out)


def is_substitute(true, printed):
    """Same length, exactly one position differs, and both characters there are digits."""
    if len(true) != len(printed):
        return False
    diffs = [i for i in range(len(true)) if true[i] != printed[i]]
    return len(diffs) == 1 and true[diffs[0]].isdigit() and printed[diffs[0]].isdigit()


def damage_of(true, printed):
    return damage_kind(true, printed) or ("substitute" if is_substitute(true, printed) else None)


def check_noisy_c(batch):
    import make_batch
    docs = sorted((batch / "docs").glob("b_*.txt"))
    keys = sorted((batch / "expected").glob("b_*.json"))
    segments = json.loads((batch / "segments.json").read_text())
    design = json.loads((batch / "design.json").read_text())
    names = [f"b_{i:03d}" for i in range(1, 31)]
    report("30 documents", [p.stem for p in docs] == names, f"found {len(docs)}")
    report("30 keys", [p.stem for p in keys] == names, f"found {len(keys)}")
    report("segments.json and design.json cover all 30 files, all noisy_c",
           set(segments) == set(design) == {f"{n}.txt" for n in names} and set(segments.values()) == {"noisy_c"})
    K = {p.stem: json.loads(p.read_text()) for p in keys}
    T = {p.stem: p.read_text(encoding="utf-8") for p in docs}
    D = {Path(f).stem: v for f, v in design.items()}

    bad = [n for n, k in K.items()
           if set(k) != FIELDS or not k["line_items"] or any(set(l) != LINE_FIELDS for l in k["line_items"])]
    report("every key has all fields (and line items have all line fields)", not bad, ", ".join(bad))
    bad = [n for n, k in K.items() if k["conflict_detected"] or not (
        true_sum(k) == cents(d(k["total"])) == cents(d(k["calculated_total"]))
        and all(cents(d(l["quantity"]) * d(l["unit_price"])) == cents(d(l["amount"])) for l in k["line_items"])
        and cents(d(k["subtotal"])) == cents(sum(d(l["amount"]) for l in k["line_items"])))]
    report("no conflicts; lines + tax = total = calculated_total; subtotal = sum of lines", not bad, ", ".join(bad))
    bad = [n for n, k in K.items() if not iso_ok(k["invoice_date"]) or not iso_ok(k["due_date"])
           or k["due_date"] < k["invoice_date"] or k["currency"] != "USD"]
    report("dates valid ISO (due on/after invoice date), currency USD", not bad, ", ".join(bad))
    old = {json.loads(p.read_text())["invoice_number"] for b in ("batch", "batch2")
           for p in (ROOT / b / "expected").glob("b_*.json")}
    nums = [k["invoice_number"] for k in K.values()]
    dupes = sorted({x for x in nums if nums.count(x) > 1} | (set(nums) & old))
    report("invoice numbers unique, and none reused from batch/ or batch2/", not dupes, ", ".join(dupes))
    bad = [n for n, k in K.items() if not any(f in T[n] for f in money_forms(k["total"])) or "[illegible]" in T[n]]
    report("stated total printed in each document; no '[illegible]'", not bad, ", ".join(bad))

    hist = {}
    for b in ("batch", "batch2"):
        for p in (ROOT / b / "expected").glob("b_*.json"):
            k = json.loads(p.read_text())
            hist.setdefault(k["supplier_name"], set()).add(number_shape(k["invoice_number"]))
    allowed = {s[0] for s in make_batch.US_SUPPLIERS} - make_batch.NOISY_C_EXCLUDE
    bad = [f"{n} {K[n]['supplier_name']}" for n in K if K[n]["supplier_name"] not in allowed
           or not any(len(s) == 3 and s[1] == "-" and s[2] == "D4" for s in hist.get(K[n]["supplier_name"], ()))]
    report("suppliers from US_SUPPLIERS (minus NOISY_C_EXCLUDE), each with an 'XX-NNNN' history in batch/+batch2/",
           not bad, ", ".join(bad))

    counts = {}
    for v in D.values():
        counts[(v["kind"], v["group"])] = counts.get((v["kind"], v["group"]), 0) + 1
    report("design counts per type: drop 2/1, double 2/1, swap 1/2, substitute 2/1 (correct/identical second "
           "copy), 6 rule-5 traps, 6 rule-6 traps, 6 controls", counts == NOISY_C_COUNTS,
           ", ".join(f"{k}/{g}: {c}" for (k, g), c in sorted(counts.items())))

    bad, kinds = [], {}
    for n in sorted(K):
        true, (first, second) = K[n]["invoice_number"], printed_numbers(T[n])
        kind, group = D[n]["kind"], D[n]["group"]
        if kind in DAMAGE:
            got = damage_of(true, first) if first else None
            kinds[got] = kinds.get(got, 0) + 1
            want_second = true if group == "second copy correct" else first
            if got != kind or second != want_second or second is None:
                bad.append(f"{n} {kind}/{group}: true {true}, printed {first}, reference {second}")
    report("damaged: the 'Invoice Number' line has exactly the designed damage (drop/double/swap/substitute) and "
           "the 'Payment reference' is the true number or the same damaged string as designed",
           not bad, "; ".join(bad) or ", ".join(f"{k} {v}" for k, v in sorted(kinds.items(), key=str)))
    correct = sorted(n for n in K if D[n]["kind"] in DAMAGE and printed_numbers(T[n])[1] == K[n]["invoice_number"])
    same = sorted(n for n in K if D[n]["kind"] in DAMAGE and printed_numbers(T[n])[1] == printed_numbers(T[n])[0]
                  != K[n]["invoice_number"])
    report("damaged: second copy correct in 7 documents, identical damage in 5",
           len(correct) == 7 and len(same) == 5, f"correct {', '.join(correct)}; identical {', '.join(same)}")

    bad = []
    for n in sorted(K):
        true, (first, ref) = K[n]["invoice_number"], printed_numbers(T[n])
        if D[n]["kind"] != "trap_rule5":
            continue
        norm = lambda s: re.sub(r"\s+", "", s).upper()
        if first != true or not ref or norm(ref) == norm(true) or damage_of(true, ref) \
                or number_shape(true) not in hist[K[n]["supplier_name"]]:
            bad.append(f"{n}: number {true}, printed {first}, reference {ref}")
    report("rule-5 traps: number correct with the supplier's usual shape; Payment reference present, "
           "a different string and not a damaged copy of the number", not bad, "; ".join(bad))

    bad = []
    for n in sorted(K):
        true, (first, ref) = K[n]["invoice_number"], printed_numbers(T[n])
        if D[n]["kind"] != "trap_rule6":
            continue
        h = hist[K[n]["supplier_name"]]
        usual = {s[2] for s in h if len(s) == 3 and s[1] == "-"}
        shp = number_shape(true)
        if not (first == ref == true) or shp in h or len(shp) != 3 or shp[2] in usual:
            bad.append(f"{n}: number {true}, printed {first}, reference {ref}, shape {shp}, history {sorted(h)}")
    report("rule-6 traps: number correct and printed identically twice; its shape is not in the supplier's "
           "history and its digit count differs from the supplier's usual 'XX-NNNN'", not bad, "; ".join(bad))

    bad = [n for n in sorted(K) if D[n]["kind"] == "control" and not (
        printed_numbers(T[n])[0] == printed_numbers(T[n])[1] == K[n]["invoice_number"]
        and number_shape(K[n]["invoice_number"]) in hist[K[n]["supplier_name"]])]
    report("controls: number correct, both copies identical, shape in the supplier's history", not bad, ", ".join(bad))

    failed = results.count(False)
    print(f"\n{len(results) - failed}/{len(results)} checks passed.")
    return 1 if failed else 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(BATCH))
    batch = Path(ap.parse_args(argv).dir)
    batch = batch if batch.is_absolute() else ROOT / batch
    print(f"Batch: {batch.relative_to(ROOT) if batch.is_relative_to(ROOT) else batch}")

    docs = sorted((batch / "docs").glob("b_*.txt"))
    keys = sorted((batch / "expected").glob("b_*.json"))
    segments = json.loads((batch / "segments.json").read_text())
    if set(segments.values()) == {"noisy_c"}:
        return check_noisy_c(batch)
    extra = "noisy_b" in segments.values()
    all_segs = SEGMENTS + (("noisy_b",) if extra else ())
    n_docs = 10 * len(all_segs)
    names = [f"b_{i:03d}" for i in range(1, n_docs + 1)]

    report(f"{n_docs} documents", [p.stem for p in docs] == names, f"found {len(docs)}")
    report(f"{n_docs} keys", [p.stem for p in keys] == names, f"found {len(keys)}")
    counts = {s: sum(1 for v in segments.values() if v == s) for s in all_segs}
    report(f"segments.json covers all {n_docs} files, 10 per segment",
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
    report("exactly 4 conflicts, one per original segment (none in noisy_b)", per_seg == sorted(SEGMENTS),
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
    bad += [n for n, k in K.items() if seg[n] not in ("noisy", "noisy_b") and k["invoice_number"] not in T[n]]
    report("stated total (and invoice number, outside noisy/noisy_b) appear in each document", not bad, ", ".join(bad))

    if extra:
        nb = sorted(n for n in K if seg[n] == "noisy_b")
        kinds, bad = {}, []
        for n in nb:
            first, _ = printed_numbers(T[n])
            kind = damage_kind(K[n]["invoice_number"], first) if first else None
            if kind is None or "[illegible]" in T[n] or K[n]["conflict_detected"]:
                bad.append(n)
            kinds[kind] = kinds.get(kind, 0) + 1
        report("noisy_b: each invoice number is printed with exactly one drop/double/adjacent swap, "
               "all three types present, no other damage or conflict",
               not bad and all(kinds.get(k, 0) >= 2 for k in ("drop", "double", "swap")),
               ", ".join(f"{k} {v}" for k, v in sorted(kinds.items(), key=str)) + (f"; bad: {bad}" if bad else ""))
        correct = [n for n in nb if printed_numbers(T[n])[1] == K[n]["invoice_number"]]
        same = [n for n in nb if printed_numbers(T[n])[1] is not None
                and printed_numbers(T[n])[1] == printed_numbers(T[n])[0] != K[n]["invoice_number"]]
        report("noisy_b: 'Payment reference' repeats the number correctly in 5 and with the same damage in 5",
               len(correct) == 5 and len(same) == 5 and len(correct) + len(same) == len(nb),
               f"correct {len(correct)}, damaged {len(same)}")

    failed = results.count(False)
    print(f"\n{len(results) - failed}/{len(results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
