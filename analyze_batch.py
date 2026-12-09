"""Calibration, review-routing and sampling analysis of a batch run. No model calls.

Usage:
    python3 analyze_batch.py                         # newest runs/batch-*.json
    python3 analyze_batch.py runs/batch-<stamp>.json

Reads the run, batch/expected/, batch/docs/ and adjudication.json. Prints everything and
saves the same text to runs/analysis-<timestamp>.txt.

Truth
  strict       as keyed (score_batch.py's outcome: ok / fabrication / miss / wrong)
  adjudicated  strict, but a (file, field) listed in adjudication.json with decision
               accept_model_reading counts as correct

Routing units: all 13 scored fields of all 40 documents (520). Confidence per field:
  scalar fields          their own confidence
  line_items             the lowest line confidence (none if the model returned no lines)
  calculated_total,      derived, so they take the lowest confidence of their inputs
  conflict_detected      (line confidences, tax, total)
A field with no confidence cannot trigger the confidence rule.
"""
import json
import math
import random
import re
import sys
from datetime import date, datetime
from pathlib import Path

from score import FIELDS
from score_batch import SCALAR, flatten, outcome

ROOT = Path(__file__).resolve().parent
BATCH = ROOT / "batch"
RUNS = ROOT / "runs"
SEGMENTS = ["clean", "noisy", "foreign", "sparse"]
THRESHOLDS = [70, 80, 90, 95]
BUCKETS = [("under 70", 0, 69), ("70-84", 70, 84), ("85-89", 85, 89), ("90-94", 90, 94), ("95+", 95, 100)]
MONEY_FIELDS = ["line_items", "subtotal", "tax", "total", "calculated_total", "conflict_detected"]

# Rule 3: characters a scanner confuses with a character of the other kind (letter vs digit).
CONFUSABLE_CHARS = set("O0Il1S5B8Z2G6")
# Rule 4: a "stray" character is any non-alphanumeric, non-whitespace character outside the
# ordinary punctuation of invoices. The share is stray characters / non-whitespace characters.
ORDINARY_PUNCT = set(".,:-/()$€£%&@#'·+*")
STRAY_SHARE_LIMIT = 0.005   # more than 0.5% stray characters sends the document to review

SAMPLE_SEED = 7
SAMPLE_PER_SEGMENT = 6

lines_out = []


def p(text=""):
    print(text)
    lines_out.append(text)


# --------------------------------------------------------------------------- loading

def newest_run():
    runs = sorted(RUNS.glob("batch-*.json"))
    if not runs:
        raise SystemExit("no runs/batch-*.json found")
    return runs[-1]


def load(run_path):
    run = json.loads(run_path.read_text())
    keys = {q.name.replace(".json", ".txt"): json.loads(q.read_text())
            for q in sorted((BATCH / "expected").glob("b_*.json"))}
    segment = json.loads((BATCH / "segments.json").read_text())
    texts = {q.name: q.read_text(encoding="utf-8") for q in sorted((BATCH / "docs").glob("b_*.txt"))}
    adj = json.loads((ROOT / "adjudication.json").read_text())
    accepted = {(c["file"], c["field"]) for c in adj["cases"] if c["decision"] == "accept_model_reading"}
    return run, keys, segment, texts, accepted


def build_rows(run, keys, segment, accepted):
    """One row per (file, field) with values, confidence and both truths."""
    rows = []
    for name, key in keys.items():
        res = (run["documents"].get(name) or {}).get("result")
        values, conf = flatten(res) if res else ({}, {})
        if res:
            line_c = conf["line_items"]
            conf["line_items"] = min(line_c) if line_c else None
            inputs = line_c + [conf["tax"], conf["total"]]
            conf["calculated_total"] = conf["conflict_detected"] = min(inputs)
        for f in FIELDS:
            got = values.get(f)
            out = outcome(f, key[f], got) if res else ("ok" if key[f] is None else "miss")
            strict_ok = out == "ok"
            rows.append({
                "file": name, "segment": segment[name], "field": f, "expected": key[f], "got": got,
                "conf": conf.get(f), "outcome": out, "strict": strict_ok,
                "adjudicated": strict_ok or (name, f) in accepted,
            })
    return rows


# --------------------------------------------------------------------------- production rules (no key)

def iso_ok(s):
    try:
        return date.fromisoformat(s).isoformat() == s
    except (TypeError, ValueError):
        return False


def code_check_fields(res):
    """Rule 2. Return the set of fields a failed code check sends to review, with reasons."""
    fields, reasons = set(), []
    lines = res["line_items"]
    tax, total = res["tax"]["value"], res["total"]["value"]
    if total is not None:
        calc = round(sum(l["amount"] for l in lines) + (tax or 0), 2)
        if abs(calc - total) > 0.005:
            fields |= set(MONEY_FIELDS)
            reasons.append(f"lines + tax = {calc:.2f} vs total {total}")
    for i, l in enumerate(lines, 1):
        if l["quantity"] is not None and l["unit_price"] is not None and \
                abs(round(l["quantity"] * l["unit_price"], 2) - l["amount"]) > 0.005:
            fields |= set(MONEY_FIELDS)
            reasons.append(f"line {i} qty x price != amount")
    for f in ("invoice_date", "due_date"):
        v = res[f]["value"]
        if v is not None and not iso_ok(v):
            fields.add(f)
            reasons.append(f"invalid {f} {v!r}")
    if res["conflict_detected"]:
        fields |= set(MONEY_FIELDS)
        reasons.append("conflict_detected true")
    return fields, reasons


def confusion_risk(number):
    """Rule 3: a group mixing letters and digits that holds a confusable character."""
    if not number:
        return False
    for group in re.split(r"[^A-Za-z0-9]+", number):
        if any(c.isalpha() for c in group) and any(c.isdigit() for c in group) \
                and any(c in CONFUSABLE_CHARS for c in group):
            return True
    return False


def stray_share(text):
    chars = [c for c in text if not c.isspace()]
    stray = [c for c in chars if not c.isalnum() and c not in ORDINARY_PUNCT]
    return len(stray) / len(chars) if chars else 0.0


def damaged_doc(text):
    """Rule 4."""
    return "[illegible]" in text or stray_share(text) > STRAY_SHARE_LIMIT


def routing_flags(rows, run, texts):
    """Per row: which production rules fire (independent of threshold)."""
    doc_rule2, doc_rule4 = {}, {}
    for name, text in texts.items():
        res = (run["documents"].get(name) or {}).get("result")
        doc_rule2[name] = code_check_fields(res)[0] if res else set(FIELDS)
        doc_rule4[name] = damaged_doc(text)
    for r in rows:
        res = (run["documents"].get(r["file"]) or {}).get("result")
        r["rule2"] = r["field"] in doc_rule2[r["file"]]
        r["rule3"] = r["field"] == "invoice_number" and confusion_risk(r["got"]) if res else False
        r["rule4"] = doc_rule4[r["file"]]


def routed(r, t, rules):
    if r["conf"] is not None and r["conf"] < t:
        return True
    return any(r[f"rule{k}"] for k in rules)


# --------------------------------------------------------------------------- stats

def wilson(k, n, z=1.96):
    if n == 0:
        return 0.0, 1.0
    ph = k / n
    centre = (ph + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def n_to_separate(p0, p1, z_a=1.96, z_b=0.8416):
    """One-sample test of p0 vs p1, two-sided 5% level, 80% power (normal approximation)."""
    return math.ceil(((z_a * math.sqrt(p0 * (1 - p0)) + z_b * math.sqrt(p1 * (1 - p1))) / (p1 - p0)) ** 2)


def pct(n, t):
    return f"{n}/{t} ({100 * n / t:.1f}%)" if t else "0/0"


# --------------------------------------------------------------------------- report sections

def section_accuracy(rows):
    p("A) ACCURACY: STRICT (AS KEYED) VS ADJUDICATED (disputed cases counted as correct)")
    p(f"  {'scope':<10}{'strict':>20}{'adjudicated':>20}")
    for seg in SEGMENTS + [None]:
        sel = [r for r in rows if seg is None or r["segment"] == seg]
        p(f"  {seg or 'overall':<10}{pct(sum(r['strict'] for r in sel), len(sel)):>20}"
          f"{pct(sum(r['adjudicated'] for r in sel), len(sel)):>20}")
    applied = [r for r in rows if r["adjudicated"] and not r["strict"]]
    p(f"  adjudication changed {len(applied)} field(s): "
      + ", ".join(f"{r['file']} {r['field']}" for r in applied))
    p()


def calib_table(sel, title):
    p(f"  {title}")
    p(f"    {'confidence':<12}{'fields':>8}{'correct':>9}{'accuracy':>10}")
    unreliable = []
    for label, lo, hi in BUCKETS:
        b = [r for r in sel if r["conf"] is not None and lo <= r["conf"] <= hi]
        n, k = len(b), sum(r["strict"] for r in b)
        acc = f"{100 * k / n:.1f}%" if n else "-"
        flag = "  <- fewer than 10 fields: not reliable" if n < 10 else ""
        if n < 10:
            unreliable.append(label)
        p(f"    {label:<12}{n:>8}{k:>9}{acc:>10}{flag}")
    return unreliable


def section_calibration(rows):
    p("B) CALIBRATION (strict truth; scalar fields only, every one of the 40 documents)")
    scal = [r for r in rows if r["field"] in SCALAR]
    u_all = calib_table(scal, f"all 10 scalar fields ({len(scal)} fields)")
    p()
    inv = [r for r in rows if r["field"] == "invoice_number"]
    u_inv = calib_table(inv, f"invoice_number only ({len(inv)} fields)")
    p(f"  Not reliable (n < 10): all fields -> {', '.join(u_all) or 'none'}; "
      f"invoice_number -> {', '.join(u_inv) or 'none'}.")
    wrong_hi = [r for r in scal if not r["strict"] and r["conf"] is not None and r["conf"] >= 90]
    p(f"  Wrong values with confidence 90 or more: {len(wrong_hi)} "
      + "(" + ", ".join(f"{r['file']} {r['field']} {r['conf']}" for r in wrong_hi) + ")")
    p()


def evaluate(rows, t, rules, truth):
    sent = [r for r in rows if routed(r, t, rules)]
    errors = [r for r in rows if not r[truth]]
    caught = [r for r in errors if routed(r, t, rules)]
    escaped = [r for r in errors if not routed(r, t, rules)]
    by_seg = {s: sum(r["segment"] == s for r in escaped) for s in SEGMENTS}
    return {"sent": len(sent), "errors": len(errors), "caught": len(caught),
            "escaped": escaped, "by_seg": by_seg}


COMBOS = [(), (2,), (3,), (4,), (2, 3, 4)]


def combo_name(t, rules):
    return f"conf<{t}" + "".join(f" +r{k}" for k in rules)


def section_routing(rows, texts):
    p("C) REVIEW ROUTING SIMULATION (a field goes to a person if ANY rule fires)")
    p("  rule 1  model confidence below T")
    p("  rule 2  code check fails: lines + tax != total, a line qty x price != amount, an invalid")
    p("          date, or conflict_detected true. Sends the money fields (line_items, subtotal, tax,")
    p("          total, calculated_total, conflict_detected), or the invalid date field.")
    p("  rule 3  extracted invoice number has a group mixing letters and digits containing one of")
    p(f"          {' '.join(sorted(CONFUSABLE_CHARS))}. Sends invoice_number.")
    p(f"  rule 4  document text contains '[illegible]' or more than {STRAY_SHARE_LIMIT:.1%} stray characters")
    p(f"          (non-alphanumeric, non-space, not in {''.join(sorted(ORDINARY_PUNCT))}). Sends the whole document.")
    for seg in SEGMENTS:
        shares = [stray_share(texts[f]) for f in texts if rows and any(r['file'] == f and r['segment'] == seg for r in rows)]
        p(f"          stray share in {seg:<8} {min(shares):.2%} to {max(shares):.2%}")
    total = len(rows)
    fires = {k: sum(r[f"rule{k}"] for r in rows) for k in (2, 3, 4)}
    p(f"  fields flagged by each rule on its own: r2 {fires[2]}, r3 {fires[3]}, r4 {fires[4]} (of {total})")
    p()
    results = {}
    for truth in ("strict", "adjudicated"):
        n_err = sum(not r[truth] for r in rows)
        p(f"  truth: {truth} ({n_err} wrong fields of {total})")
        p(f"    {'combination':<20}{'to review':>16}{'caught':>8}{'escaped':>9}   escaped by segment")
        for t in THRESHOLDS:
            for rules in COMBOS:
                e = evaluate(rows, t, rules, truth)
                results[(truth, t, rules)] = e
                seg_s = " ".join(f"{s[:5]} {e['by_seg'][s]}" for s in SEGMENTS)
                p(f"    {combo_name(t, rules):<20}{pct(e['sent'], total):>16}"
                  f"{e['caught']:>8}{len(e['escaped']):>9}   {seg_s}")
        p()
    return results


def pick_best(results, rows):
    """Fewest real (adjudicated) escapes, then fewest fields sent to review. Strict escapes are not
    used: the extra strict errors are disputed key conventions, already adjudicated as correct."""
    cands = [(t, rules) for t in THRESHOLDS for rules in COMBOS]
    return min(cands, key=lambda c: (len(results[("adjudicated",) + c]["escaped"]),
                                     results[("adjudicated",) + c]["sent"]))


def section_sampling(rows, best):
    t, rules = best
    p(f"D) STRATIFIED SAMPLING OF AUTO-APPROVED FIELDS under {combo_name(t, rules)}")
    p("   (best = fewest real (adjudicated) escaped errors, then fewest fields sent to review)")
    p(f"   {SAMPLE_PER_SEGMENT} random fields per segment, seed {SAMPLE_SEED}, scored against the key (strict and adjudicated)")
    rng = random.Random(SAMPLE_SEED)
    p(f"    {'segment':<9}{'approved':>9}  {'sample errors':>14}  {'95% Wilson (strict)':>21}"
      f"  {'true error rate strict':>23}  {'adjudicated':>13}")
    widths = []
    for seg in SEGMENTS:
        approved = [r for r in rows if r["segment"] == seg and not routed(r, t, rules)]
        sample = rng.sample(approved, min(SAMPLE_PER_SEGMENT, len(approved)))
        k_s = sum(not r["strict"] for r in sample)
        k_a = sum(not r["adjudicated"] for r in sample)
        lo, hi = wilson(k_s, len(sample))
        widths.append(hi - lo)
        true_s = sum(not r["strict"] for r in approved)
        true_a = sum(not r["adjudicated"] for r in approved)
        p(f"    {seg:<9}{len(approved):>9}  {f'{k_s}/{len(sample)} (adj {k_a})':>14}  "
          f"{f'{lo:.1%} to {hi:.1%}':>21}  {pct(true_s, len(approved)):>23}  {pct(true_a, len(approved)):>13}")
        p("             sampled: " + ", ".join(f"{r['file']}:{r['field']}" + ("" if r["strict"] else "(WRONG)")
                                        for r in sample))
    n13 = n_to_separate(0.01, 0.03)
    n_halfwidth = math.ceil(1.96 ** 2 * 0.02 * 0.98 / 0.01 ** 2)
    p(f"  With {SAMPLE_PER_SEGMENT} fields per segment the 95% intervals are {min(widths):.0%} to {max(widths):.0%} wide:")
    p(f"  a sample of 0 errors in {SAMPLE_PER_SEGMENT} still allows an error rate up to "
      f"{wilson(0, SAMPLE_PER_SEGMENT)[1]:.0%}. That cannot separate")
    p(f"  1% from 3%. Telling a 1% error rate from 3% takes about {n13} fields per segment (two-sided 5%")
    p(f"  test, 80% power), and pinning a ~2% rate to within +/-1 point takes about {n_halfwidth}.")
    p()
    return n13


def section_conclusion(rows, results, best, n13):
    p("CONCLUSION")
    alone = {t: (len(results[("strict", t, ())]["escaped"]), len(results[("adjudicated", t, ())]["escaped"]),
                 results[("strict", t, ())]["sent"]) for t in THRESHOLDS}
    enough = [t for t in THRESHOLDS if alone[t][1] == 0]
    not_enough = [t for t in THRESHOLDS if alone[t][1] > 0]
    total = len(rows)
    for t in THRESHOLDS:
        s, a, sent = alone[t]
        p(f"  - Confidence below {t} alone: {sent}/{total} fields reviewed, {a} real (adjudicated) "
          f"error(s) escape, {s} on the strict keys.")
    if enough:
        p(f"  - A confidence threshold alone was enough on this run at T = {', '.join(map(str, enough))} "
          "(no real error escaped).")
    else:
        p("  - No confidence threshold alone was enough: real errors escaped at every T tried.")
    if not_enough:
        p(f"  - Not enough alone: T = {', '.join(map(str, not_enough))}.")
    # which single added rule removes the most escapes, summed over thresholds (adjudicated truth)
    gain = {}
    for k in (2, 3, 4):
        gain[k] = sum(len(results[("adjudicated", t, ())]["escaped"]) - len(results[("adjudicated", t, (k,))]["escaped"])
                      for t in THRESHOLDS)
    cost = {k: sum(results[("strict", t, (k,))]["sent"] - results[("strict", t, ())]["sent"] for t in THRESHOLDS)
            for k in (2, 3, 4)}
    top = max(gain, key=lambda k: (gain[k], -cost[k]))
    names = {2: "code checks (rule 2)", 3: "the invoice-number confusion check (rule 3)",
             4: "the damaged-scan check (rule 4)"}
    p(f"  - Added to the confidence rule, {names[top]} helped most: {gain[top]} fewer escaped errors summed "
      f"over the four thresholds (rule 2: {gain[2]}, rule 3: {gain[3]}, rule 4: {gain[4]}; extra fields "
      f"reviewed summed over thresholds: {cost[2]}, {cost[3]}, {cost[4]}).")
    t, rules = best
    e = results[("adjudicated", t, rules)]
    p(f"  - Best combination found: {combo_name(t, rules)}, sending {pct(e['sent'], total)} of fields to review "
      f"with {len(e['escaped'])} real error(s) escaping.")
    real = [r for r in rows if not r["adjudicated"]]
    kinds = sorted({r["field"] for r in real})
    segs = sorted({r["segment"] for r in real})
    p(f"  - What these numbers cannot show: there are only {len(real)} real errors (field(s): {', '.join(kinds)}; "
      f"segment(s): {', '.join(segs)}; {len({r['file'] for r in real})} documents)")
    p(f"    in {total} fields from one run of 40 synthetic documents made by one generator. A rule")
    p("    that 'catches every error' here has been tested on a handful of failures, confidence values vary")
    p("    between runs, and real scans will fail in ways this generator does not produce. Proving an")
    p(f"    auto-approval error rate near 1% needs hundreds of reviewed fields per segment (about {n13}).")


def main(argv):
    run_path = Path(argv[0]) if argv else newest_run()
    run, keys, segment, texts, accepted = load(run_path)
    rows = build_rows(run, keys, segment, accepted)
    routing_flags(rows, run, texts)
    p(f"Run: {run_path.relative_to(ROOT) if run_path.is_relative_to(ROOT) else run_path}")
    p(f"Adjudication: {len(accepted)} accepted case(s) from adjudication.json")
    p()
    section_accuracy(rows)
    section_calibration(rows)
    results = section_routing(rows, texts)
    best = pick_best(results, rows)
    n13 = section_sampling(rows, best)
    section_conclusion(rows, results, best, n13)

    out = RUNS / f"analysis-{datetime.now().strftime('%Y%m%d-%H%M%S')}.txt"
    out.write_text("\n".join(lines_out) + "\n", encoding="utf-8")
    print(f"\nSaved to {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
