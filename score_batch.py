"""Score a batch run (runs/batch-*.json) against batch/expected/. Never calls the model.

Usage:
    python3 score_batch.py                         # newest runs/batch-*.json
    python3 score_batch.py runs/batch-<stamp>.json

Uses score.py's values_equal / compare_lines (via compare_field), so the tolerance rules
are the same as for the single-document runs. Line descriptions are not scored
(compare_lines ignores them).

Outcome of each field:
  ok          matches the key
  fabrication the key is null, the extraction has a value
              (for line_items: a quantity or unit_price where the key has null)
  miss        the key has a value, the extraction is null
  wrong       both have a value and they differ (for line_items: any other mismatch)
"""
import json
import sys
from pathlib import Path

from score import FIELDS, compare_field

ROOT = Path(__file__).resolve().parent
BATCH = ROOT / "batch"
RUNS = ROOT / "runs"
SEGMENTS = ["clean", "noisy", "foreign", "sparse"]
SCALAR = [f for f in FIELDS if f not in ("line_items", "calculated_total", "conflict_detected")]


def newest_run():
    runs = sorted(RUNS.glob("batch-*.json"))
    if not runs:
        raise SystemExit("no runs/batch-*.json found")
    return runs[-1]


def flatten(result):
    """Split the confidence-wrapped result into plain values and confidences."""
    values, conf = {}, {}
    for f in SCALAR:
        values[f], conf[f] = result[f]["value"], result[f]["confidence"]
    values["line_items"] = [{k: l[k] for k in ("description", "quantity", "unit_price", "amount")}
                            for l in result["line_items"]]
    conf["line_items"] = [l["confidence"] for l in result["line_items"]]
    for f in ("calculated_total", "conflict_detected"):
        values[f], conf[f] = result[f], None
    return values, conf


def outcome(field, exp, got):
    mark = compare_field(field, exp, got)
    if mark == "ok":
        return "ok"
    if mark == "FAB":
        return "fabrication"
    if field != "line_items" and got is None:
        return "miss"
    return "wrong"


def pct(n, t):
    return f"{n}/{t} ({100 * n / t:.0f}%)" if t else "-"


def show(v):
    if isinstance(v, list):
        return "[" + "; ".join(
            f"{l['quantity']} x {l['unit_price']} = {l['amount']}" + ("" if l["description"] else " (desc null)")
            for l in v) + "]"
    return json.dumps(v, ensure_ascii=False)


def main(argv):
    path = Path(argv[0]) if argv else newest_run()
    run = json.loads(path.read_text())
    docs = run["documents"]
    keys = {p.name.replace(".json", ".txt"): json.loads(p.read_text())
            for p in sorted((BATCH / "expected").glob("b_*.json"))}
    segment = json.loads((BATCH / "segments.json").read_text())
    print(f"Run: {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}\n")

    rows = []  # (file, segment, field, outcome, expected, got, confidence)
    failed = []
    for name, key in keys.items():
        rec = docs.get(name) or {}
        if not rec.get("result"):
            failed.append(name)
            values, conf = {}, {}
        else:
            values, conf = flatten(rec["result"])
        for f in FIELDS:
            got = values.get(f)
            out = outcome(f, key[f], got) if rec.get("result") else ("ok" if key[f] is None else "miss")
            rows.append((name, segment[name], f, out, key[f], got, conf.get(f)))
    if failed:
        print(f"NO RESULT (extraction error) for: {', '.join(failed)}  -- scored as misses\n")

    def count(seg=None, field=None):
        sel = [r for r in rows if (seg is None or r[1] == seg) and (field is None or r[2] == field)]
        return sum(r[3] == "ok" for r in sel), len(sel)

    # 1. accuracy per field per segment
    cols = SEGMENTS + ["overall"]
    print("1. ACCURACY PER FIELD (correct/total)")
    print(f"  {'field':<18}" + "".join(f"{c:>10}" for c in cols))
    print("  " + "-" * (18 + 10 * len(cols)))
    for f in FIELDS:
        cells = [count(s, f) for s in SEGMENTS] + [count(None, f)]
        print(f"  {f:<18}" + "".join(f"{f'{n}/{t}':>10}" for n, t in cells))
    print()

    # 2. aggregate vs segments
    print("2. ALL FIELDS TOGETHER: AGGREGATE VS SEGMENTS")
    n, t = count()
    print(f"  {'overall':<10} {pct(n, t)}")
    for s in SEGMENTS:
        print(f"  {s:<10} {pct(*count(s))}")
    worst = min(SEGMENTS, key=lambda s: count(s)[0] / count(s)[1])
    print(f"  -> the overall figure hides a spread from {pct(*count(worst))} ({worst}) "
          f"to {pct(*count(max(SEGMENTS, key=lambda s: count(s)[0] / count(s)[1])))}")
    docs_ok = {s: sum(all(r[3] == "ok" for r in rows if r[0] == d) for d in keys if segment[d] == s)
               for s in SEGMENTS}
    print("  documents fully correct: " + ", ".join(f"{s} {docs_ok[s]}/10" for s in SEGMENTS)
          + f", overall {sum(docs_ok.values())}/{len(keys)}\n")

    # 3. fabrications and misses
    print("3. FABRICATIONS (value where key is null) AND MISSES (null where key has a value)")
    print(f"  {'segment':<10}{'fabrications':>14}{'misses':>10}")
    for s in SEGMENTS + [None]:
        fab = sum(r[3] == "fabrication" for r in rows if s is None or r[1] == s)
        miss = sum(r[3] == "miss" for r in rows if s is None or r[1] == s)
        print(f"  {s or 'overall':<10}{fab:>14}{miss:>10}")
    print()

    # 4. every wrong field
    bad = [r for r in rows if r[3] != "ok"]
    print(f"4. EVERY WRONG FIELD ({len(bad)})")
    for name, seg, f, out, exp, got, c in bad:
        cs = "-" if c is None else (",".join(map(str, c)) if isinstance(c, list) else str(c))
        print(f"  {name}  {seg:<8} {f:<17} {out:<11} conf {cs}")
        print(f"      expected {show(exp)}")
        print(f"      got      {show(got)}")
    print()

    # 5. cost and time
    secs = [d["seconds"] for d in docs.values()]
    print("5. COST AND TIME")
    print(f"  total cost      ${run['total_cost_usd']:.4f}  (${run['total_cost_usd'] / len(docs):.4f} per document)")
    print(f"  wall time       {run['wall_seconds']:.1f}s with {run['workers']} at a time")
    print(f"  per document    mean {sum(secs) / len(secs):.1f}s, min {min(secs):.1f}s, max {max(secs):.1f}s "
          f"(sum {sum(secs):.1f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
