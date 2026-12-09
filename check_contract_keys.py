"""Verify the contract test pack in contracts/ (no model involved).

Per contract C1..C6:
  * the key in keys/Cn.json matches the required format
  * the key equals the brief (BRIEF below, transcribed from the session brief)
  * every fact snippet (FACTS below) appears verbatim in the text, inside the
    section the brief names; decoy snippets too
  * every non-null scalar key value (number, currency, law, basis) appears in
    the snippet that supports it
  * every section number cited by the key exists in the text
  * no decoy section is cited by the key
  * banned words are absent (C2, C3, C4)
  * 300-450 words; has an Effective Date and at least two signature lines

Usage: python check_contract_keys.py [--dir PATH]   (default: contracts/)
Prints one PASS/FAIL line per check and a score; exits 1 on any failure.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# ---- The brief: expected key per contract -------------------------------
def key(gl, term, cap, ren, conf):
    return {
        "governing_law": dict(zip(("value", "section"), gl)),
        "termination": dict(zip(("for_convenience", "notice_days", "sections"), term)),
        "liability_cap": dict(zip(("has_cap", "amount", "currency", "basis", "section"), cap)),
        "auto_renewal": dict(zip(("auto_renews", "renewal_term_months", "opt_out_notice_days", "section"), ren)),
        "confidentiality": dict(zip(("term_years", "section"), conf)),
    }

BRIEF = {
    "C1": key(("England and Wales", "14.1"), (True, 60, ["11.2"]),
              (True, 250000, "GBP", "aggregate", "9.1"), (True, 12, 90, "2.3"), (5, "8.1")),
    "C2": key((None, None), (True, 30, ["10.1"]),
              (True, None, None, "fees paid in the 6 months before the claim", "9.2"),
              (False, None, None, "3.1"), (3, "7.1")),
    "C3": key(("Scotland", "13"), (None, None, []),
              (True, 100000, "GBP", None, "10"), (False, None, None, None), (10, "6")),
    "C4": key(("Northern Ireland", "15"), (True, 90, ["12.1"]),
              (False, None, None, None, None), (True, 24, 120, "4"), (2, "8")),
    "C5": key(("Republic of Ireland", "18"), (True, 75, ["12.1", "12.2"]),
              (True, 1000000, "EUR", None, "10.3"), (False, None, None, "3"), (4, "9.2")),
    "C6": key(("State of New York", "16"), (True, 120, ["13.1"]),
              (True, 500000, "USD", None, "12.1"), (True, 12, 60, "3.2"), (7, "9.1")),
}

# ---- Facts: (label, exact snippet, section or None, key fields shown in it, kind)
# kind: "fact" | "decoy" | "party" (party names match case-insensitively)
GL, TN, CAP = "governing_law.value", "termination.notice_days", "liability_cap"
FACTS = {
    "C1": [
        ("party supplier", "Harlow Print Ltd", None, [], "party"),
        ("party customer", "Marlowe Retail Ltd", None, [], "party"),
        ("governing law", "governed by the laws of England and Wales", "14.1", [GL], "fact"),
        ("termination", "may terminate this Agreement for convenience on 60 days' written notice", "11.2", [TN], "fact"),
        ("liability cap", "aggregate liability under or in connection with this Agreement is capped at GBP 250,000", "9.1",
         [f"{CAP}.amount", f"{CAP}.currency", f"{CAP}.basis"], "fact"),
        ("auto renewal", "renews automatically for further 12-month terms unless either party gives at least 90 days' written notice", "2.3",
         ["auto_renewal.renewal_term_months", "auto_renewal.opt_out_notice_days"], "fact"),
        ("confidentiality", "lasts for 5 years from the date of disclosure", "8.1", ["confidentiality.term_years"], "fact"),
        ("decoy payment days", "Invoices are payable within 30 days of the invoice date", "6.2", [], "decoy"),
    ],
    "C2": [
        ("party", "Tidewater Freight Ltd", None, [], "party"),
        ("party", "Orchard Foods Ltd", None, [], "party"),
        ("termination", "may terminate this Agreement for convenience by giving the other at least 30 days' written notice", "10.1", [TN], "fact"),
        ("liability cap basis", "limited to the fees paid in the 6 months before the claim", "9.2", [f"{CAP}.basis"], "fact"),
        ("fixed term, no renewal",
         "fixed term of 24 months from 1 June 2026. It does not renew automatically. Any extension needs a written agreement signed by both parties.",
         "3.1", [], "fact"),
        ("confidentiality", "for 3 years after it ends", "7.1", ["confidentiality.term_years"], "fact"),
    ],
    "C3": [
        ("party", "Fennick Software Ltd", None, [], "party"),
        ("party", "Cobalt Dental Group", None, [], "party"),
        ("governing law", "governed by the law of Scotland", "13", [GL], "fact"),
        ("duration only", "starts on 1 May 2026 and continues until the Services are completed", "2", [], "fact"),
        ("liability cap", "capped at GBP 100,000", "10", [f"{CAP}.amount", f"{CAP}.currency"], "fact"),
        ("confidentiality", "secret for 10 years after the date of disclosure", "6", ["confidentiality.term_years"], "fact"),
    ],
    "C4": [
        ("party", "Ashgrove Cleaning Services Ltd", None, [], "party"),
        ("party", "Pelham Housing Trust", None, [], "party"),
        ("governing law", "governed by the law of Northern Ireland", "15", [GL], "fact"),
        ("termination", "may terminate this Contract for convenience by giving the other party 90 days' written notice", "12.1", [TN], "fact"),
        ("exclusion, not a cap", "Neither party is liable to the other for any indirect or consequential loss", "9.1", [], "fact"),
        ("carve-out, not a cap",
         "Nothing in this Contract limits or excludes either party's liability for death or personal injury caused by negligence, or for fraud",
         "9.2", [], "fact"),
        ("auto renewal", "renews automatically for further 24-month terms unless either party gives at least 120 days' written notice", "4",
         ["auto_renewal.renewal_term_months", "auto_renewal.opt_out_notice_days"], "fact"),
        ("confidentiality", "for 2 years after the Contract ends", "8", ["confidentiality.term_years"], "fact"),
    ],
    "C5": [
        ("party", "Wexcombe Analytics Ltd", None, [], "party"),
        ("party", "Northgate Credit Union", None, [], "party"),
        ("governing law", "governed by the laws of the Republic of Ireland", "18", [GL], "fact"),
        ("termination right", "Either party may terminate this Agreement for convenience.", "12.1", [], "fact"),
        ("termination notice", "Notice of termination under clause 12.1 must be given in writing at least 75 days before the termination date.", "12.2", [TN], "fact"),
        ("decoy cure period", "fails to remedy it within 30 days of written notice", "12.3", [], "decoy"),
        ("liability cap", "capped at EUR 1,000,000", "10.3", [f"{CAP}.amount", f"{CAP}.currency"], "fact"),
        ("fixed term, no renewal", "fixed term of 36 months from the Effective Date and does not renew automatically", "3", [], "fact"),
        ("confidentiality", "continue for 4 years after this Agreement ends", "9.2", ["confidentiality.term_years"], "fact"),
    ],
    "C6": [
        ("party", "Larkspur Design Inc.", None, [], "party"),
        ("party", "Meridian Outdoor Co.", None, [], "party"),
        ("governing law",
         "construed in accordance with the laws of the State of New York, USA, without regard to conflict-of-laws principles",
         "16", [GL], "fact"),
        ("termination", "may terminate this Agreement for convenience upon 120 days' notice", "13.1", [TN], "fact"),
        ("decoy insolvency", "terminate this Agreement immediately if the other party becomes insolvent", "13.2", [], "decoy"),
        ("liability cap", "shall not exceed USD 500,000", "12.1", [f"{CAP}.amount", f"{CAP}.currency"], "fact"),
        ("renewal heading", "Article 3 - Term", "3", [], "fact"),
        ("auto renewal", "renews automatically for successive 12-month terms unless either party gives at least 60 days' notice of non-renewal", "3.2",
         ["auto_renewal.renewal_term_months", "auto_renewal.opt_out_notice_days"], "fact"),
        ("confidentiality", "for a period of seven (7) years", "9.1", ["confidentiality.term_years"], "fact"),
    ],
}

MONEY = r"£|€|\$|\bGBP\b|\bEUR\b|\bUSD\b"
BANNED = {  # case-insensitive substrings (regex for the monetary check)
    "C2": ["law", "governed", "jurisdiction", "court", "tribunal"],
    "C3": ["terminate", "termination", "cancel", "right to end"],
    "C4": ["cap", "shall not exceed", "aggregate liability", ("monetary amount", MONEY)],
}
ARTICLE_STYLE = {"C6"}
MIN_WORDS, MAX_WORDS = 300, 450

# ---- Format ---------------------------------------------------------------
def is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)

def is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)

def opt(pred):
    return lambda x: x is None or pred(x)

S = lambda x: isinstance(x, str)
SCHEMA = {
    "governing_law": {"value": opt(S), "section": opt(S)},
    "termination": {"for_convenience": opt(lambda x: isinstance(x, bool)), "notice_days": opt(is_int),
                    "sections": lambda x: isinstance(x, list) and all(map(S, x))},
    "liability_cap": {"has_cap": lambda x: isinstance(x, bool), "amount": opt(is_num), "currency": opt(S),
                      "basis": opt(S), "section": opt(S)},
    "auto_renewal": {"auto_renews": lambda x: isinstance(x, bool), "renewal_term_months": opt(is_int),
                     "opt_out_notice_days": opt(is_int), "section": opt(S)},
    "confidentiality": {"term_years": opt(is_int), "section": opt(S)},
}

def format_problems(k):
    if not isinstance(k, dict) or set(k) != set(SCHEMA):
        return [f"top-level keys {sorted(k) if isinstance(k, dict) else type(k).__name__} != {sorted(SCHEMA)}"]
    out = []
    for grp, fields in SCHEMA.items():
        if not isinstance(k[grp], dict) or set(k[grp]) != set(fields):
            out.append(f"{grp}: fields {sorted(k[grp]) if isinstance(k[grp], dict) else k[grp]!r} != {sorted(fields)}")
            continue
        out += [f"{grp}.{f}={k[grp][f]!r} has wrong type" for f, ok in fields.items() if not ok(k[grp][f])]
    return out

def diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for f in sorted(set(a) | set(b)) for d in diff(a.get(f, "<missing>"), b.get(f, "<missing>"), f"{path}.{f}".lstrip("."))]
    same = a == b and type(a) is type(b) or (is_num(a) and is_num(b) and a == b)
    return [] if same else [f"{path}: key {a!r} != brief {b!r}"]

def get(k, path):
    grp, f = path.split(".")
    return k.get(grp, {}).get(f) if isinstance(k.get(grp), dict) else None

def key_sections(k):
    secs = [get(k, f"{g}.section") for g in ("governing_law", "liability_cap", "auto_renewal", "confidentiality")]
    t = k.get("termination", {})
    secs += t.get("sections", []) if isinstance(t, dict) and isinstance(t.get("sections"), list) else []
    return [s for s in secs if s]

# ---- Text helpers -----------------------------------------------------------
def markers(text, article_style):
    pats = [r"^Article (\d+)\b", r"^Section (\d+\.\d+)\b"] if article_style else [r"^(\d+)\.\s", r"^(\d+\.\d+)\s"]
    found = [(m.start(), m.group(1)) for p in pats for m in re.finditer(p, text, re.M)]
    return sorted(found)

def section_at(marks, pos):
    prev = [s for p, s in marks if p <= pos]
    return prev[-1] if prev else None

def renders(value, snippet):
    if is_num(value):
        forms = {str(value), f"{value:,}"} if is_int(value) else {str(value), f"{value:,.2f}"}
        return any(re.search(rf"(?<![\d,.]){re.escape(f)}(?![\d,])", snippet) for f in forms)
    return str(value) in snippet

# ---- Main -------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(ROOT / "contracts"))
    base = Path(ap.parse_args().dir)
    results = []

    def rec(ok, name, detail=""):
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  -- {detail}" if detail and not ok else ""))

    for c in sorted(BRIEF):
        tp, kp = base / f"{c}.txt", base / "keys" / f"{c}.json"
        if not tp.exists() or not kp.exists():
            rec(False, f"{c} files exist", f"missing {tp if not tp.exists() else kp}")
            continue
        text = tp.read_text()
        try:
            k = json.loads(kp.read_text())
        except json.JSONDecodeError as e:
            rec(False, f"{c} key parses", str(e))
            continue

        fp = format_problems(k)
        rec(not fp, f"{c} key format", "; ".join(fp))
        if fp:
            continue
        d = diff(k, BRIEF[c])
        rec(not d, f"{c} key matches brief", "; ".join(d))

        marks = markers(text, c in ARTICLE_STYLE)
        present = {s for _, s in marks}
        for label, snip, sec, fields, kind in FACTS[c]:
            hay, needle = (text.lower(), snip.lower()) if kind == "party" else (text, snip)
            label = snip if kind == "party" else label
            pos = hay.find(needle)
            where = f" in {sec}" if sec else ""
            if pos < 0:
                rec(False, f"{c} {kind} '{label}' present{where}", f"snippet not found: {snip!r}")
                continue
            at = section_at(marks, pos)
            ok = sec is None or at == sec or (at or "").startswith(sec + ".")
            rec(ok, f"{c} {kind} '{label}' present{where}", f"found under section {at}")
            for f in fields:
                v = get(k, f)
                if v is None or isinstance(v, bool):
                    continue
                rec(renders(v, snip), f"{c} key {f}={v!r} shown in '{label}' snippet", f"{v!r} not in {snip!r}")

        cited = key_sections(k)
        missing = [s for s in cited if s not in present]
        rec(not missing, f"{c} key sections exist in text {cited}", f"not found: {missing}")
        decoys = {sec for _, _, sec, _, kind in FACTS[c] if kind == "decoy"}
        bad = sorted(decoys & set(cited))
        if decoys:
            rec(not bad, f"{c} key cites no decoy section {sorted(decoys)}", f"cites {bad}")

        for b in BANNED.get(c, []):
            name, pat = (b if isinstance(b, tuple) else (b, re.escape(b)))
            hits = [m.group(0) for m in re.finditer(pat, text, re.I)]
            rec(not hits, f"{c} banned '{name}' absent", f"found {hits[:3]}")

        n = len(text.split())
        rec(MIN_WORDS <= n <= MAX_WORDS, f"{c} word count {n} in {MIN_WORDS}-{MAX_WORDS}")
        rec("Effective Date" in text, f"{c} has an Effective Date")
        sig = len(re.findall(r"[_.]{10,}", text))
        rec(sig >= 2, f"{c} has signature lines ({sig})")

    passed = sum(results)
    print(f"\nSCORE: {passed}/{len(results)} checks passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
