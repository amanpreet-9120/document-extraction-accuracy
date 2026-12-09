"""Held-out test of the frozen routing rules on batch2. No model calls; changes no rule.

Usage:
    python3 heldout.py            # newest runs/batch2/batch-*.json vs newest runs/batch-*.json

Rules come from frozen_rules.json (checked at start against analyze_batch.py, where they were
frozen). Adjudication comes only from the pre-registered adjudication_rules.json, applied the
same way to batch 1 and batch 2. Prints everything and saves it to runs/heldout-<timestamp>.txt.
"""
import json
import random
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import analyze_batch as ab
from check_batch_keys import damage_kind, printed_numbers
from score import FIELDS, norm_str
from score_batch import SCALAR, show

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "runs"
SAMPLE_SEED = 7
SAMPLE_PER_SEGMENT = 20

out_lines = []


def p(text=""):
    print(text)
    out_lines.append(text)


# --------------------------------------------------------------------------- frozen rules

FROZEN = json.loads((ROOT / "frozen_rules.json").read_text())
ADJ_RULES = json.loads((ROOT / "adjudication_rules.json").read_text())
R = FROZEN["rules"]
CONFUSABLE = set(R["3"]["confusable_chars"])
ORDINARY = set(R["4"]["ordinary_punct"])
STRAY_LIMIT = R["4"]["stray_share_limit"]
MONEY = R["2"]["money_fields"]
COMBOS = [(c["threshold"], tuple(c["rules"])) for c in FROZEN["combinations"]]
BEST1 = (FROZEN["best_on_batch1"]["threshold"], tuple(FROZEN["best_on_batch1"]["rules"]))
BUCKETS = [tuple(b) for b in FROZEN["calibration_buckets"]]


def check_frozen_matches_code():
    """Rule 2 is reused from analyze_batch.code_check_fields; the rest must match what was frozen."""
    assert CONFUSABLE == ab.CONFUSABLE_CHARS and ORDINARY == ab.ORDINARY_PUNCT
    assert STRAY_LIMIT == ab.STRAY_SHARE_LIMIT and MONEY == ab.MONEY_FIELDS
    assert COMBOS == [(t, c) for t in ab.THRESHOLDS for c in ab.COMBOS] and BUCKETS == ab.BUCKETS


def rule3(number):
    if not number:
        return False
    return any(any(c.isalpha() for c in g) and any(c.isdigit() for c in g) and any(c in CONFUSABLE for c in g)
               for g in re.split(r"[^A-Za-z0-9]+", number))


def stray_share(text):
    chars = [c for c in text if not c.isspace()]
    return sum(1 for c in chars if not c.isalnum() and c not in ORDINARY) / len(chars) if chars else 0.0


def rule4(text):
    return "[illegible]" in text or stray_share(text) > STRAY_LIMIT


def combo_name(t, rules):
    return f"conf<{t}" + "".join(f" +r{k}" for k in rules)


# --------------------------------------------------------------------------- adjudication rules

PO_PREFIX = re.compile(r"^\s*PO(?:-|\s)?", re.IGNORECASE)


def adjudicate(key, values):
    """Return {field: rule id} for the pre-registered rules. Applied only to strict errors later."""
    acc = {}
    kp, gp = key["po_number"], values.get("po_number")
    if kp is not None and gp is not None:
        if norm_str(PO_PREFIX.sub("", kp, count=1)) == norm_str(gp) or \
                norm_str(PO_PREFIX.sub("", gp, count=1)) == norm_str(kp):
            acc["po_number"] = "po_prefix"
    kl = key["line_items"]
    if len(kl) == 1 and kl[0]["quantity"] is None and kl[0]["unit_price"] is None \
            and values.get("line_items") == []:
        acc["line_items"] = acc["calculated_total"] = "total_only_no_lines"
    return acc


# --------------------------------------------------------------------------- one batch

def analyse(batch_dir, run_path):
    run = json.loads(run_path.read_text())
    keys = {q.name.replace(".json", ".txt"): json.loads(q.read_text())
            for q in sorted((batch_dir / "expected").glob("b_*.json"))}
    segment = json.loads((batch_dir / "segments.json").read_text())
    texts = {q.name: q.read_text(encoding="utf-8") for q in sorted((batch_dir / "docs").glob("b_*.txt"))}
    accepted, adj_rule = set(), {}
    for name, key in keys.items():
        res = (run["documents"].get(name) or {}).get("result")
        if res:
            values, _ = ab.flatten(res)
            for f, rid in adjudicate(key, values).items():
                accepted.add((name, f))
                adj_rule[(name, f)] = rid
    rows = ab.build_rows(run, keys, segment, accepted)       # strict + adjudicated truth, confidences
    for r in rows:
        r["adj_rule"] = adj_rule.get((r["file"], r["field"])) if r["adjudicated"] and not r["strict"] else None
    r2 = {}
    for name in keys:
        res = (run["documents"].get(name) or {}).get("result")
        r2[name] = ab.code_check_fields(res)[0] if res else set(FIELDS)
    r4 = {name: rule4(texts[name]) for name in keys}
    for r in rows:
        r["rule2"] = r["field"] in r2[r["file"]]
        r["rule3"] = r["field"] == "invoice_number" and rule3(r["got"])
        r["rule4"] = r4[r["file"]]
    segs = list(dict.fromkeys(segment[n] for n in sorted(segment)))
    return {"run": run, "rows": rows, "keys": keys, "texts": texts, "segments": segs, "path": run_path}


def routed(r, t, rules):
    return (r["conf"] is not None and r["conf"] < t) or any(r[f"rule{k}"] for k in rules)


def evaluate(rows, t, rules, truth, segs):
    errors = [r for r in rows if not r[truth]]
    escaped = [r for r in errors if not routed(r, t, rules)]
    return {"sent": sum(routed(r, t, rules) for r in rows), "n": len(rows), "errors": len(errors),
            "caught": len(errors) - len(escaped), "escaped": escaped,
            "by_seg": {s: sum(r["segment"] == s for r in escaped) for s in segs}}


def best_combo(rows, segs):
    """Frozen selection criterion: fewest adjudicated escapes, then fewest fields to review."""
    return min(COMBOS, key=lambda c: (len(evaluate(rows, *c, "adjudicated", segs)["escaped"]),
                                      evaluate(rows, *c, "adjudicated", segs)["sent"]))


def pct(n, t):
    return f"{n}/{t} ({100 * n / t:.1f}%)" if t else "0/0"


def acc(rows, truth, seg=None):
    sel = [r for r in rows if seg is None or r["segment"] == seg]
    return sum(r[truth] for r in sel), len(sel)


# --------------------------------------------------------------------------- report

def provenance(b1, b2):
    p("PROVENANCE")
    for f in ("frozen_rules.json", "adjudication_rules.json"):
        h = subprocess.run(["git", "log", "-1", "--format=%h %cI", "--", f], capture_output=True, text=True,
                           cwd=ROOT).stdout.strip()
        p(f"  {f:<24} committed {h or '(not committed!)'}")
    for label, a in (("batch 1 run", b1), ("batch 2 run", b2)):
        p(f"  {label:<24} {a['path'].relative_to(ROOT)}  (stamp {a['run']['stamp']})")
    frozen_time = subprocess.run(["git", "log", "-1", "--format=%cd", "--date=format:%Y%m%d-%H%M%S", "--",
                                  "frozen_rules.json"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    p(f"  rules frozen before the batch 2 run: {'yes' if frozen_time and frozen_time < b2['run']['stamp'] else 'NO'}"
      f" ({frozen_time} < {b2['run']['stamp']})")
    manual = {(c["file"], c["field"]) for c in json.loads((ROOT / "adjudication.json").read_text())["cases"]}
    auto = {(r["file"], r["field"]) for r in b1["rows"] if r["adj_rule"]}
    p(f"  pre-registered adjudication rules on batch 1 reproduce adjudication.json: "
      f"{'yes' if auto == manual else 'NO'} ({len(auto)} vs {len(manual)} cases)")
    p()


def section_accuracy(b1, b2):
    p("A) ACCURACY PER SEGMENT: STRICT AND ADJUDICATED (batch 1 for comparison)")
    p(f"  {'segment':<9}{'batch2 strict':>20}{'batch2 adjudicated':>22}{'batch1 strict':>20}{'batch1 adjudicated':>22}")
    for s in b2["segments"] + [None]:
        c1 = (f"{pct(*acc(b1['rows'], 'strict', s)):>20}{pct(*acc(b1['rows'], 'adjudicated', s)):>22}"
              if s is None or s in b1["segments"] else f"{'-':>20}{'-':>22}")
        p(f"  {s or 'overall':<9}{pct(*acc(b2['rows'], 'strict', s)):>20}{pct(*acc(b2['rows'], 'adjudicated', s)):>22}{c1}")
    s_old = [r for r in b2["rows"] if r["segment"] != "noisy_b"]
    p(f"  batch 2 without noisy_b (same four segments as batch 1): strict {pct(*acc(s_old, 'strict'))}, "
      f"adjudicated {pct(*acc(s_old, 'adjudicated'))}")
    applied = [r for r in b2["rows"] if r["adj_rule"]]
    p(f"  adjudicated in batch 2 ({len(applied)}): "
      + (", ".join(f"{r['file']} {r['field']} [{r['adj_rule']}]" for r in applied) or "none"))
    p()


def bucket_counts(rows):
    res = []
    for label, lo, hi in BUCKETS:
        b = [r for r in rows if r["conf"] is not None and lo <= r["conf"] <= hi]
        res.append((label, len(b), sum(r["strict"] for r in b)))
    return res


def calib_line(label, n, k):
    a = f"{100 * k / n:.1f}%" if n else "-"
    return f"{label:<10}{n:>6}{k:>8}{a:>9}" + ("  <- n < 10: not reliable" if n < 10 else "")


def section_calibration(b1, b2):
    p("B) CALIBRATION (strict truth; scalar fields)")
    for title, filt in (("all 10 scalar fields", lambda r: r["field"] in SCALAR),
                        ("invoice_number only", lambda r: r["field"] == "invoice_number")):
        c2 = bucket_counts([r for r in b2["rows"] if filt(r)])
        c1 = bucket_counts([r for r in b1["rows"] if filt(r)])
        p(f"  {title}")
        p(f"    {'bucket':<10}{'n':>6}{'correct':>8}{'acc':>9}   | batch 1: n, correct, acc")
        for (label, n, k), (_, n1, k1) in zip(c2, c1):
            a1 = f"{100 * k1 / n1:.1f}%" if n1 else "-"
            p(f"    {calib_line(label, n, k):<46}| {n1:>4} {k1:>4} {a1:>7}")
    p("  per segment, batch 2 (correct/n per bucket; * = n < 10, not reliable)")
    p(f"    {'segment':<9}" + "".join(f"{b[0]:>13}" for b in BUCKETS))
    for s in b2["segments"]:
        cells = bucket_counts([r for r in b2["rows"] if r["field"] in SCALAR and r["segment"] == s])
        p(f"    {s:<9}" + "".join(f"{f'{k}/{n}' + ('*' if n < 10 else ' '):>13}" for _, n, k in cells))
    hi = [r for r in b2["rows"] if r["field"] in SCALAR and not r["strict"] and r["conf"] is not None and r["conf"] >= 90]
    p(f"  wrong scalar values with confidence >= 90 in batch 2: {len(hi)}"
      + (" (" + ", ".join(f"{r['file']} {r['field']} {r['conf']}{' adj-ok' if r['adjudicated'] else ''}" for r in hi) + ")" if hi else ""))
    p()


def section_routing(b1, b2):
    p("C) FROZEN RULE COMBINATIONS ON BATCH 2")
    segs = b2["segments"]
    shares = {s: [stray_share(b2["texts"][r["file"]]) for r in b2["rows"] if r["segment"] == s and r["field"] == "total"]
              for s in segs}
    p(f"  rule 4 stray-share limit (frozen): {STRAY_LIMIT:.1%}; batch 2 shares: "
      + ", ".join(f"{s} {min(v):.2%}-{max(v):.2%}" for s, v in shares.items()))
    for truth in ("strict", "adjudicated"):
        n_err = sum(not r[truth] for r in b2["rows"])
        p(f"  truth: {truth} ({n_err} wrong fields of {len(b2['rows'])})")
        p(f"    {'combination':<20}{'to review':>17}{'caught':>8}{'escaped':>9}   escaped by segment")
        for t, rules in COMBOS:
            e = evaluate(b2["rows"], t, rules, truth, segs)
            p(f"    {combo_name(t, rules):<20}{pct(e['sent'], e['n']):>17}{e['caught']:>8}{len(e['escaped']):>9}   "
              + " ".join(f"{s} {e['by_seg'][s]}" for s in segs))
        p()
    e1 = evaluate(b1["rows"], *BEST1, "adjudicated", b1["segments"])
    e2 = evaluate(b2["rows"], *BEST1, "adjudicated", segs)
    best2 = best_combo(b2["rows"], segs)
    eb = evaluate(b2["rows"], *best2, "adjudicated", segs)
    p(f"  Frozen best from batch 1: {combo_name(*BEST1)}")
    p(f"    batch 1: {pct(e1['sent'], e1['n'])} reviewed, {len(e1['escaped'])} real error(s) escaped")
    p(f"    batch 2: {pct(e2['sent'], e2['n'])} reviewed, {len(e2['escaped'])} real error(s) escaped: "
      + (", ".join(f"{r['file']} {r['segment']} {r['field']} (conf {r['conf']})" for r in e2["escaped"]) or "none"))
    p(f"  Best on batch 2 by the same frozen criterion: {combo_name(*best2)} "
      f"({pct(eb['sent'], eb['n'])} reviewed, {len(eb['escaped'])} escaped) -> "
      f"{'still the best' if best2 == BEST1 else 'NOT the same as batch 1'}")
    p()
    return best2


def section_noisy_b(b2):
    p("D) NOISY_B (new damage: dropped / doubled / swapped digit in the invoice number)")
    rows = [r for r in b2["rows"] if r["segment"] == "noisy_b"]
    if not rows:
        p("  no noisy_b segment")
        return {}
    inv = [r for r in rows if r["field"] == "invoice_number"]
    p(f"  {'file':<10}{'damage':<8}{'2nd print':<10}{'true':<11}{'printed':<11}{'model':<11}{'ok':<4}"
      f"{'conf':>5}  {'r3':<4}{'r4':<4}routed under {combo_name(*BEST1)}")
    summary = {}
    for r in inv:
        first, second = printed_numbers(b2["texts"][r["file"]])
        kind = damage_kind(r["expected"], first)
        second_ok = second == r["expected"]
        p(f"  {r['file']:<10}{kind:<8}{'correct' if second_ok else 'damaged':<10}{r['expected']:<11}{first:<11}"
          f"{str(r['got']):<11}{'yes' if r['strict'] else 'NO':<4}{str(r['conf']):>5}  "
          f"{'y' if r['rule3'] else '-':<4}{'y' if r['rule4'] else '-':<4}{'yes' if routed(r, *BEST1) else 'no'}")
        s = summary.setdefault((kind, second_ok), {"n": 0, "wrong": 0, "escaped": 0, "rule_fired": 0})
        s["n"] += 1
        s["wrong"] += not r["strict"]
        s["escaped"] += (not r["strict"]) and not routed(r, *BEST1)
        s["rule_fired"] += r["rule3"] or r["rule4"] or r["rule2"]
    p(f"  {'damage':<8}{'2nd print':<10}{'docs':>5}{'wrong':>7}{'escaped':>9}{'non-confidence rule fired':>28}")
    for (kind, ok), s in sorted(summary.items(), key=lambda x: (x[0][0], not x[0][1])):
        p(f"  {kind:<8}{'correct' if ok else 'damaged':<10}{s['n']:>5}{s['wrong']:>7}{s['escaped']:>9}{s['rule_fired']:>28}")
    other = [r for r in rows if r["field"] != "invoice_number" and not r["strict"]]
    p(f"  other noisy_b fields wrong: {len(other)}"
      + (" (" + ", ".join(f"{r['file']} {r['field']}" for r in other) + ")" if other else ""))
    blind = sorted({k for (k, _), s in summary.items() if s["rule_fired"] == 0})
    p(f"  The frozen rules cannot detect these damage types except through the model's own low confidence: "
      f"{', '.join(blind) or 'none'}. Rule 3 only looks for letter/digit confusion in mixed groups and the")
    p("  damaged numbers are all digits; rule 4 only sees '[illegible]' and stray characters, which noisy_b")
    p("  does not have; rule 2 checks arithmetic, not identifiers. None of the frozen rules compares the")
    p("  two printed copies of the number.")
    p()
    return summary


def section_sampling(b2, combo):
    t, rules = combo
    p(f"E) STRATIFIED SAMPLE OF AUTO-APPROVED FIELDS under the frozen best {combo_name(t, rules)}: "
      f"{SAMPLE_PER_SEGMENT} per segment, seed {SAMPLE_SEED}")
    rng = random.Random(SAMPLE_SEED)
    p(f"    {'segment':<9}{'approved':>9}{'sample err':>12}{'95% Wilson':>18}{'true err strict':>20}"
      f"{'true err adjudicated':>22}")
    for s in b2["segments"]:
        approved = [r for r in b2["rows"] if r["segment"] == s and not routed(r, t, rules)]
        sample = rng.sample(approved, min(SAMPLE_PER_SEGMENT, len(approved)))
        k = sum(not r["strict"] for r in sample)
        lo, hi = ab.wilson(k, len(sample))
        ts = sum(not r["strict"] for r in approved)
        ta = sum(not r["adjudicated"] for r in approved)
        p(f"    {s:<9}{len(approved):>9}{f'{k}/{len(sample)}':>12}{f'{lo:.1%}-{hi:.1%}':>18}"
          f"{pct(ts, len(approved)):>20}{pct(ta, len(approved)):>22}")
        wrong = [f"{r['file']}:{r['field']}" for r in sample if not r["strict"]]
        if wrong:
            p(f"             wrong in sample: {', '.join(wrong)}")
    lo, hi = ab.wilson(0, SAMPLE_PER_SEGMENT)
    p(f"  0 errors in {SAMPLE_PER_SEGMENT} still allows a true error rate up to {hi:.1%}. Telling 1% from 3% needs "
      f"about {ab.n_to_separate(0.01, 0.03)} fields per segment.")
    p()


def section_conclusion(b1, b2, best2, nb_summary):
    p("CONCLUSION")
    segs1, segs2 = b1["segments"], b2["segments"]
    old2 = [r for r in b2["rows"] if r["segment"] != "noisy_b"]
    held, failed = [], []

    def verdict(ok, text):
        (held if ok else failed).append(text)

    perfect1 = [s for s in segs1 if acc(b1["rows"], "adjudicated", s)[0] == acc(b1["rows"], "adjudicated", s)[1]]
    perfect2 = [s for s in segs1 if acc(b2["rows"], "adjudicated", s)[0] == acc(b2["rows"], "adjudicated", s)[1]]
    verdict(set(perfect1) <= set(perfect2),
            f"segments fully correct after adjudication: batch 1 {', '.join(perfect1) or 'none'}; "
            f"batch 2 {', '.join(perfect2) or 'none'}")
    alone_ok2 = [t for t, rules in COMBOS if not rules and
                 not evaluate(old2, t, rules, "adjudicated", segs1)["escaped"]]
    verdict(not alone_ok2, "no confidence threshold alone was enough (batch 2, original four segments)"
            if not alone_ok2 else f"confidence alone was enough on batch 2's original segments at T = {alone_ok2}")
    esc_old = evaluate(old2, *BEST1, "adjudicated", segs1)["escaped"]
    verdict(not esc_old, f"{combo_name(*BEST1)} let {len(esc_old)} real error(s) through on the four original segments")
    esc_all = evaluate(b2["rows"], *BEST1, "adjudicated", segs2)["escaped"]
    verdict(not esc_all, f"{combo_name(*BEST1)} let {len(esc_all)} real error(s) through on all of batch 2 including noisy_b")
    verdict(best2 == BEST1, f"the best combination by the frozen criterion on batch 2 is {combo_name(*best2)}")

    def gains(rows, segs):
        return {k: sum(len(evaluate(rows, t, (), "adjudicated", segs)["escaped"]) -
                       len(evaluate(rows, t, (k,), "adjudicated", segs)["escaped"]) for t in (70, 80, 90, 95))
                for k in (2, 3, 4)}
    g1, g2 = gains(b1["rows"], segs1), gains(b2["rows"], segs2)
    top1 = max(g1, key=lambda k: (g1[k], -k)); top2 = max(g2, key=lambda k: (g2[k], -k))
    verdict(g2[top1] == max(g2.values()),
            f"rule that removed most escapes: batch 1 rule {top1} ({g1}), batch 2 rule {top2} ({g2})")
    c1 = dict((l, (n, k)) for l, n, k in bucket_counts([r for r in b1["rows"] if r["field"] in SCALAR]))
    c2 = dict((l, (n, k)) for l, n, k in bucket_counts([r for r in b2["rows"] if r["field"] in SCALAR]))
    a1 = c1["95+"][1] / c1["95+"][0]; a2 = c2["95+"][1] / c2["95+"][0]
    verdict(a2 >= 0.98, f"confidence 95+ accuracy: batch 1 {a1:.1%}, batch 2 {a2:.1%}")

    p("  Held up on new documents:")
    for h in held:
        p(f"    + {h}")
    p("  Did not hold up:")
    for f in failed or ["(nothing)"]:
        p(f"    - {f}")
    p("  What the frozen rules missed (real errors auto-approved under the frozen best):")
    for r in esc_all or []:
        p(f"    {r['file']} {r['segment']} {r['field']}: expected {show(r['expected'])}, "
          f"got {show(r['got'])} (conf {r['conf']})")
    if not esc_all:
        p("    nothing")
    n_real = sum(not r["adjudicated"] for r in b2["rows"])
    p(f"  Caveat: batch 2 has {n_real} real errors in {len(b2['rows'])} fields, from one run of one generator.")
    p("  Proposed changes (NOT applied; they would need a fresh held-out batch to test):")
    if any(s["wrong"] for s in nb_summary.values()):
        p("    1. Rule 5, repeated-identifier check: when the document prints the invoice number more than once,")
        p("       route invoice_number if the copies differ. It would catch damage where the second copy is clean.")
        p("    2. Rule 6, identifier format check: route invoice_number when its shape (digit count per group)")
        p("       differs from that supplier's previous invoices. Catches dropped and doubled digits, not swaps.")
        p("    3. A swapped pair printed identically everywhere cannot be detected from the page at all; only")
        p("       an outside source (PO match, supplier statement, ERP lookup) can catch it.")
    else:
        p("    none needed by these results")


def newest(pattern):
    runs = sorted(RUNS.glob(pattern))
    if not runs:
        raise SystemExit(f"no {pattern} in runs/")
    return runs[-1]


def main():
    check_frozen_matches_code()
    b1 = analyse(ROOT / "batch", newest("batch-*.json"))
    b2 = analyse(ROOT / "batch2", newest("batch2/batch-*.json"))
    p("HELD-OUT TEST OF FROZEN ROUTING RULES")
    p()
    provenance(b1, b2)
    section_accuracy(b1, b2)
    section_calibration(b1, b2)
    best2 = section_routing(b1, b2)
    nb = section_noisy_b(b2)
    section_sampling(b2, BEST1)
    section_conclusion(b1, b2, best2, nb)
    out = RUNS / f"heldout-{datetime.now().strftime('%Y%m%d-%H%M%S')}.txt"
    out.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    print(f"\nSaved to {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
