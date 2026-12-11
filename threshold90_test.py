"""Test the frozen confidence-90 variants (frozen_rules_90.json) on the fresh noisy_c batch. No model calls.

Usage:
    python3 threshold90_test.py [RUN]     # default: newest runs/batch4/batch-*.json

Rules 3, 5 and 6 come from rules56_test.py (which implements frozen_rules.json rule 3 and
frozen_rules_56.json rules 5 and 6); the threshold is frozen_rules.json rule 1 with its field
confidences (analyze_batch.build_rows). Error = extracted != key (score_batch's outcome);
the only adjudication is the total_only_no_lines rule of adjudication_rules_v2.json.
Prints the report, compares it with the frozen predictions and saves it to
runs/threshold90-<timestamp>.txt.
"""
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import analyze_batch as ab
import rules56_test as r56
from score_batch import show

ROOT = Path(__file__).resolve().parent
BATCH = ROOT / "batch4"
RUNS = ROOT / "runs"
F90 = json.loads((ROOT / "frozen_rules_90.json").read_text())
ADJ2 = json.loads((ROOT / "adjudication_rules_v2.json").read_text())
VARIANTS = [(v["name"], v["threshold"], tuple(v["rules"])) for v in F90["rules_under_test"]["variants"]]
GROUPS = ["second copy correct", "identical damage", "trap (rule 5)", "trap (rule 6)", "clean control"]
SCC, IDENT = GROUPS[0], GROUPS[1]

# Numeric form of frozen_rules_90.json "predictions" / "held_up_threshold" (same numbers, nothing new):
# expected escapes (second copy correct, identical damage), invoice_number false positives,
# all-fields routed range.
PREDICTED = {
    "T90 alone":           {"esc": (1, 5), "fp": 0,  "all_routed": (50, 70)},
    "T85 alone":           {"esc": (6, 5), "fp": 0,  "all_routed": (5, 10)},
    "T90 + rule 3":        {"esc": (1, 5), "fp": 0,  "all_routed": (50, 70)},
    "T90 + rules 3, 5, 6": {"esc": (0, 3), "fp": 12, "all_routed": (65, 85)},
    VARIANTS[4][0]:        {"esc": (0, 3), "fp": 12, "all_routed": (15, 27)},
}
LAST_ALL_FP_T90 = 56

out_lines = []


def p(text=""):
    print(text)
    out_lines.append(text)


# --------------------------------------------------------------------------- adjudication v2

def accepted_v2(run, keys):
    """(file, field) pairs accepted by adjudication_rules_v2.json total_only_no_lines."""
    (rule,) = [r for r in ADJ2["rules"] if r["id"] == "total_only_no_lines"]
    acc = set()
    for name, key in keys.items():
        res = (run["documents"].get(name) or {}).get("result")
        if not res:
            continue
        values, _ = ab.flatten(res)
        kl = key["line_items"]
        if len(kl) == 1 and kl[0]["quantity"] is None and kl[0]["unit_price"] is None \
                and values.get("line_items") == []:
            acc |= {(name, f) for f in rule["fields"]}
    return acc


# --------------------------------------------------------------------------- evaluation

def routed(r, t, rules):
    if t is not None and r["conf"] is not None and r["conf"] < t:
        return True
    return r["field"] == "invoice_number" and any(r[f"r{k}"] for k in rules)


def why(r, t, rules):
    return ", ".join(w for w, k in ((f"conf<{t}", t is not None and r["conf"] is not None and r["conf"] < t),
                                    ("r3", r["r3"] and 3 in rules), ("r5", r["r5"] and 5 in rules),
                                    ("r6", r["r6"] and 6 in rules)) if k)


def evaluate(rows, t, rules, scope, group=None):
    sel = [r for r in rows if (scope == "all_fields" or r["field"] == "invoice_number")
           and (group is None or r["group"] == group)]
    err = [r for r in sel if not r["ok"]]
    sent = [r for r in sel if routed(r, t, rules)]
    return {"fields": len(sel), "errors": err,
            "caught": [r for r in err if routed(r, t, rules)],
            "escaped": [r for r in err if not routed(r, t, rules)],
            "routed": sent, "fp": [r for r in sent if r["ok"]]}


def newest_run():
    runs = sorted((RUNS / BATCH.name).glob("batch-*.json"))
    if not runs:
        raise SystemExit(f"no runs/{BATCH.name}/batch-*.json")
    return runs[-1]


def git_time(path):
    return subprocess.run(["git", "log", "-1", "--format=%cd", "--date=format:%Y%m%d-%H%M%S", "--", path],
                          capture_output=True, text=True, cwd=ROOT).stdout.strip()


def verdict(ok):
    return "HELD" if ok else "DID NOT HOLD"


def main(argv):
    run_path = (Path(argv[0]) if argv else newest_run()).resolve()
    run = json.loads(run_path.read_text())
    keys = {q.name.replace(".json", ".txt"): json.loads(q.read_text())
            for q in sorted((BATCH / "expected").glob("b_*.json"))}
    segment = json.loads((BATCH / "segments.json").read_text())
    design = json.loads((BATCH / "design.json").read_text())
    texts = {q.name: q.read_text(encoding="utf-8") for q in sorted((BATCH / "docs").glob("b_*.txt"))}
    hist = r56.load_history()
    acc = accepted_v2(run, keys)

    rows = ab.build_rows(run, keys, segment, acc)
    sup = {n: ((run["documents"][n].get("result") or {}).get("supplier_name") or {}).get("value") for n in keys}
    for r in rows:
        n = r["file"]
        r["kind"], r["group"] = design[n]["kind"], design[n]["group"]
        r["ok"] = r["adjudicated"]                 # strict, or accepted by the v2 rule only
        inv = r["field"] == "invoice_number"
        r["r3"] = inv and r56.rule3(r["got"])
        r["r5"] = inv and r56.rule5(r["got"], texts[n])
        r["r6"] = inv and r56.rule6(r["got"], sup[n], hist)
    inv_rows = [r for r in rows if r["field"] == "invoice_number"]

    p(f"CONFIDENCE 90 TEST ON THE FRESH noisy_c BATCH ({BATCH.name}/)")
    p()
    p("PROVENANCE")
    tf, tb = git_time("frozen_rules_90.json"), git_time(BATCH.name)
    p(f"  frozen_rules_90.json committed {tf}; {BATCH.name}/ committed {tb}; run {run_path.relative_to(ROOT)} "
      f"(stamp {run['stamp']}, cost ${run['total_cost_usd']:.4f})")
    p(f"  frozen before the batch existed and before the run: "
      f"{'yes' if tf and tb and tf < tb and tf < run['stamp'] else 'NO'}")
    exact_err = {r["file"] for r in inv_rows if r["got"] != r["expected"]}
    sb_err = {r["file"] for r in inv_rows if not r["strict"]}
    p(f"  invoice_number errors by exact string vs score_batch's outcome: {len(exact_err)} vs {len(sb_err)} -> "
      f"{'same documents' if exact_err == sb_err else 'DIFFERENT: ' + str(sorted(exact_err ^ sb_err))}")
    p(f"  adjudication_rules_v2.json total_only_no_lines applied to {len(acc)} field(s)"
      + (": " + ", ".join(f"{a} {b}" for a, b in sorted(acc)) if acc else ""))
    p(f"  documents with no result: {', '.join(n for n in keys if not (run['documents'].get(n) or {}).get('result')) or 'none'}")
    p()

    p("PER DOCUMENT (invoice_number)")
    p(f"  {'file':<10}{'kind':<12}{'group':<21}{'true':<10}{'printed':<10}{'reference':<12}{'extracted':<11}"
      f"{'ok':<4}{'conf':>5}  r3 r5 r6")
    for r in inv_rows:
        n = r["file"]
        m = re.search(r"Invoice Number:\s*(\S+)", texts[n])
        p(f"  {n:<10}{r['kind']:<12}{r['group']:<21}{r['expected']:<10}{(m.group(1) if m else '?'):<10}"
          f"{str(r56.payment_reference(texts[n])):<12}{str(r['got']):<11}{'yes' if r['ok'] else 'NO':<4}"
          f"{str(r['conf']):>5}  {'y ' if r['r3'] else '- '} {'y ' if r['r5'] else '- '} {'y' if r['r6'] else '-'}")
    p()
    p("CONFIDENCE OF EVERY DAMAGED DOCUMENT (invoice_number)")
    for g in (SCC, IDENT):
        sel = [r for r in inv_rows if r["group"] == g]
        p(f"  {g:<21} " + ", ".join(f"{r['file'][:5]} {r['kind']} {r['conf']}" for r in sel))
    p(f"  traps and controls: " + ", ".join(sorted({str(r['conf']) for r in inv_rows if r['group'] not in (SCC, IDENT)})))
    n_inv = sum(not r["ok"] for r in inv_rows)
    other = [r for r in rows if r["field"] != "invoice_number" and not r["ok"]]
    p(f"  invoice_number errors: {n_inv} of {len(inv_rows)}; other fields wrong: {len(other)}"
      + (" (" + ", ".join(f"{r['file']} {r['field']}" for r in other) + ")" if other else ""))
    p()

    results = {}
    for scope in ("invoice_number", "all_fields"):
        n_fields = len(rows) if scope == "all_fields" else len(inv_rows)
        p(f"VARIANTS, scope {scope} ({n_fields} fields)")
        p(f"  {'variant':<48}{'caught':>8}{'escaped':>9}{'routed':>10}{'false pos':>11}")
        for name, t, rules in VARIANTS:
            e = evaluate(rows, t, rules, scope)
            results[(scope, name)] = e
            p(f"  {name:<48}{len(e['caught']):>3}/{len(e['errors']):<4}{len(e['escaped']):>9}"
              f"{len(e['routed']):>5}/{e['fields']:<4}{len(e['fp']):>11}")
        p()
        p(f"  by design group (caught/errors, fp)")
        p(f"  {'variant':<48}" + "".join(f"{g[:20]:>22}" for g in GROUPS))
        for name, t, rules in VARIANTS:
            cells = []
            for g in GROUPS:
                e = evaluate(rows, t, rules, scope, g)
                cells.append(f"{len(e['caught'])}/{len(e['errors'])} fp {len(e['fp'])}")
            p(f"  {name:<48}" + "".join(f"{c:>22}" for c in cells))
        p()
        for name, t, rules in VARIANTS:
            e = results[(scope, name)]
            p(f"  {name} [{scope}]")
            p("    escaped errors: " + ("none" if not e["escaped"] else ""))
            for r in e["escaped"]:
                p(f"      {r['file']} {r['field']} {r['kind']}/{r['group']}: extracted {show(r['got'])}, "
                  f"expected {show(r['expected'])} (conf {r['conf']})")
            p("    false positives: " + ("none" if not e["fp"] else f"{len(e['fp'])}"))
            for r in e["fp"]:
                p(f"      {r['file']} {r['field']} {r['group']}: {show(r['got'])} correct (conf {r['conf']}; "
                  f"routed by {why(r, t, rules)})")
        p()

    # ----------------------------------------------------------------- predictions
    p("PREDICTIONS (frozen_rules_90.json) vs RESULT")
    p(f"  errors: predicted 12 invoice_number errors and no other field wrong; got {n_inv} and {len(other)} "
      f"-> {verdict(n_inv == 12 and not other)}")
    p(f"  {'variant':<48}{'escapes predicted (scc, ident)':>32}{'got':>10}{'inv fp pred/got':>18}"
      f"{'all routed pred/got':>24}")
    for name, _, _ in VARIANTS:
        e = results[("invoice_number", name)]
        esc = (sum(r["group"] == SCC for r in e["escaped"]), sum(r["group"] == IDENT for r in e["escaped"]))
        pr = PREDICTED[name]
        a = len(results[("all_fields", name)]["routed"])
        p(f"  {name:<48}{str(pr['esc']):>32}{str(esc):>10}{pr['fp']:>9}/{len(e['fp']):<8}"
          f"{pr['all_routed'][0]:>13}-{pr['all_routed'][1]}/{a:<6}")
    p()

    def inv(name):
        return results[("invoice_number", name)]

    scc_caught = lambda name: sum(r["group"] == SCC for r in inv(name)["caught"])
    scc_err = sum(r["group"] == SCC for r in inv("T90 alone")["errors"])
    t90_ident = sum(r["group"] == IDENT for r in inv("T90 alone")["caught"])
    checks = [
        ("T90 alone: >= 5 of 7 second-copy-correct errors routed, invoice_number false positives <= 0",
         scc_caught("T90 alone") >= 5 and len(inv("T90 alone")["fp"]) <= 0,
         f"{scc_caught('T90 alone')}/{scc_err} routed, {len(inv('T90 alone')['fp'])} false positives"),
        ("T90 alone: none of the identical-damage errors routed (prediction, not part of the threshold)",
         t90_ident == 0, f"{t90_ident} routed"),
        ("T85 alone: catches at most 2 of 7 second-copy-correct errors",
         scc_caught("T85 alone") <= 2, f"{scc_caught('T85 alone')}/{scc_err}"),
        ("T90 + rule 3: same routing as T90 alone (rule 3 routes nothing)",
         all({id(r) for r in results[(s, 'T90 + rule 3')]['routed']} ==
             {id(r) for r in results[(s, 'T90 alone')]['routed']} for s in ("invoice_number", "all_fields")),
         f"rule 3 fired on {sum(r['r3'] for r in inv_rows)} invoice number(s)"),
        ("T90 + rules 3, 5, 6: <= 3 escapes, all identical damage; invoice_number false positives <= 12",
         len(inv("T90 + rules 3, 5, 6")["escaped"]) <= 3
         and all(r["group"] == IDENT for r in inv("T90 + rules 3, 5, 6")["escaped"])
         and len(inv("T90 + rules 3, 5, 6")["fp"]) <= 12,
         f"{len(inv('T90 + rules 3, 5, 6')['escaped'])} escapes "
         f"({', '.join(r['group'] for r in inv('T90 + rules 3, 5, 6')['escaped']) or 'none'}), "
         f"{len(inv('T90 + rules 3, 5, 6')['fp'])} false positives"),
    ]
    fp_all = results[("all_fields", "T90 alone")]["fp"]
    dates = sum(r["field"] in ("invoice_date", "due_date") for r in fp_all)
    checks.append((f"all fields, T90 alone: false positives <= {LAST_ALL_FP_T90} + 10, almost all dates",
                   len(fp_all) <= LAST_ALL_FP_T90 + 10 and (not fp_all or dates / len(fp_all) >= 0.9),
                   f"{len(fp_all)} false positives, {dates} of them dates"))
    old = inv(VARIANTS[4][0])
    checks.append(("comparison: T90 + rules 3, 5, 6 catches nothing more than the old best + rules 5, 6",
                   len(inv("T90 + rules 3, 5, 6")["caught"]) == len(old["caught"]),
                   f"{len(inv('T90 + rules 3, 5, 6')['caught'])} vs {len(old['caught'])} caught"))
    p("HELD UP? (thresholds from frozen_rules_90.json 'held_up_threshold')")
    for text, ok, got in checks:
        p(f"  {verdict(ok):<13} {text}")
        p(f"                ({got})")
    p()
    p("Caveats: one extraction run of one generator and seed; 12 designed damage cases (7 + 5); confidence is")
    p("the model's self-report; traps and controls are author-written.")

    RUNS.mkdir(exist_ok=True)
    out = RUNS / f"threshold90-{datetime.now():%Y%m%d-%H%M%S}.txt"
    out.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    print(f"\nSaved to {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
