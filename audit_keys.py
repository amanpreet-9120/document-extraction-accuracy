"""Audit invoice answer keys (expected/doc_NN.json) against their document text (docs/doc_NN.txt).

No model is called. Every check is plain text matching on the document.

Usage:
    python3 audit_keys.py                 # the older keys (created in commit f065158)
    python3 audit_keys.py --others        # every other invoice key in expected/
    python3 audit_keys.py --all           # both
    python3 audit_keys.py --key K.json --doc D.txt   # one key against one document

"Older" keys: `git log --follow` shows that expected/doc_01, 02, 04, 05, 06, 08, 09 and 10
were created in f065158 (session 1). Commit 53b51e5 only added calculated_total and
conflict_detected to them and reformatted numbers (42.50 -> 42.5); no extracted value changed.
check_keys.py checks internal arithmetic only, never the document text.

Checks per key (the derived fields calculated_total / conflict_detected are left to check_keys.py):
  * strings (invoice_number, supplier_name, po_number, payment_terms, line descriptions)
    appear in the document after collapsing whitespace
  * money (subtotal, tax, total, unit_price, amount) appears in some printed form
    (thousands separators, decimal comma, trailing zeros, currency symbols ignored);
    subtotal / tax / total must sit on a line with a matching label
  * dates (invoice_date, due_date) match a date printed in the document, in any of the
    formats it uses, that converts to the ISO date in the key
  * currency matches a code or symbol printed in the document
  * quantities appear on the line(s) of the item they belong to
  * null means the document does not state the field: a null is flagged where a labelled
    value is printed; a value is flagged where the document does not print it

Result marks:
  PASS   found exactly as required
  PASS~  found only with a qualification (case differs, stated in words, printed but not on
         the item's line); shown with the evidence so it can be judged
  FAIL   not found; the key value is shown next to the nearest text in the document
"""
import argparse
import json
import re
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXPECTED = ROOT / "expected"
DOCS = ROOT / "docs"
OLDER = ["doc_01", "doc_02", "doc_04", "doc_05", "doc_06", "doc_08", "doc_09", "doc_10"]

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], 1)}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())})
MONTHS["sept"] = 9
MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))

SYMBOLS = {"$": "USD", "£": "GBP", "€": "EUR"}
CODES = ["USD", "EUR", "GBP", "CAD", "AUD", "CHF", "JPY", "NZD", "SEK", "NOK", "DKK"]

LABELS = {
    "po_number": r"\b(p\.?\s?o\.?(?!\s*box)\b|purchase order|bestell\w*|bon de commande|inkooporder\w*|customer ref)",
    "due_date": r"(due date|payment due|pay by|fällig|échéance|vervaldatum|\bdue\b)",
    "invoice_date": r"\b(date|datum|issued|dated)\b",
    "subtotal": r"(sub\s?total|net amount|net total|nettobetrag|zwischensumme|total ht|subtotaal|before tax)",
    "tax": r"\b(tax|vat|mwst|tva|btw|gst|ust)\b",
    "total": r"(total|amount due|balance due|gesamtbetrag|totaal)",
    "payment_terms": r"\b(terms|zahlungs\w*|payment)\b",
}
NOT_TAX = r"(before tax|reg\b|reg no|nr\b|intracom|idnr|tax-exempt|exempt)"
TAX_IN_WORDS = r"(no (vat|tax)\b[^.\n]*charged|not registered for vat|tax:\s*none|vat:\s*none|tax[- ]exempt)"
MONEY_TOKEN = r"-?\d{1,3}(?:[.,\s]\d{3})*[.,]\d{2}(?!\d)|-?\d+[.,]\d{2}(?!\d)"


# ---------------------------------------------------------------- helpers
def collapse(s):
    return " ".join(s.split())


def short(s, n=70):
    s = collapse(str(s))
    return s if len(s) <= n else s[: n - 3] + "..."


def nearest_text(value, text):
    """The window of the collapsed document most similar to value (by difflib ratio)."""
    doc = collapse(text)
    v = collapse(str(value))
    n = max(len(v), 1)
    best, best_r = "", -1.0
    for i in range(0, max(len(doc) - n, 0) + 1):
        w = doc[i:i + n]
        r = SequenceMatcher(None, v.lower(), w.lower()).ratio()
        if r > best_r:
            best, best_r = w, r
    return f'"{best}" (similarity {best_r:.2f})'


def money_forms(v):
    """Printed forms of a money value, without sign or currency symbol."""
    q = abs(Decimal(str(v))).quantize(Decimal("0.01"))
    ip, fp = f"{q:.2f}".split(".")
    groups = []
    s = ip
    while len(s) > 3:
        groups.insert(0, s[-3:])
        s = s[:-3]
    groups.insert(0, s)
    ints = {ip, ",".join(groups), ".".join(groups), " ".join(groups)}
    forms = set()
    for i in ints:
        sep_thou = "," if "," in i else ("." if "." in i else None)
        for dec in (".", ","):
            if dec == sep_thou:
                continue
            forms.add(f"{i}{dec}{fp}")
            if fp.endswith("0"):
                forms.add(f"{i}{dec}{fp[0]}")
        if fp == "00":
            forms.add(i)
    return sorted(forms, key=len, reverse=True)


def find_money(v, text):
    """Spans in text where money value v is printed. Negative values need a minus or bracket."""
    neg = Decimal(str(v)) < 0
    spans = []
    for f in money_forms(v):
        for m in re.finditer(r"(?<![\d.,])" + re.escape(f) + r"(?!\d|[.,]\d)", text):
            before = text[max(0, m.start() - 2):m.start()]
            is_neg = bool(re.search(r"[-−(][$£€]?$", before))
            if neg == is_neg:
                spans.append((m.start(), m.end()))
    return sorted(set(spans))


def parse_number(tok):
    t = tok.replace(" ", "")
    if re.search(r",\d{2}$", t):
        t = t.replace(".", "").replace(",", ".")
    else:
        t = t.replace(",", "")
    try:
        return Decimal(t)
    except InvalidOperation:
        return None


def nearest_money(v, text, k=3):
    target = Decimal(str(v))
    found = []
    for m in re.finditer(MONEY_TOKEN, text):
        n = parse_number(m.group())
        if n is not None:
            found.append((abs(n - target), m.group().strip(), line_of(text, m.start())))
    found.sort(key=lambda x: x[0])
    if not found:
        return "no money values printed"
    return "; ".join(f'"{tok}" on line "{short(line, 60)}"' for _, tok, line in found[:k])


def words_in_order(value, block):
    """True when every word of value appears in block, in order (text wrapped across lines)."""
    b = collapse(block).lower()
    pos = 0
    for w in collapse(value).lower().split():
        i = b.find(w, pos)
        if i < 0:
            return False
        pos = i + len(w)
    return True


def line_of(text, pos):
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    return text[start:end if end != -1 else len(text)]


def printed_dates(text):
    """[(printed string, iso date, line)] for every date printed in the document."""
    out = []
    pats = [
        (r"\b(\d{4})-(\d{2})-(\d{2})\b", lambda g: (int(g[0]), int(g[1]), int(g[2]))),
        (rf"\b(\d{{1,2}})\.?\s+({MONTH_RE})\.?,?\s+(\d{{4}})\b",
         lambda g: (int(g[2]), MONTHS[g[1].lower()], int(g[0]))),
        (rf"\b({MONTH_RE})\.?\s+(\d{{1,2}}),?\s+(\d{{4}})\b",
         lambda g: (int(g[2]), MONTHS[g[0].lower()], int(g[1]))),
        (r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", lambda g: (int(g[2]), int(g[1]), int(g[0]))),
        (r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", lambda g: (int(g[2]), int(g[1]), int(g[0]))),
    ]
    for pat, conv in pats:
        for m in re.finditer(pat, text, re.IGNORECASE):
            try:
                iso = date(*conv(m.groups())).isoformat()
            except (ValueError, KeyError):
                continue
            out.append((m.group(), iso, line_of(text, m.start())))
    return out


# ---------------------------------------------------------------- audit
class Audit:
    def __init__(self, name, key, text):
        self.name, self.key, self.text = name, key, text
        self.doc = collapse(text)
        self.lines = text.splitlines()
        self.rows = []  # (mark, field, key value, evidence)

    def add(self, mark, field, value, evidence):
        self.rows.append((mark, field, value, evidence))

    # strings ------------------------------------------------------------
    def check_string(self, field, value, block=""):
        if value is None:
            return self.check_null(field)
        v = collapse(str(value))
        if v in self.doc:
            self.add("PASS", field, value, f'found "{v}"')
        elif v.lower() in self.doc.lower():
            i = self.doc.lower().index(v.lower())
            self.add("PASS~", field, value, f'case differs: document prints "{self.doc[i:i + len(v)]}"')
        elif block and words_in_order(v, block):
            self.add("PASS~", field, value,
                     f'not contiguous; its words appear in order on the item\'s lines (wrapped): "{short(block, 70)}"')
        else:
            self.add("FAIL", field, value, f"not in document; nearest {nearest_text(v, self.text)}")

    # dates --------------------------------------------------------------
    def check_date(self, field, value):
        if value is None:
            return self.check_null(field)
        dates = printed_dates(self.text)
        hits = [(s, line) for s, iso, line in dates if iso == value]
        if hits:
            label = re.compile(LABELS[field], re.IGNORECASE)
            labelled = [(s, line) for s, line in hits if label.search(line)]
            s, line = (labelled or hits)[0]
            mark = "PASS" if labelled else "PASS~"
            note = "" if labelled else " (line has no matching label)"
            self.add(mark, field, value, f'printed "{s}" on line "{short(line, 60)}"{note}')
        else:
            listed = ", ".join(f'"{s}"={iso}' for s, iso, _ in dates) or "none"
            self.add("FAIL", field, value, f"no printed date converts to it; dates in document: {listed}")

    # money --------------------------------------------------------------
    def check_money(self, field, value):
        if value is None:
            return self.check_null(field)
        spans = find_money(value, self.text)
        label = re.compile(LABELS[field], re.IGNORECASE)
        on_label = [s for s in spans if label.search(line_of(self.text, s[0]))
                    and not (field == "tax" and re.search(NOT_TAX, line_of(self.text, s[0]), re.I))]
        if on_label:
            # Prefer a line that does not also carry another money field's label
            # ("Subtotal" contains "total"; "TOTAL CHARGES BEFORE TAX" is a subtotal line).
            others = [LABELS[o] for o in ("subtotal", "tax", "total") if o != field]
            own = [s for s in on_label
                   if not any(re.search(o, line_of(self.text, s[0]), re.I) for o in others)]
            s = (own or on_label)[0]
            self.add("PASS", field, value,
                     f'printed "{self.text[s[0]:s[1]]}" on line "{short(line_of(self.text, s[0]), 60)}"')
            return
        if Decimal(str(value)) == 0:
            w = re.search(TAX_IN_WORDS, self.text, re.IGNORECASE)
            if w:
                self.add("PASS~", field, value, f'no number printed; stated in words: "{short(line_of(self.text, w.start()), 70)}"')
                return
        if spans:
            s = spans[0]
            self.add("FAIL", field, value,
                     f'printed "{self.text[s[0]:s[1]]}" but not on a {field} line: "{short(line_of(self.text, s[0]), 60)}"')
        else:
            self.add("FAIL", field, value, f"not printed; nearest: {nearest_money(value, self.text)}")

    # currency -----------------------------------------------------------
    def check_currency(self, value):
        codes = sorted({c for c in CODES if re.search(rf"\b{c}\b", self.text)})
        syms = sorted({s for s in SYMBOLS if s in self.text})
        seen = f"codes printed {codes or 'none'}, symbols printed {syms or 'none'}"
        others = [c for c in codes if c != value] + [s for s in syms if SYMBOLS[s] != value]
        if value is None:
            self.add("FAIL" if codes or syms else "PASS", "currency", value, seen)
        elif value in codes and not others:
            self.add("PASS", "currency", value, seen)
        elif any(SYMBOLS[s] == value for s in syms) and not others:
            note = " ($ read as USD)" if "$" in syms else ""
            self.add("PASS", "currency", value, seen + note)
        else:
            self.add("FAIL", "currency", value, seen)

    # nulls --------------------------------------------------------------
    def check_null(self, field):
        label = LABELS.get(field)
        if label is None:
            self.add("PASS~", field, None, "null; no label rule for this field, not checked")
            return
        for line in self.lines:
            if not re.search(label, line, re.IGNORECASE):
                continue
            if field in ("due_date", "invoice_date"):
                if printed_dates(line):
                    return self.add("FAIL", field, None, f'document states it: "{short(line, 70)}"')
            elif field in ("subtotal", "tax", "total"):
                if field == "tax" and re.search(NOT_TAX, line, re.IGNORECASE):
                    continue
                if re.search(MONEY_TOKEN, line):
                    return self.add("FAIL", field, None, f'document states it: "{short(line, 70)}"')
            elif field == "po_number":
                m = re.search(label + r"[^:\n.]*[:.\s]+([A-Z0-9][\w/-]*\d[\w/-]*)", line, re.IGNORECASE)
                if m:
                    return self.add("FAIL", field, None, f'document states it: "{short(line, 70)}"')
            else:
                return self.add("FAIL", field, None, f'document may state it: "{short(line, 70)}"')
        self.add("PASS", field, None, "null; no labelled value in the document")

    # line items ---------------------------------------------------------
    def item_block(self, item, used):
        """Line indices (start, end) covering this item in the document, or None."""
        words = collapse(item.get("description") or "").split()
        desc_idx = None
        for n in range(len(words), 0, -1):
            if n < min(2, len(words)):
                break
            probe = " ".join(words[:n]).lower()
            hits = [i for i, l in enumerate(self.lines) if probe in collapse(l).lower()]
            if hits:
                desc_idx = hits[0]
                break
        amount = item.get("amount")
        amt_lines = []
        if amount is not None:
            amt_lines = [i for i, l in enumerate(self.lines) if find_money(amount, l) and i not in used]
        if desc_idx is not None:
            after = [i for i in amt_lines if desc_idx <= i <= desc_idx + 3]
            end = after[0] if after else desc_idx
            # unit price == amount: the amount column may sit on the wrapped next line
            while end + 1 in amt_lines and end + 1 <= desc_idx + 3:
                end += 1
            return (desc_idx, end)
        if amt_lines:
            return (amt_lines[0], amt_lines[0])
        return None

    def check_items(self):
        used = set()
        for n, item in enumerate(self.key["line_items"], 1):
            f = f"line {n}"
            block = self.item_block(item, used)
            btext = "\n".join(self.lines[block[0]:block[1] + 1]) if block else ""
            if block:
                used.add(block[1])
            self.check_string(f"{f} description", item.get("description"), btext)
            for k in ("unit_price", "amount"):
                v = item.get(k)
                if v is None:
                    if k == "unit_price" and re.search(r"(@|\bx\b|×|\beach\b)\s*[$£€]?\s*\d", btext, re.I):
                        self.add("FAIL", f"{f} {k}", None, f'document states it: "{short(btext, 70)}"')
                    else:
                        self.add("PASS", f"{f} {k}", None, "null; no unit price on the item's line")
                    continue
                if block and find_money(v, btext):
                    self.add("PASS", f"{f} {k}", v, f'on item line "{short(btext, 70)}"')
                elif find_money(v, self.text):
                    s = find_money(v, self.text)[0]
                    self.add("PASS~", f"{f} {k}", v,
                             f'printed, but not on the item\'s line: "{short(line_of(self.text, s[0]), 60)}"')
                else:
                    self.add("FAIL", f"{f} {k}", v, f"not printed; nearest: {nearest_money(v, self.text)}")
            self.check_quantity(f, item, btext)

    def check_quantity(self, f, item, btext):
        q = item.get("quantity")
        if not btext:
            self.add("FAIL", f"{f} quantity", q, "item's line not found in the document")
            return
        # Remove the description and the item's money values, then look for the quantity.
        rest = btext
        desc = item.get("description") or ""
        # Only words with letters: a digit inside the description ("phase 1") may also be the quantity.
        for w in sorted({w for w in desc.split() if re.search(r"[^\W\d_]", w)}, key=len, reverse=True):
            rest = rest.replace(w, " ")
        for k in ("unit_price", "amount"):
            if item.get(k) is not None:
                for f_ in money_forms(item[k]):
                    rest = re.sub(r"(?<![\d.,])" + re.escape(f_) + r"(?!\d|[.,]\d)", " ", rest)
        if q is None:
            m = re.search(r"(qty\s*\d|\d+\s*(x|×|@)\s)", rest, re.IGNORECASE)
            if m:
                self.add("FAIL", f"{f} quantity", None, f'document states it: "{short(btext, 70)}"')
            else:
                self.add("PASS", f"{f} quantity", None, "null; no quantity on the item's line")
            return
        qd = Decimal(str(q))
        forms = {str(qd.normalize()) if qd == qd.to_integral() else str(qd)}
        if qd == qd.to_integral():
            forms.add(str(int(qd)))
        found = any(re.search(r"(?<![\d.,/])" + re.escape(x) + r"(?![\d/]|[.,]\d)", rest) for x in forms)
        if found:
            self.add("PASS", f"{f} quantity", q, f'on item line "{short(btext, 70)}"')
        else:
            self.add("FAIL", f"{f} quantity", q, f'not on the item\'s line: "{short(btext, 90)}"')

    def run(self):
        k = self.key
        for f in ("invoice_number", "supplier_name", "po_number"):
            self.check_string(f, k.get(f))
        for f in ("invoice_date", "due_date"):
            self.check_date(f, k.get(f))
        self.check_currency(k.get("currency"))
        if k.get("payment_terms") is None:
            self.check_null("payment_terms")
        else:
            self.check_string("payment_terms", k["payment_terms"])
        self.check_items()
        for f in ("subtotal", "tax", "total"):
            self.check_money(f, k.get(f))
        return self.rows


def report(name, key_path, doc_path):
    key = json.loads(Path(key_path).read_text())
    text = Path(doc_path).read_text()
    rows = Audit(name, key, text).run()
    print(f"=== {name}  ({key_path} vs {doc_path})")
    for mark, field, value, evidence in rows:
        print(f"  {mark:<5} {field:<24} key={json.dumps(value, ensure_ascii=False)}")
        print(f"        {evidence}")
    c = {m: sum(r[0] == m for r in rows) for m in ("PASS", "PASS~", "FAIL")}
    print(f"  -> {len(rows)} checked: {c['PASS']} pass, {c['PASS~']} qualified pass, {c['FAIL']} fail\n")
    return rows


def rel(p):
    p = Path(p).resolve()
    return p.relative_to(ROOT) if p.is_relative_to(ROOT) else p


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--others", action="store_true", help="invoice keys not in the older set")
    g.add_argument("--all", action="store_true", help="every invoice key")
    ap.add_argument("--key", help="audit one key file (needs --doc)")
    ap.add_argument("--doc", help="document text for --key")
    a = ap.parse_args(argv)

    if a.key or a.doc:
        if not (a.key and a.doc):
            ap.error("--key and --doc go together")
        rows = report(Path(a.key).stem, rel(a.key), rel(a.doc))
        return 1 if any(r[0] == "FAIL" for r in rows) else 0

    index = json.loads((EXPECTED / "index.json").read_text())
    invoices = sorted(Path(d).stem for d, t in index.items() if t == "invoice")
    if a.all:
        names, label = invoices, "all invoice keys"
    elif a.others:
        names, label = [n for n in invoices if n not in OLDER], "other keys (not in f065158)"
    else:
        names, label = OLDER, "older keys (created in f065158)"

    totals = {"PASS": 0, "PASS~": 0, "FAIL": 0}
    per_key = []
    for n in names:
        rows = report(n, rel(EXPECTED / f"{n}.json"), rel(DOCS / f"{n}.txt"))
        for m in totals:
            totals[m] += sum(r[0] == m for r in rows)
        per_key.append((n, [r for r in rows if r[0] != "PASS"]))

    checked = sum(totals.values())
    print(f"SUMMARY: {label}: {len(names)} keys, {checked} checks: "
          f"{totals['PASS']} pass, {totals['PASS~']} qualified pass, {totals['FAIL']} fail")
    clean = [n for n, r in per_key if not any(x[0] == "FAIL" for x in r)]
    print(f"  keys with no FAIL: {len(clean)}/{len(names)} {clean}")
    for n, r in per_key:
        for mark, field, value, _ in r:
            print(f"  {mark:<5} {n} {field} = {json.dumps(value, ensure_ascii=False)}")
    return 1 if totals["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
