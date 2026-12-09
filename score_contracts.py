"""Score a contract extraction run against contracts/keys (no model).

Fields scored (15 per contract):
  governing_law.value (case-insensitive), governing_law.section,
  termination.for_convenience, termination.notice_days, termination.sections (as a set),
  liability_cap.has_cap, liability_cap.amount, liability_cap.currency, liability_cap.section,
  auto_renewal.auto_renews, auto_renewal.renewal_term_months, auto_renewal.opt_out_notice_days,
  auto_renewal.section, confidentiality.term_years, confidentiality.section
Section numbers are read as their number ("Section 3.2" -> "3.2"), as in check_quotes.py.

Each field is one of:
  correct
  FABRICATION  the key says null / empty, or the clause does not exist (the key's section for
               that clause is null, termination sections empty), and the model gave a value
               (for a boolean in a no-clause group: true)
  MISS         the key has a value and the model gave null / empty
  MISMATCH     both have a value and they differ

Usage: python3 score_contracts.py [RUN_DIR] [--contracts DIR] [--keys DIR]
       (defaults: latest runs/contracts-*, contracts/, <contracts>/keys)
Exit 1 if any field is not correct or any quote fails the quote check.
"""
import argparse
import json
import sys
from pathlib import Path

from check_quotes import check_run, latest_run, norm_section, print_report

ROOT = Path(__file__).resolve().parent
KEYS = ROOT / "contracts" / "keys"

FIELDS = [
    ("governing_law", "value", "ci"), ("governing_law", "section", "section"),
    ("termination", "for_convenience", "eq"), ("termination", "notice_days", "num"),
    ("termination", "sections", "set"),
    ("liability_cap", "has_cap", "eq"), ("liability_cap", "amount", "num"),
    ("liability_cap", "currency", "ci"), ("liability_cap", "section", "section"),
    ("auto_renewal", "auto_renews", "eq"), ("auto_renewal", "renewal_term_months", "num"),
    ("auto_renewal", "opt_out_notice_days", "num"), ("auto_renewal", "section", "section"),
    ("confidentiality", "term_years", "num"), ("confidentiality", "section", "section"),
]


def no_clause(key, group):
    if group == "termination":
        return not key["termination"]["sections"]
    return key[group]["section"] is None


def empty(v, kind):
    return v is None or (kind == "set" and not v)


def same(a, b, kind):
    if kind == "ci":
        return str(a).strip().casefold() == str(b).strip().casefold()
    if kind == "section":
        return norm_section(a) == norm_section(b)
    if kind == "set":
        return {norm_section(x) for x in a} == {norm_section(x) for x in b}
    if kind == "num":
        try:
            return float(a) == float(b)
        except (TypeError, ValueError):
            return False
    return a == b and type(a) is type(b)


def classify(model, key_v, kind, group_missing):
    if empty(key_v, kind) or (group_missing and key_v is False):
        # key says null / no clause: any value (a true for booleans) is invented
        if empty(model, kind) or (key_v is False and model is False):
            return "correct"
        return "FABRICATION"
    if empty(model, kind):
        return "MISS"
    return "correct" if same(model, key_v, kind) else "MISMATCH"


def rel(p):
    p = Path(p).resolve()
    return p.relative_to(ROOT) if p.is_relative_to(ROOT) else p


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir", nargs="?")
    ap.add_argument("--contracts", default=str(ROOT / "contracts"))
    ap.add_argument("--keys", help="default <contracts>/keys")
    a = ap.parse_args(argv)
    run_dir = Path(a.run_dir) if a.run_dir else latest_run()
    contracts_dir = Path(a.contracts)
    keys_dir = Path(a.keys) if a.keys else contracts_dir / "keys"
    print(f"Scoring {run_dir} against {rel(keys_dir)}/\n")
    files = sorted(run_dir.glob("C*.json"))
    if not files:
        raise SystemExit(f"no C*.json in {run_dir}")

    per_field = {f"{g}.{f}": [0, 0] for g, f, _ in FIELDS}
    per_contract, problems, costs = {}, [], {}
    counts = {"correct": 0, "FABRICATION": 0, "MISS": 0, "MISMATCH": 0}
    for fp in files:
        c = fp.stem
        rec = json.loads(fp.read_text())
        ex, key = rec["extraction"], json.loads((keys_dir / f"{c}.json").read_text())
        costs[c] = rec.get("cost_usd", 0.0)
        ok = 0
        for g, f, kind in FIELDS:
            mv, kv = (ex.get(g) or {}).get(f), key[g][f]
            outcome = classify(mv, kv, kind, no_clause(key, g))
            counts[outcome] += 1
            per_field[f"{g}.{f}"][1] += 1
            if outcome == "correct":
                ok += 1
                per_field[f"{g}.{f}"][0] += 1
            else:
                problems.append((c, outcome, f"{g}.{f}", mv, kv))
        per_contract[c] = (ok, len(FIELDS))

    print("Accuracy per field")
    for name, (ok, n) in per_field.items():
        print(f"  {name:<36} {ok}/{n}  {ok / n:6.1%}")
    print("\nAccuracy per contract")
    for c, (ok, n) in per_contract.items():
        print(f"  {c}  {ok}/{n}  {ok / n:6.1%}")
    tot_ok, tot = sum(v[0] for v in per_contract.values()), sum(v[1] for v in per_contract.values())
    print(f"  ALL {tot_ok}/{tot}  {tot_ok / tot:6.1%}")

    print(f"\nOutcomes: correct {counts['correct']}, FABRICATION {counts['FABRICATION']}, "
          f"MISS {counts['MISS']}, MISMATCH {counts['MISMATCH']}")
    for label in ("FABRICATION", "MISS", "MISMATCH"):
        rows = [p for p in problems if p[1] == label]
        print(f"\n{label} ({len(rows)})")
        for c, _, field, mv, kv in rows:
            print(f"  {c}  {field:<36} model={json.dumps(mv)}  key={json.dumps(kv)}")
        if not rows:
            print("  none")

    print()
    quote_bad = print_report(check_run(run_dir, contracts_dir))

    print("\nCost")
    for c, v in costs.items():
        print(f"  {c}  ${v:.4f}")
    print(f"  total ${sum(costs.values()):.4f}")

    return 1 if problems or quote_bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
