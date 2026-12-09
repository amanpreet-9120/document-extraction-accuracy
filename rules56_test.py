"""Test frozen rules 5 and 6 (frozen_rules_56.json) on the noisy_c batch. No model calls.

Usage:
    python3 rules56_test.py [RUN]     # default: newest runs/batch3/batch-*.json

Rules 5 and 6 are implemented from frozen_rules_56.json; the base (confidence < 70 + rule 3)
from frozen_rules.json. Error = extracted invoice_number wrong (score_batch's outcome), no
adjudication. Prints the report and saves it to runs/rules56-<timestamp>.txt.
"""
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import analyze_batch as ab
from score_batch import show

ROOT = Path(__file__).resolve().parent
BATCH = ROOT / "batch3"
RUNS = ROOT / "runs"
F56 = json.loads((ROOT / "frozen_rules_56.json").read_text())
F14 = json.loads((ROOT / "frozen_rules.json").read_text())
CONFUSABLE = set(F14["rules"]["3"]["confusable_chars"])
COMBOS = [(c["name"], c["threshold"], tuple(c["rules"])) for c in F56["evaluation"]["combinations"]]
KINDS = F56["evaluation"]["breakdowns"]["by damage type"]
GROUPS = F56["evaluation"]["breakdowns"]["by copy design"]

out_lines = []


def p(text=""):
    print(text)
    out_lines.append(text)


# --------------------------------------------------------------------------- frozen rules

def rule3(number):                      # frozen_rules.json rule 3
    return bool(number) and any(any(c.isalpha() for c in g) and any(c.isdigit() for c in g)
                                and any(c in CONFUSABLE for c in g) for g in re.split(r"[^A-Za-z0-9]+", number))


def payment_reference(text):            # rule 5 parse
    for line in text.splitlines():
        if "Payment reference:" in line:
            return line.split("Payment reference:", 1)[1].strip()
    return None


def norm5(s):                           # rule 5 normalise
    return re.sub(r"\s+", "", s.upper())


def rule5(extracted, text):
    ref = payment_reference(text)
    if not ref or not extracted or not norm5(ref) or not norm5(extracted):
        return False                    # reference absent / empty: no route
    return norm5(extracted) != norm5(ref)


def shape(number):                      # rule 6 shape
    out = []
    for i, tok in enumerate(re.findall(r"[A-Z]+|[0-9]+|[^A-Z0-9]+", (number or "").strip().upper())):
        out.append((tok if i == 0 else f"L{len(tok)}") if tok.isalpha() else f"D{len(tok)}" if tok.isdigit() else tok)
    return tuple(out)


def norm_supplier(s):
    return re.sub(r"[^0-9a-z]", "", (s or "").casefold())


def load_history():                     # rule 6 history: true numbers in batch/ and batch2/
    hist = {}
    for b in ("batch", "batch2"):
        for q in (ROOT / b / "expected").glob("b_*.json"):
            k = json.loads(q.read_text())
            hist.setdefault(norm_supplier(k["supplier_name"]), set()).add(shape(k["invoice_number"]))
    return hist


def rule6(extracted, supplier, hist):
    h = hist.get(norm_supplier(supplier))
    if not h:
        return False                    # no history: no route
    return shape(extracted) not in h


# --------------------------------------------------------------------------- evaluation

def routed(r, threshold, rules):
    if threshold is not None and r["conf"] is not None and r["conf"] < threshold:
        return True
    return r["field"] == "invoice_number" and any(r[f"r{k}"] for k in rules)


def evaluate(rows, threshold, rules, sel=None):
    inv = [r for r in rows if r["field"] == "invoice_number" and (sel is None or sel(r))]
    err = [r for r in inv if not r["strict"]]
    sent = [r for r in inv if routed(r, threshold, rules)]
    return {"docs": len(inv), "errors": len(err),
            "caught": [r for r in err if routed(r, threshold, rules)],
            "escaped": [r for r in err if not routed(r, threshold, rules)],
            "routed": len(sent), "fp": [r for r in sent if r["strict"]],
            "all_routed": sum(routed(r, threshold, rules) for r in rows if sel is None or sel(r))}


def newest_run():
    runs = sorted((RUNS / "batch3").glob("batch-*.json"))
    if not runs:
        raise SystemExit("no runs/batch3/batch-*.json")
    return runs[-1]


def git_time(path):
    return subprocess.run(["git", "log", "-1", "--format=%cd", "--date=format:%Y%m%d-%H%M%S", "--", path],
                          capture_output=True, text=True, cwd=ROOT).stdout.strip()


def main(argv):
    run_path = (Path(argv[0]) if argv else newest_run()).resolve()
    run = json.loads(run_path.read_text())
    keys = {q.name.replace(".json", ".txt"): json.loads(q.read_text())
            for q in sorted((BATCH / "expected").glob("b_*.json"))}
    segment = json.loads((BATCH / "segments.json").read_text())
    design = json.loads((BATCH / "design.json").read_text())
    texts = {q.name: q.read_text(encoding="utf-8") for q in sorted((BATCH / "docs").glob("b_*.txt"))}
    hist = load_history()

    rows = ab.build_rows(run, keys, segment, set())          # no adjudication
    got = {n: ((run["documents"][n].get("result") or {}).get(f) or {}).get("value")
           for n in keys for f in ("invoice_number",)}
    sup = {n: ((run["documents"][n].get("result") or {}).get("supplier_name") or {}).get("value") for n in keys}
    for r in rows:
        n = r["file"]
        r["kind"], r["group"] = design[n]["kind"], design[n]["group"]
        inv = r["field"] == "invoice_number"
        r["r3"] = inv and rule3(r["got"])
        r["r5"] = inv and rule5(r["got"], texts[n])
        r["r6"] = inv and rule6(r["got"], sup[n], hist)

    p("RULES 5 AND 6 ON THE FRESH noisy_c BATCH (batch3/)")
    p()
    p("PROVENANCE")
    t56 = git_time("frozen_rules_56.json")
    p(f"  frozen_rules_56.json committed {t56}; batch3/ committed {git_time('batch3')}; run {run_path.relative_to(ROOT)} "
      f"(stamp {run['stamp']}, cost ${run['total_cost_usd']:.4f})")
    p(f"  rules frozen before the batch existed and before the run: "
      f"{'yes' if t56 and t56 < git_time('batch3') and t56 < run['stamp'] else 'NO'}")
    inv_rows = [r for r in rows if r["field"] == "invoice_number"]
    exact_err = {r["file"] for r in inv_rows if r["got"] != r["expected"]}
    sb_err = {r["file"] for r in inv_rows if not r["strict"]}
    p(f"  invoice_number errors by exact string vs score_batch's outcome (strip + lowercase): "
      f"{len(exact_err)} vs {len(sb_err)} -> {'same documents' if exact_err == sb_err else 'DIFFERENT: ' + str(sorted(exact_err ^ sb_err))}")
    unmatched = sorted(n for n in keys if norm_supplier(sup[n]) not in hist)
    p(f"  extracted supplier names with no rule-6 history: {', '.join(unmatched) or 'none'}")
    p()

    p("PER DOCUMENT (invoice_number)")
    p(f"  {'file':<10}{'kind':<12}{'group':<21}{'true':<10}{'printed':<10}{'reference':<12}{'extracted':<11}"
      f"{'ok':<4}{'conf':>5}  r3 r5 r6")
    for r in inv_rows:
        n = r["file"]
        printed = re.search(r"Invoice Number:\s*(\S+)", texts[n]).group(1)
        p(f"  {n:<10}{r['kind']:<12}{r['group']:<21}{r['expected']:<10}{printed:<10}{str(payment_reference(texts[n])):<12}"
          f"{str(r['got']):<11}{'yes' if r['strict'] else 'NO':<4}{str(r['conf']):>5}  "
          f"{'y ' if r['r3'] else '- '} {'y ' if r['r5'] else '- '} {'y' if r['r6'] else '-'}")
    n_err = sum(not r["strict"] for r in inv_rows)
    p(f"  invoice_number errors: {n_err} of {len(inv_rows)} documents "
      f"(12 have a damaged printed number; the model's reading decides whether a damaged document is an error)")
    other = [r for r in rows if r["field"] != "invoice_number" and not r["strict"]]
    p(f"  other fields wrong (not part of this evaluation): {len(other)}"
      + (" (" + ", ".join(f"{r['file']} {r['field']}" for r in other) + ")" if other else ""))
    p()

    p(f"COMBINATIONS ({len(rows)} fields in all; error = invoice_number wrong)")
    p(f"  {'combination':<30}{'caught':>8}{'escaped':>9}{'inv routed':>12}{'false pos':>11}{'all fields routed':>20}")
    for name, t, rules in COMBOS:
        e = evaluate(rows, t, rules)
        caught = f"{len(e['caught'])}/{e['errors']}"
        all_sent = f"{e['all_routed']}/{len(rows)}"
        p(f"  {name:<30}{caught:>8}{len(e['escaped']):>9}{e['routed']:>12}{len(e['fp']):>11}{all_sent:>20}")
    p()
    for name, t, rules in COMBOS:
        e = evaluate(rows, t, rules)
        p(f"  {name}")
        p("    escaped errors: " + ("none" if not e["escaped"] else ""))
        for r in e["escaped"]:
            p(f"      {r['file']} {r['kind']}/{r['group']}: extracted {show(r['got'])}, expected {show(r['expected'])} "
              f"(conf {r['conf']})")
        p("    false positives: " + ("none" if not e["fp"] else ""))
        for r in e["fp"]:
            why = ", ".join(w for w, k in (("conf<70", t is not None and r["conf"] is not None and r["conf"] < t),
                                           ("r3", r["r3"] and 3 in rules), ("r5", r["r5"] and 5 in rules),
                                           ("r6", r["r6"] and 6 in rules)) if k)
            p(f"      {r['file']} {r['kind']}/{r['group']}: extracted {show(r['got'])} = expected {show(r['expected'])} "
              f"(routed by {why})")
    p()

    for title, attr, values in (("BY DAMAGE TYPE", "kind", KINDS), ("BY COPY DESIGN", "group", GROUPS)):
        p(f"{title} (caught/errors, false positives; per combination)")
        p(f"  {'':<22}{'docs':>5}{'errors':>7}" + "".join(f"{n[:22]:>24}" for n, _, _ in COMBOS))
        for v in values:
            sel = lambda r, v=v: r[attr] == v
            base = evaluate(rows, None, (), sel)
            cells = []
            for _, t, rules in COMBOS:
                e = evaluate(rows, t, rules, sel)
                cells.append(f"{len(e['caught'])}/{e['errors']} fp {len(e['fp'])}")
            p(f"  {v:<22}{base['docs']:>5}{base['errors']:>7}" + "".join(f"{c:>24}" for c in cells))
        p()

    p("WHAT CANNOT BE CAUGHT (reported, not fixed)")
    name, t, rules = COMBOS[-1]
    e = evaluate(rows, t, rules)
    if e["escaped"]:
        for r in e["escaped"]:
            p(f"  escaped under {name}: {r['file']} {r['kind']}/{r['group']}: extracted {show(r['got'])}, "
              f"expected {show(r['expected'])}, conf {r['conf']}")
    else:
        p(f"  no error escaped under {name} in this run")
    invisible = [r for r in inv_rows if r["group"] == "identical damage" and r["kind"] in ("swap", "substitute")]
    p(f"  identical swap / substitute documents ({len(invisible)}): "
      + ", ".join(f"{r['file']} {r['kind']} -> model {'wrong' if not r['strict'] else 'right'}"
                  f"{' (r5 ' + ('y' if r['r5'] else '-') + ', r6 ' + ('y' if r['r6'] else '-') + ')'}" for r in invisible))
    p("  Both copies carry the same string with the supplier's usual shape, so rule 5 sees agreement and")
    p("  rule 6 sees a normal shape: neither can flag them. Only the model's own low confidence or an outside")
    p("  source (PO match, supplier statement, ERP lookup) could. A drop or double printed identically is")
    p("  still visible to rule 6 because the digit count changes.")
    p()
    errs = sum(not r["strict"] for r in inv_rows)
    p(f"Caveat: one run of one generator; {errs} real invoice_number errors in this run out of 12 damaged "
      "documents; traps and controls are author-written.")

    RUNS.mkdir(exist_ok=True)
    out = RUNS / f"rules56-{datetime.now():%Y%m%d-%H%M%S}.txt"
    out.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    print(f"\nSaved to {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
