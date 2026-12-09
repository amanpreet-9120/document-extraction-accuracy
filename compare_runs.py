"""Compare two contract extraction runs (no model): baseline vs strict.

Scores both runs with score_contracts' fields and outcome rules (correct / FABRICATION /
MISS / MISMATCH) against contracts/keys, then prints per field and per contract
baseline vs strict, the headline numbers (accuracy, outcomes, quote check, cost), and
every error, labelled:
  FIXED BY STRICT  wrong in baseline, correct in strict
  NEW IN STRICT    correct in baseline, wrong in strict
  STILL WRONG      wrong in both (the outcome in each run is shown)

Usage: python3 compare_runs.py RUN_A RUN_B [--contracts DIR] [--keys DIR] [--names A B]
       --names labels the two runs (default: baseline strict), e.g. FIXED BY EXAMPLES.
"""
import argparse
import json
import sys
from pathlib import Path

from check_quotes import check_run
from score_contracts import FIELDS, classify, no_clause

ROOT = Path(__file__).resolve().parent


def score(run_dir, contracts_dir, keys_dir):
    """Return {(contract, field): (outcome, model_value, key_value)}, costs, quote totals."""
    res, costs = {}, {}
    for fp in sorted(Path(run_dir).glob("C*.json")):
        c = fp.stem
        rec = json.loads(fp.read_text())
        ex, key = rec["extraction"], json.loads((keys_dir / f"{c}.json").read_text())
        costs[c] = rec.get("cost_usd", 0.0)
        for g, f, kind in FIELDS:
            mv, kv = (ex.get(g) or {}).get(f), key[g][f]
            res[(c, f"{g}.{f}")] = (classify(mv, kv, kind, no_clause(key, g)), mv, kv)
    q = check_run(run_dir, contracts_dir)
    quotes = {k: sum(r[k] for r in q.values()) for k in ("verified", "not-found", "wrong-section", "no quote")}
    return res, costs, quotes


def acc(res, pick):
    rows = [o for k, (o, _, _) in res.items() if pick(k)]
    ok = sum(o == "correct" for o in rows)
    return f"{ok}/{len(rows)} {ok / len(rows):6.1%}" if rows else "-"


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("run_a")
    ap.add_argument("run_b")
    ap.add_argument("--contracts", default=str(ROOT / "contracts"))
    ap.add_argument("--keys", help="default <contracts>/keys")
    ap.add_argument("--names", nargs=2, default=["baseline", "strict"], metavar=("A", "B"))
    args = ap.parse_args(argv)
    cdir = Path(args.contracts)
    kdir = Path(args.keys) if args.keys else cdir / "keys"
    na_, nb_ = args.names
    (a, ca, qa), (b, cb, qb) = score(args.run_a, cdir, kdir), score(args.run_b, cdir, kdir)
    if set(a) != set(b):
        raise SystemExit("the two runs do not cover the same contracts")
    print(f"{na_ + ':':<9} {args.run_a}\n{nb_ + ':':<9} {args.run_b}\n")
    W = 36

    print(f"{'Accuracy per field':<{W}} {na_:>14} {nb_:>14}")
    for g, f, _ in FIELDS:
        name = f"{g}.{f}"
        print(f"  {name:<{W - 2}} {acc(a, lambda k: k[1] == name):>14} {acc(b, lambda k: k[1] == name):>14}")

    contracts = sorted({c for c, _ in a})
    print(f"\n{'Accuracy per contract':<{W}} {na_:>14} {nb_:>14}")
    for c in contracts:
        print(f"  {c:<{W - 2}} {acc(a, lambda k: k[0] == c):>14} {acc(b, lambda k: k[0] == c):>14}")
    print(f"  {'ALL':<{W - 2}} {acc(a, lambda k: True):>14} {acc(b, lambda k: True):>14}")

    print(f"\n{'Headline':<{W}} {na_:>14} {nb_:>14}")
    for label in ("FABRICATION", "MISS", "MISMATCH"):
        na = sum(o == label for o, _, _ in a.values())
        nb = sum(o == label for o, _, _ in b.values())
        print(f"  {label:<{W - 2}} {na:>14} {nb:>14}")
    for k in ("verified", "not-found", "wrong-section", "no quote"):
        print(f"  {'quotes ' + k:<{W - 2}} {qa[k]:>14} {qb[k]:>14}")
    print(f"  {'cost USD':<{W - 2}} {sum(ca.values()):>14.4f} {sum(cb.values()):>14.4f}")

    FIX, NEW = f"FIXED BY {nb_.upper()}", f"NEW IN {nb_.upper()}"
    groups = {FIX: [], NEW: [], "STILL WRONG": []}
    for k in sorted(a):
        (oa, ma, kv), (ob, mb, _) = a[k], b[k]
        if oa != "correct" and ob == "correct":
            groups[FIX].append(f"{k[0]}  {k[1]:<{W}} {na_} {oa} model={json.dumps(ma)}  key={json.dumps(kv)}")
        elif oa == "correct" and ob != "correct":
            groups[NEW].append(f"{k[0]}  {k[1]:<{W}} {nb_} {ob} model={json.dumps(mb)}  key={json.dumps(kv)}")
        elif oa != "correct" and ob != "correct":
            groups["STILL WRONG"].append(f"{k[0]}  {k[1]:<{W}} {na_} {oa} model={json.dumps(ma)} | "
                                         f"{nb_} {ob} model={json.dumps(mb)}  key={json.dumps(kv)}")
    for label, rows in groups.items():
        print(f"\n{label} ({len(rows)})")
        print("\n".join(f"  {r}" for r in rows) if rows else "  none")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
