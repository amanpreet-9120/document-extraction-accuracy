"""Check the quotes in a contract extraction run against the contract texts (no model).

A quote is VERIFIED when it appears in the contract verbatim after collapsing runs of
whitespace to one space (case sensitive; no other normalisation) and at least one occurrence
sits inside the section the extraction cites for it (or a subsection of it).
NOT-FOUND: the quote is not in the contract. WRONG-SECTION: it is in the contract, but not
inside the cited section (or no section is cited). Null/empty quotes are counted as "no quote".

Section citations are read as their number, so "Section 3.2", "Article 16", "clause 14.1"
and "14.1." are read as 3.2, 16 and 14.1. A lettered paragraph keeps its letter:
"Article 8(c)" and "8 (C)" are read as 8(c); a quote in 8(c) is inside a citation of 8.

Termination has lists: each quote must sit inside one of the cited termination sections.

Usage: python3 check_quotes.py [RUN_DIR] [--contracts DIR]   (default: latest runs/contracts-*)
Exit 1 on any not-found or wrong-section quote.
"""
import argparse
import json
import re
import sys
from pathlib import Path

from check_contract_keys import ARTICLE_STYLE, markers, section_at

ROOT = Path(__file__).resolve().parent
SINGLE = ("governing_law", "liability_cap", "auto_renewal", "confidentiality")


def norm_section(s):
    """'Section 3.2' -> '3.2'; '14.1.' -> '14.1'; None stays None; no number -> stripped text."""
    if s is None:
        return None
    m = re.search(r"\d+(?:\.\d+)*(?:\s*\([a-zA-Z]\))?", str(s))
    return re.sub(r"\s+", "", m.group(0)).lower() if m else str(s).strip() or None


def collapse(text):
    """Collapse whitespace runs to one space; return (collapsed, map collapsed index -> original index)."""
    out, idx, prev_ws = [], [], False
    for i, ch in enumerate(text):
        if ch.isspace():
            if not prev_ws:
                out.append(" "), idx.append(i)
            prev_ws = True
        else:
            out.append(ch), idx.append(i)
            prev_ws = False
    return "".join(out), idx


def inside(found_at, cited):
    return found_at is not None and (found_at == cited or found_at.startswith((cited + ".", cited + "(")))


def check_quote(text, marks, quote, cited_sections):
    """Return (status, detail). status in verified | not-found | wrong-section."""
    flat, idx = collapse(text)
    q = collapse(quote.strip())[0]
    starts = [m.start() for m in re.finditer(re.escape(q), flat)]
    if not starts:
        return "not-found", ""
    found = [section_at(marks, idx[s]) for s in starts]
    cited = [c for c in cited_sections if c]
    if any(inside(f, c) for f in found for c in cited):
        return "verified", ""
    return "wrong-section", f"found in {sorted(set(map(str, found)))}, cited {cited or 'none'}"


def quotes_of(extraction):
    """Yield (field, quote, [cited sections])."""
    for g in SINGLE:
        e = extraction.get(g) or {}
        yield g, e.get("quote"), [norm_section(e.get("section"))]
    t = extraction.get("termination") or {}
    secs = [norm_section(s) for s in t.get("sections") or []]
    for q in t.get("quotes") or []:
        yield "termination", q, secs


def check_run(run_dir, contracts_dir):
    """Return {contract: {"verified": n, "not-found": n, "wrong-section": n, "no quote": n, "problems": [...]}}."""
    report = {}
    for f in sorted(Path(run_dir).glob("C*.json")):
        c = f.stem
        extraction = json.loads(f.read_text())["extraction"]
        text = (Path(contracts_dir) / f"{c}.txt").read_text()
        marks = markers(text, c in ARTICLE_STYLE)
        r = {"verified": 0, "not-found": 0, "wrong-section": 0, "no quote": 0, "problems": []}
        for field, q, cited in quotes_of(extraction):
            if not q or not q.strip():
                r["no quote"] += 1
                continue
            status, detail = check_quote(text, marks, q, cited)
            r[status] += 1
            if status != "verified":
                r["problems"].append(f"{status.upper()}  {field}: {q!r}" + (f"  ({detail})" if detail else ""))
        report[c] = r
    return report


def print_report(report):
    bad = 0
    for c, r in report.items():
        print(f"{c}  verified {r['verified']}  not-found {r['not-found']}  wrong-section {r['wrong-section']}"
              f"  no quote {r['no quote']}")
        for p in r["problems"]:
            print(f"    {p}")
        bad += r["not-found"] + r["wrong-section"]
    tot = {k: sum(r[k] for r in report.values()) for k in ("verified", "not-found", "wrong-section", "no quote")}
    print(f"QUOTES: verified {tot['verified']}, not-found {tot['not-found']}, "
          f"wrong-section {tot['wrong-section']}, no quote {tot['no quote']}")
    return bad


def latest_run():
    runs = sorted((ROOT / "runs").glob("contracts-*"))
    if not runs:
        raise SystemExit("no runs/contracts-* directory found")
    return runs[-1]


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir", nargs="?")
    ap.add_argument("--contracts", default=str(ROOT / "contracts"))
    a = ap.parse_args(argv)
    run_dir = Path(a.run_dir) if a.run_dir else latest_run()
    print(f"Quote check: {run_dir}")
    return 1 if print_report(check_run(run_dir, a.contracts)) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
