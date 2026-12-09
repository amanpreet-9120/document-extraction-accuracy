"""Generate a stratified batch of 40 fictional invoices with answer keys.

Plain Python, fixed seed (42), no model. Writes:
  batch/docs/b_001.txt ... b_040.txt
  batch/expected/b_001.json ... b_040.json
  batch/segments.json          {"b_001.txt": "clean", ...}

Options:
  --seed N         random seed (default 42)
  --out DIR        output folder (default batch); the defaults regenerate batch/ identically
  --extra-damage   add a fifth segment "noisy_b" (b_041-b_050), generated after the other four
                   so the first 40 documents do not change: clean layout, but the invoice number
                   is printed with a dropped digit, a doubled digit or two adjacent digits swapped.
                   Every noisy_b document prints the number a second time ("Payment reference")
                   at the bottom: correctly in 5 documents, with the same damage in the other 5.
                   The key holds the true number.
  --noisy-c        write ONLY a segment "noisy_c" of 30 US-layout documents (default seed 2027,
                   default folder batch3) for testing rules 5 and 6 (frozen_rules_56.json):
                     12 damaged invoice numbers (key = true number; "Payment reference" at the
                        bottom is the correct number or the same damage):
                        drop 3 (2 correct / 1 same), double 3 (2/1), swap 3 (1/2),
                        substitute 3 (2/1; one digit replaced by a different digit)
                      6 rule-5 traps: number correct, Payment reference is a different,
                        legitimate string (customer/account reference)
                      6 rule-6 traps: number correct and printed correctly, but 5 digits
                        instead of the supplier's usual 4 (a supplier moving to longer numbers)
                      6 clean controls: number correct, both copies identical, usual shape
                   Suppliers come from US_SUPPLIERS except the two with no 'XX-NNNN' history in
                   batch/ and batch2/ (NOISY_C_EXCLUDE). Also writes design.json
                   {file: {"kind", "group"}} for check_batch_keys.py and rules56_test.py.
                   The other segments are not generated, so the existing flags are unaffected.

Segments (10 documents each, in this order):
  clean    b_001-b_010  US layout like docs/doc_01.txt, USD, sales tax, all fields present
  noisy    b_011-b_020  same content with scanner damage; keys hold the intended true values
  foreign  b_021-b_030  German/English EUR (VAT 19%) and UK GBP (VAT 20%), day-first dates
  sparse   b_031-b_040  missing PO / due date / terms, tax absent (null) or zero, total-only

Every key is built from the values used to write the document, never parsed back
from the text. One document per segment states a total that does not match the
lines plus tax: its key has total = stated total, calculated_total = the true sum,
conflict_detected = true.

Key conventions (same fields and shapes as expected/doc_01.json):
  * null where the document does not state a value (a line's quantity/unit_price
    when only an amount is printed; subtotal when no subtotal line is printed;
    tax when no tax line is printed; due_date when no due date is printed,
    even if it could be derived from the terms)
  * tax 0 when the document states zero tax (e.g. "VAT 0% - reverse charge")
  * in noisy documents, a line description smudged to "[illegible]" has
    description null: the true text is not recoverable from the page
"""
import argparse
import json
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

SEED = 42
ROOT = Path(__file__).resolve().parent
BATCH = ROOT / "batch"
CENT = Decimal("0.01")
WIDTH = 71

rng = random.Random(SEED)
used_numbers = set()


def q2(x):
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------- pools

US_SUPPLIERS = [
    ("Bluegill Industrial Supply Inc.", "office", "bluegill-supply"),
    ("Copperline Electrical LLC", "facilities", "copperline-electric"),
    ("Driftwood Catering Co.", "catering", "driftwood-catering"),
    ("Elm Street Print Works", "print", "elmstreet-print"),
    ("Foxglove Lab Supplies Inc.", "lab", "foxglove-lab"),
    ("Granite Peak IT Services LLC", "it", "granitepeak-it"),
    ("Hearthstone Janitorial Co.", "facilities", "hearthstone-clean"),
    ("Ironbark Office Furniture Co.", "office", "ironbark-furniture"),
    ("Juniper Bolt Solutions LLC", "it", "juniperbolt"),
    ("Kettle Creek Coffee Service", "catering", "kettlecreek-coffee"),
    ("Lantern Bay Signage LLC", "print", "lanternbay-signs"),
    ("Meadowlark Scientific Supply", "lab", "meadowlark-sci"),
    ("Northbrook Tool & Fastener Co.", "facilities", "northbrook-tool"),
    ("Osprey Lane Stationers", "office", "ospreylane"),
    ("Silverpine Logistics Inc.", "print", "silverpine-logistics"),
    ("Bristlecone Data Systems LLC", "it", "bristlecone-data"),
    ("Goldenrod Bakery & Events", "catering", "goldenrod-events"),
    ("Saltmarsh Lab Glass Co.", "lab", "saltmarsh-glass"),
    ("Boulder Ridge Office Outfitters", "office", "boulderridge"),
    ("Lodestone Building Services", "facilities", "lodestone-bldg"),
]

US_BUYERS = [
    "Larkspur Design Studio", "Quillfeather Publishing Inc.", "Harrow & Finch Architects",
    "Tidewater Community Clinic", "Wrenfield Middle School", "Amberline Robotics Inc.",
    "Cobalt Ferry Brewing Co.", "Marigold Legal Partners", "Ravenwood Veterinary Group",
    "Summit Hollow Credit Union", "Thistledown Dental Care", "Westbrook Youth Theatre",
]

US_TOWNS = [
    ("Port Alder", "WA", "989"), ("Cedar Hollow", "OR", "979"), ("Lakeport", "OH", "439"),
    ("Millbrook Falls", "MN", "559"), ("Red Mesa", "AZ", "859"), ("Fairhaven Ridge", "NC", "289"),
    ("Stonebridge", "CO", "809"), ("Willow Bend", "TX", "799"),
]
STREETS = ["Harbor View Road", "Meridian Plaza", "Mill Lane", "Quarry Street", "Orchard Way",
           "Commerce Drive", "Juniper Court", "Foundry Avenue", "Kestrel Parkway", "Canal Street"]

ITEMS = {  # description, qty range, unit price range in cents
    "office": [
        ("A4 copy paper (box of 5 reams)", (2, 20), (3800, 4600)),
        ("Ballpoint pens, black (box of 50)", (1, 8), (1500, 2200)),
        ("Stapler, heavy duty", (1, 6), (1899, 3499)),
        ("Desk organiser, bamboo", (1, 10), (1999, 2999)),
        ("Ergonomic task chair", (1, 6), (18900, 32900)),
        ("Sticky notes, assorted (24 pads)", (2, 12), (1150, 1675)),
        ("Whiteboard markers (set of 12)", (1, 10), (1325, 1980)),
        ("Filing cabinet, 3-drawer", (1, 3), (14500, 21900)),
    ],
    "facilities": [
        ("LED panel light, 2x4 ft", (2, 24), (6450, 8999)),
        ("Electrician labour (hours)", (2, 16), (8500, 11500)),
        ("Floor cleaning, per visit", (1, 8), (16000, 24000)),
        ("Hand soap refill, 1 gal", (2, 12), (1475, 2250)),
        ("Paper towels (case of 12)", (2, 10), (3299, 4599)),
        ("HVAC filter replacement", (1, 12), (2850, 4200)),
        ("Hex bolts M10 (box of 100)", (1, 6), (1899, 2799)),
        ("Service call-out fee", (1, 1), (9500, 15000)),
    ],
    "catering": [
        ("Lunch buffet, per person", (8, 40), (1450, 2250)),
        ("Coffee service, half day", (1, 4), (4500, 9500)),
        ("Pastry platter (serves 12)", (1, 6), (3600, 5400)),
        ("Bottled water (case of 24)", (1, 10), (899, 1499)),
        ("Fruit tray, large", (1, 4), (4200, 6500)),
        ("Event staff (hours)", (2, 12), (2800, 3800)),
        ("Delivery and setup", (1, 1), (3500, 7500)),
    ],
    "print": [
        ("Business cards (box of 500)", (1, 10), (3200, 5800)),
        ("Tri-fold brochures (1,000)", (1, 5), (21000, 34000)),
        ("Vinyl banner, 3x8 ft", (1, 6), (8900, 14500)),
        ("Window decal, custom", (1, 12), (2400, 4800)),
        ("Design proof revision", (1, 4), (4500, 7500)),
        ("Foam board sign, 24x36", (1, 8), (3850, 5900)),
        ("Courier delivery, local", (1, 3), (1800, 3500)),
    ],
    "lab": [
        ("Nitrile gloves, M (box of 100)", (2, 20), (1150, 1690)),
        ("Pipette tips 200uL (rack of 96)", (2, 15), (845, 1395)),
        ("Borosilicate beaker 500 mL", (2, 24), (725, 1250)),
        ("Microcentrifuge tubes (500)", (1, 10), (2450, 3890)),
        ("Lab coat, white, size L", (1, 12), (2899, 4299)),
        ("Safety goggles, anti-fog", (2, 20), (875, 1599)),
        ("pH buffer solution, 500 mL", (1, 8), (1690, 2490)),
    ],
    "it": [
        ("Laptop docking station", (1, 8), (18900, 26900)),
        ("27-inch monitor", (1, 10), (21900, 32900)),
        ("Network switch, 24-port", (1, 3), (34900, 52900)),
        ("On-site support (hours)", (1, 12), (9500, 14500)),
        ("Cat6 patch cable, 3 ft (10)", (1, 6), (1899, 2899)),
        ("Wireless keyboard and mouse", (1, 15), (4499, 7999)),
        ("Software licence, annual seat", (1, 25), (9000, 18000)),
    ],
}

DE_SUPPLIERS = [
    ("Brandauer Werkzeug GmbH", "Industriestraße 14", "70999 Neuweiler", "brandauer-werkzeug"),
    ("Kranichsee Bürobedarf GmbH", "Seestraße 3", "24999 Kranichsee", "kranichsee-buero"),
    ("Hafenblick Logistik GmbH", "Kaiweg 41", "27998 Hafenblick", "hafenblick-logistik"),
    ("Moosbach Laborgeräte AG", "Am Bachufer 9", "88999 Moosbach", "moosbach-labor"),
    ("Tannenhof Druckerei GmbH", "Lindenallee 27", "37999 Tannenhof", "tannenhof-druck"),
]
DE_BUYERS = ["Fischer & Wendt Architekten", "Stadtwerke Kranichsee", "Grünfeld Bio-Markt eG",
             "Harbourside Sailing Club e.V.", "Lindqvist Consulting GmbH"]
DE_ITEMS = [
    ("Kopierpapier A4 (5 Pakete)", (2, 20), (2150, 2990)),
    ("Akkuschrauber 18V", (1, 6), (8900, 14900)),
    ("Schutzhandschuhe (Paar)", (5, 40), (390, 790)),
    ("Ordner, breit, blau", (5, 30), (249, 425)),
    ("Laborflasche 1000 ml", (2, 20), (895, 1490)),
    ("Palettentransport, pauschal", (1, 3), (14500, 26000)),
    ("Flyer DIN lang (1.000 Stk.)", (1, 5), (8900, 15900)),
    ("Montagearbeiten (Std.)", (1, 12), (6500, 9500)),
]
EN_EU_ITEMS = [
    ("Pallet freight, Hamburg-Lyon", (1, 4), (38000, 52000)),
    ("Customs documentation fee", (1, 1), (4500, 9500)),
    ("Laboratory centrifuge rotor", (1, 2), (89000, 124000)),
    ("Cordless drill 18V", (1, 6), (8900, 14900)),
    ("Printed catalogues (250)", (1, 4), (31000, 46000)),
    ("Installation labour (hours)", (1, 10), (6500, 9500)),
]

UK_SUPPLIERS = [
    ("Marlowe Print & Packaging Ltd", "Unit 7, Tanner's Yard", "Thornbury, Wessex WX4 7QP", "marlowe-print"),
    ("Ashcombe Facilities Ltd", "14 Chapel Row", "Ashcombe, Mercia MC9 2LT", "ashcombe-fm"),
    ("Pellow & Daughters Catering Ltd", "3 Quayside Mews", "Porthallow, Kernow KR2 8AJ", "pellow-catering"),
    ("Hollin & Pike Ltd", "22 Weaver Street", "Lowmoor, Northria NR6 1DE", "hollinpike"),
    ("Redfern Office Supplies Ltd", "Brook House, 9 Mill Road", "Redfern, Anglia AG3 5RW", "redfern-office"),
]
UK_BUYERS = ["Wickham Parish Council", "Bramblewood Primary School", "Fenwick & Shaw Solicitors LLP",
             "Northgate Rowing Club", "Callow Hill Veterinary Surgery"]
UK_ITEMS = [
    ("Corrugated mailer boxes", (50, 400), (95, 210)),
    ("Packing tape rolls", (6, 48), (350, 520)),
    ("Office deep clean (per visit)", (1, 4), (18500, 26000)),
    ("Sandwich platter (serves 10)", (1, 6), (3400, 4800)),
    ("Process mapping workshop (day)", (1, 2), (95000, 135000)),
    ("A4 copier paper (box)", (2, 20), (2650, 3400)),
    ("Toner cartridge, black", (1, 6), (5400, 8900)),
    ("Window cleaning, external", (1, 3), (6500, 12000)),
]

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]
CONFUSE_DIGIT_TO_LETTER = {"0": "O", "1": "l", "5": "S", "8": "B"}
CONFUSE_UPPER = {"O": "0", "I": "1", "S": "5", "B": "8", "L": "1", "G": "6"}
AMBIG_PAIRS = [("0", "O"), ("O", "0"), ("1", "I"), ("I", "1"), ("5", "S"), ("S", "5"), ("8", "B"), ("B", "8")]


# --------------------------------------------------------------------------- helpers

def rand_date():
    return date(2026, 1, 1) + timedelta(days=rng.randint(0, 320))


def make_lines(pool, n):
    lines = []
    for desc, (qlo, qhi), (plo, phi) in rng.sample(pool, n):
        qty = rng.randint(qlo, qhi)
        price = Decimal(rng.randint(plo, phi)) / 100
        lines.append({"description": desc, "quantity": qty, "unit_price": price, "amount": q2(qty * price)})
    return lines


def wrong_total(calc):
    """A plausible but wrong stated total: transposed digits, or off by a round amount."""
    s = f"{calc:.2f}"
    digits = [i for i, c in enumerate(s) if c.isdigit()]
    for _ in range(20):
        i = rng.choice(digits[:-1])
        j = i + 1 if s[i + 1].isdigit() else i + 2
        t = list(s)
        t[i], t[j] = t[j], t[i]
        cand = Decimal("".join(t))
        if cand != calc and cand > 0 and t[0] != "0":
            return cand
    return calc + rng.choice([Decimal("100"), Decimal("10"), Decimal("-10")])


def unique_number(gen):
    while True:
        n = gen()
        if n not in used_numbers:
            used_numbers.add(n)
            return n


def money_us(x, sym="$"):
    return f"-{sym}{-x:,.2f}" if x < 0 else f"{sym}{x:,.2f}"


def num_eu(x):
    return f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def us_date(d, style):
    if style == 0:
        return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"
    if style == 1:
        return f"{d.month:02d}/{d.day:02d}/{d.year}"
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def right(label, value, indent=43):
    left = " " * indent + label
    return left + " " * max(1, WIDTH - len(left) - len(value)) + value


def fmt_num(x):
    return None if x is None else float(x)


def build_key(number, supplier, inv_date, due, po, currency, lines, subtotal, tax, total, terms):
    calc = q2(sum((l["amount"] for l in lines), Decimal(0)) + (tax or 0))
    return {
        "invoice_number": number,
        "supplier_name": supplier,
        "invoice_date": inv_date.isoformat(),
        "due_date": due.isoformat() if due else None,
        "po_number": po,
        "currency": currency,
        "line_items": [
            {"description": l["description"], "quantity": l["quantity"],
             "unit_price": fmt_num(l["unit_price"]), "amount": fmt_num(l["amount"])}
            for l in lines
        ],
        "subtotal": fmt_num(subtotal),
        "tax": fmt_num(tax),
        "total": fmt_num(total),
        "payment_terms": terms,
        "calculated_total": fmt_num(calc),
        "conflict_detected": q2(total) != calc,
    }


def dump_key(key):
    out = ["{"]
    items = list(key.items())
    for i, (k, v) in enumerate(items):
        comma = "," if i < len(items) - 1 else ""
        if k == "line_items":
            out.append('  "line_items": [')
            for j, li in enumerate(v):
                out.append("    " + json.dumps(li, ensure_ascii=False) + ("," if j < len(v) - 1 else ""))
            out.append("  ]" + comma)
        else:
            out.append(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}{comma}")
    out.append("}")
    return "\n".join(out) + "\n"


def us_address():
    town, state, zip3 = rng.choice(US_TOWNS)
    return f"{rng.randint(10, 2999)} {rng.choice(STREETS)}", f"{town}, {state} {zip3}{rng.randint(10, 99)}"


# --------------------------------------------------------------------------- US layout (clean + noisy)

def us_invoice(supplier_idx, conflict):
    name, cat, domain = US_SUPPLIERS[supplier_idx]
    prefix = "".join(w[0] for w in name.replace("&", "").split()[:2]).upper()
    number = unique_number(lambda: f"{prefix}-{rng.randint(1000, 9899)}")
    inv_date = rand_date()
    net = rng.choice([15, 30, 30, 45, 60])
    lines = make_lines(ITEMS[cat], rng.randint(1, 6))
    subtotal = q2(sum(l["amount"] for l in lines))
    rate = Decimal(rng.choice(["6", "6.5", "7", "7.25", "8", "8.25", "8.875", "9.5"]))
    tax = q2(subtotal * rate / 100)
    total = subtotal + tax
    if conflict:
        total = wrong_total(total)
    return {
        "name": name, "domain": domain, "number": number, "date": inv_date,
        "due": inv_date + timedelta(days=net), "terms": f"Net {net}",
        "po": unique_number(lambda: f"PO-{rng.randint(10000, 99999)}"),
        "buyer": rng.choice(US_BUYERS), "lines": lines, "subtotal": subtotal,
        "rate": rate, "tax": tax, "total": total, "date_style": rng.randint(0, 2),
        "addr": us_address(), "buyer_addr": us_address(),
    }


def render_us(inv, printed_name=None, printed_number=None, illegible=None, payment_ref=None):
    """Return a list of (kind, text). kind: text|title|field|number|rule|row|total|blank."""
    ds = inv["date_style"]
    out = [("text", (printed_name or inv["name"].upper())),
           ("text", inv["addr"][0]), ("text", inv["addr"][1]),
           ("text", f"billing@{inv['domain']}.example"), ("blank", ""),
           ("title", " " * 32 + "INVOICE"), ("blank", ""),
           ("number", f"Invoice Number:   {printed_number or inv['number']}"),
           ("field", f"Invoice Date:     {us_date(inv['date'], ds)}"),
           ("field", f"Due Date:         {us_date(inv['due'], ds)}"),
           ("field", f"PO Number:        {inv['po']}"),
           ("field", f"Terms:            {inv['terms']}"), ("blank", ""),
           ("text", "Bill To:"), ("text", f"  {inv['buyer']}"),
           ("text", f"  {inv['buyer_addr'][0]}"), ("text", f"  {inv['buyer_addr'][1]}"), ("blank", ""),
           ("rule", "-" * WIDTH),
           ("text", " Description                         Qty     Unit Price        Amount"),
           ("rule", "-" * WIDTH)]
    for i, l in enumerate(inv["lines"]):
        desc = "[illegible]" if i == illegible else l["description"]
        out.append(("row", f" {desc:<35}{l['quantity']:>3}{money_us(l['unit_price']):>15}{money_us(l['amount']):>14}"))
    rate = f"{inv['rate']:f}".rstrip("0").rstrip(".")
    out += [("rule", "-" * WIDTH),
            ("total", right("Subtotal:", money_us(inv["subtotal"]))),
            ("total", right(f"Sales Tax ({rate}%):", money_us(inv["tax"]))),
            ("total", right("TOTAL (USD):", money_us(inv["total"]))), ("blank", ""),
            ("text", "Thank you for your business!")]
    if payment_ref:
        out += [("blank", ""), ("field", f"Payment reference: {payment_ref}")]
    return out


def us_key(inv, illegible=None):
    lines = [dict(l, description=None) if i == illegible else l for i, l in enumerate(inv["lines"])]
    return build_key(inv["number"], inv["name"], inv["date"], inv["due"], inv["po"], "USD", lines,
                     inv["subtotal"], inv["tax"], inv["total"], inv["terms"])


# --------------------------------------------------------------------------- noisy damage

def damage_name(name):
    """1-2 letter/digit swaps in the upper-cased supplier name, never the first letter of a word."""
    s = list(name.upper())
    spots = [i for i, c in enumerate(s) if c in CONFUSE_UPPER and i > 0 and s[i - 1].isalpha()]
    for i in rng.sample(spots, min(len(spots), rng.randint(1, 2))):
        s[i] = CONFUSE_UPPER[s[i]]
    return "".join(s)


def decodable_number(prefix):
    """True number has an all-digit group containing a confusable digit; one is printed as a letter."""
    def gen():
        return f"{prefix}-{rng.randint(1000, 9899)}"
    while True:
        true = unique_number(gen)
        _, digits = true.split("-")
        spots = [i for i, c in enumerate(digits) if c in CONFUSE_DIGIT_TO_LETTER]
        if spots:
            i = rng.choice(spots)
            printed_digits = digits[:i] + CONFUSE_DIGIT_TO_LETTER[digits[i]] + digits[i + 1:]
            return true, f"{prefix}-{printed_digits}"
        used_numbers.discard(true)


def ambiguous_number():
    """True number is a mixed letter/digit code; one confusable character is printed as its twin,
    so neither reading can be ruled out from context."""
    letters, digits = "ACDEFHJKMNPQRTUVWXY", "3479"
    true_c, printed_c = rng.choice(AMBIG_PAIRS)
    pos = rng.randint(0, 4)

    def gen():
        base = [rng.choice(letters), rng.choice(digits), rng.choice(letters), rng.choice(digits)]
        rng.shuffle(base)
        head = "".join(rng.choice(letters) for _ in range(3))
        return f"{head}-{''.join(base[:pos])}{true_c}{''.join(base[pos:])}"
    true = unique_number(gen)
    head, code = true.split("-")
    return true, f"{head}-{code[:pos]}{printed_c}{code[pos + 1:]}"


STRAY = "~`'.,:;|^°"


def add_stray(text):
    i = rng.randint(0, len(text))
    return text[:i] + rng.choice(STRAY) + text[i:]


def damage_layout(rows):
    out = []
    for kind, text in rows:
        if kind == "text" and text.strip() and rng.random() < 0.45:
            text = add_stray(text)
        elif kind == "rule" and rng.random() < 0.6:
            t = list(text)
            for i in rng.sample(range(len(t)), rng.randint(2, 6)):
                t[i] = rng.choice(" .~_")
            text = "".join(t)
        elif kind == "title" and rng.random() < 0.5:
            text = text.replace("INVOICE", rng.choice(["I NVOICE", "INVO ICE", "INV0ICE"]))
        elif kind == "field" and rng.random() < 0.3:
            label, _, value = text.partition(":")
            text = f"{label}:{' ' * rng.choice([1, 9])}{value.strip()}"
        elif kind == "row" and rng.random() < 0.25:
            text = rng.choice(["|", "'", ":"]) + text[1:]
        out.append(text)
        if kind != "blank" and rng.random() < 0.18:
            out.extend([""] * rng.randint(1, 2))       # broken line spacing
        if kind == "blank" and rng.random() < 0.4:
            out.pop()                                  # dropped blank line
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- foreign

def foreign_de(conflict, english):
    name, street, town, domain = rng.choice(DE_SUPPLIERS)
    initials = "".join(w[0] for w in name.split()[:2]).upper()
    inv_date = rand_date()
    days = rng.choice([14, 30, 30])
    show_due = rng.random() < 0.5
    due = inv_date + timedelta(days=days) if show_due else None
    lines = make_lines(EN_EU_ITEMS if english else DE_ITEMS, rng.randint(1, 5))
    subtotal = q2(sum(l["amount"] for l in lines))
    tax = q2(subtotal * Decimal("0.19"))
    total = subtotal + tax
    if conflict:
        total = wrong_total(total)
    number = unique_number(lambda: f"RE-{inv_date.year}-{rng.randint(100, 999):04d}{initials[0]}")
    po = unique_number(lambda: f"4500{rng.randint(100000, 999999)}")
    buyer = rng.choice(DE_BUYERS)
    d = lambda x: f"{x.day:02d}.{x.month:02d}.{x.year}"
    eur = lambda x: f"{num_eu(x)} €"
    if english:
        terms = f"Payment within {days} days"
        hdr = [name, f"{street} · {town} · Germany", f"invoices@{domain}.example", "",
               "INVOICE", "",
               f"Invoice no.:      {number}",
               f"Invoice date:     {d(inv_date)}"]
        if show_due:
            hdr.append(f"Due date:         {d(due)}")
        hdr += [f"Your order no.:   {po}", f"Terms:            {terms}", "",
                f"Customer: {buyer}", "",
                "Item  Description                     Qty   Unit price (EUR)   Amount (EUR)"]
        labels = ("Net amount", "VAT 19%", "Total amount due (EUR)")
    else:
        terms = f"Zahlungsziel {days} Tage"
        hdr = [name, f"{street} · {town}", f"rechnung@{domain}.example", "",
               "RECHNUNG", "",
               f"Rechnungsnummer:  {number}",
               f"Rechnungsdatum:   {d(inv_date)}"]
        if show_due:
            hdr.append(f"Fällig am:        {d(due)}")
        hdr += [f"Bestellnummer:    {po}", f"Zahlungsbedingungen: {terms}", "",
                f"Rechnungsempfänger: {buyer}", "",
                "Pos   Bezeichnung                     Menge   Einzelpreis        Betrag"]
        labels = ("Zwischensumme", "MwSt. 19 %", "Gesamtbetrag (EUR)")
    body = ["-" * 78]
    for i, l in enumerate(lines, 1):
        price = num_eu(l["unit_price"]) if english else eur(l["unit_price"])
        amt = num_eu(l["amount"]) if english else eur(l["amount"])
        body.append(f"{i:<6}{l['description']:<32}{l['quantity']:>5}{price:>19}{amt:>15}")
    body.append("-" * 78)
    for lab, val in zip(labels, (subtotal, tax, total)):
        v = num_eu(val) if english else eur(val)
        body.append(f"{'':38}{lab:<25}{v:>15}")
    footer = ["", "IBAN: DE00 0000 0000 0000 0000 00 · Bitte Rechnungsnummer angeben." if not english
              else "Please quote the invoice number with your payment."]
    text = "\n".join(hdr + body + footer) + "\n"
    key = build_key(number, name, inv_date, due, po, "EUR", lines, subtotal, tax, total, terms)
    return text, key


def foreign_uk(conflict):
    name, street, town, domain = rng.choice(UK_SUPPLIERS)
    initials = "".join(w[0] for w in name.replace("&", "").split()[:2]).upper()
    inv_date = rand_date()
    days = rng.choice([14, 30, 30])
    terms = rng.choice([f"Payment within {days} days", f"{days} days from date of invoice"])
    show_due = rng.random() < 0.6
    due = inv_date + timedelta(days=days) if show_due else None
    lines = make_lines(UK_ITEMS, rng.randint(1, 5))
    subtotal = q2(sum(l["amount"] for l in lines))
    tax = q2(subtotal * Decimal("0.20"))
    total = subtotal + tax
    if conflict:
        total = wrong_total(total)
    number = unique_number(lambda: f"{initials}/{rng.randint(1000, 9899)}")
    po = unique_number(lambda: f"PO/{rng.randint(1000, 9899)}")
    pad = rng.random() < 0.5
    d = (lambda x: f"{x.day:02d}/{x.month:02d}/{x.year}") if pad else (lambda x: f"{x.day}/{x.month}/{x.year}")
    gbp = lambda x: money_us(x, "£")
    hdr = [name.upper(), street, town, f"accounts@{domain}.example", "", "SALES INVOICE", "",
           f"Invoice No:   {number}", f"Tax point:    {d(inv_date)}"]
    if show_due:
        hdr.append(f"Due:          {d(due)}")
    hdr += [f"Customer PO:  {po}", "", f"To: {rng.choice(UK_BUYERS)}", "",
            f"{'Description':<34}{'Qty':>5}{'Unit':>12}{'Net':>13}"]
    body = []
    for l in lines:
        body.append(f"{l['description']:<34}{l['quantity']:>5}{gbp(l['unit_price']):>12}{gbp(l['amount']):>13}")
    body += ["", f"{'':30}{'Net total':<18}{gbp(subtotal):>16}",
             f"{'':30}{'VAT @ 20%':<18}{gbp(tax):>16}",
             f"{'':30}{'Total due (GBP)':<18}{gbp(total):>16}", "",
             f"Terms: {terms}. Cheques payable to {name}."]
    text = "\n".join(hdr + body) + "\n"
    key = build_key(number, name, inv_date, due, po, "GBP", lines, subtotal, tax, total, terms)
    return text, key


# --------------------------------------------------------------------------- sparse

SPARSE_PLAN = [  # currency, tax mode, show PO, show due, show terms, layout
    dict(cur="USD", tax="rate", po=False, due=True, terms=True, layout="lines"),
    dict(cur="GBP", tax="reverse", po=False, due=False, terms=True, layout="lines"),
    dict(cur="USD", tax="none", po=False, due=False, terms=False, layout="total_only"),
    dict(cur="USD", tax="none", po=True, due=True, terms=False, layout="lines"),
    dict(cur="EUR", tax="reverse", po=False, due=True, terms=False, layout="lines"),
    dict(cur="USD", tax="none", po=True, due=False, terms=True, layout="total_only"),
    dict(cur="USD", tax="none", po=False, due=False, terms=True, layout="lines"),
    dict(cur="USD", tax="exempt", po=True, due=False, terms=False, layout="lines"),
    dict(cur="GBP", tax="none", po=False, due=False, terms=False, layout="total_only"),
    dict(cur="USD", tax="none", po=True, due=True, terms=False, layout="amount_only"),
]
SPARSE_SINGLE = [  # generic enough for any supplier; {m} = invoice month
    "Services as agreed, {m}", "Monthly service charge, {m}", "Goods supplied per quotation",
    "Account balance for {m}",
]


def sparse_doc(plan, conflict):
    if plan["cur"] == "USD":
        name, cat, domain = rng.choice(US_SUPPLIERS)
        pool, buyer = ITEMS[cat], rng.choice(US_BUYERS)
    elif plan["cur"] == "GBP":
        name, _, _, domain = rng.choice(UK_SUPPLIERS)
        pool, buyer = UK_ITEMS, rng.choice(UK_BUYERS)
    else:
        name, _, _, domain = rng.choice(DE_SUPPLIERS)
        pool, buyer = EN_EU_ITEMS, rng.choice(DE_BUYERS)
    sym = {"USD": "$", "GBP": "£", "EUR": "€"}[plan["cur"]]
    m = lambda x: money_us(x, sym)
    inv_date = rand_date()
    days = rng.choice([7, 14, 30])
    number = unique_number(lambda: f"{rng.randint(10, 99)}{rng.choice('ABCDEFHKMNPRT')}{rng.randint(100, 999)}")
    po = unique_number(lambda: f"PO {rng.randint(1000, 9999)}") if plan["po"] else None
    due = inv_date + timedelta(days=days) if plan["due"] else None
    terms = rng.choice(["Due on receipt", f"Payable within {days} days", f"Net {days}"]) if plan["terms"] else None
    dstr = (lambda x: f"{x.day} {MONTHS[x.month - 1]} {x.year}") if plan["cur"] != "USD" else \
           (lambda x: f"{MONTHS[x.month - 1][:3]} {x.day}, {x.year}")

    if plan["layout"] == "total_only":
        amount = q2(Decimal(rng.randint(15000, 480000)) / 100)
        desc = rng.choice(SPARSE_SINGLE).format(m=f"{MONTHS[inv_date.month - 1]} {inv_date.year}")
        lines = [{"description": desc, "quantity": None, "unit_price": None, "amount": amount}]
    else:
        lines = make_lines(pool, rng.randint(1, 4))
        if plan["layout"] == "amount_only":
            lines = [dict(l, quantity=None, unit_price=None) for l in lines]
    line_sum = q2(sum(l["amount"] for l in lines))

    subtotal, tax = None, None
    if plan["tax"] == "rate":
        subtotal, tax = line_sum, q2(line_sum * Decimal("0.07"))
    elif plan["tax"] in ("reverse", "exempt"):
        subtotal, tax = line_sum, Decimal("0.00")
    total = line_sum + (tax or 0)
    if conflict:
        total = wrong_total(total)

    out = [name, f"{domain}.example", "", f"Invoice {number}", f"Date: {dstr(inv_date)}"]
    if due:
        out.append(f"Due: {dstr(due)}")
    if po:
        out.append(f"Your ref: {po}")
    out += ["", f"To: {buyer}", ""]
    if plan["layout"] == "total_only":
        out += [f"For: {lines[0]['description']}", "", f"Total due: {m(total)}"]
    else:
        for l in lines:
            if l["quantity"] is None:
                out.append(f"  {l['description']:<53}{m(l['amount']):>14}")
            else:
                out.append(f"  {l['description']:<36}{l['quantity']:>3} x {m(l['unit_price']):>10}{m(l['amount']):>14}")
        out.append("")
        if plan["tax"] == "rate":
            out += [f"  {'Subtotal':<53}{m(subtotal):>14}", f"  {'Sales tax 7%':<53}{m(tax):>14}"]
        elif plan["tax"] == "reverse":
            out += [f"  {'Net':<53}{m(subtotal):>14}",
                    f"  {'VAT 0% - reverse charge':<53}{m(tax):>14}"]
        elif plan["tax"] == "exempt":
            out += [f"  {'Subtotal':<53}{m(subtotal):>14}",
                    f"  {'Sales tax (exempt, resale cert. on file)':<53}{m(tax):>14}"]
        out.append(f"  {'TOTAL':<53}{m(total):>14}")
    if terms:
        out += ["", f"Terms: {terms}"]
    if plan["tax"] == "reverse":
        out += ["", "Customer to account for VAT under the reverse charge."]
    text = "\n".join(out) + "\n"
    key = build_key(number, name, inv_date, due, po, plan["cur"], lines, subtotal, tax, total, terms)
    return text, key


# --------------------------------------------------------------------------- noisy_b (extra damage)

# damage type -> (second print correct, second print damaged): 5 correct and 5 damaged in all
NOISY_B_PLAN = {"drop": (2, 2), "double": (2, 1), "swap": (1, 2)}


def damage_digits(number, kind):
    """Damage the digit group of a PREFIX-NNNN number; None if the damage is impossible."""
    prefix, digits = number.split("-")
    if kind == "drop":
        i = rng.randrange(len(digits))
        d = digits[:i] + digits[i + 1:]
    elif kind == "double":
        i = rng.randrange(len(digits))
        d = digits[:i + 1] + digits[i] + digits[i + 1:]
    else:
        spots = [i for i in range(len(digits) - 1) if digits[i] != digits[i + 1]]
        if not spots:
            return None
        i = rng.choice(spots)
        d = digits[:i] + digits[i + 1] + digits[i] + digits[i + 2:]
    return f"{prefix}-{d}"


def noisy_b_docs():
    plan = [(kind, ok) for kind, (n_ok, n_bad) in NOISY_B_PLAN.items()
            for ok in [True] * n_ok + [False] * n_bad]
    rng.shuffle(plan)
    out = []
    for (kind, second_ok), s in zip(plan, rng.sample(range(len(US_SUPPLIERS)), 10)):
        while True:
            inv = us_invoice(s, conflict=False)
            printed = damage_digits(inv["number"], kind)
            if printed:
                break
            used_numbers.discard(inv["number"])
        rows = render_us(inv, printed_number=printed,
                         payment_ref=inv["number"] if second_ok else printed)
        out.append(("noisy_b", "\n".join(t for _, t in rows) + "\n", us_key(inv)))
    return out


# --------------------------------------------------------------------------- noisy_c (rules 5 and 6 test)

NOISY_C_SEED = 2027
# (kind, group, count); group says what the "Payment reference" copy holds
NOISY_C_PLAN = [
    ("drop", "second copy correct", 2), ("drop", "identical damage", 1),
    ("double", "second copy correct", 2), ("double", "identical damage", 1),
    ("swap", "second copy correct", 1), ("swap", "identical damage", 2),
    ("substitute", "second copy correct", 2), ("substitute", "identical damage", 1),
    ("trap_rule5", "trap (rule 5)", 6), ("trap_rule6", "trap (rule 6)", 6), ("control", "clean control", 6),
]
# no 'XX-NNNN' number in their batch/ + batch2/ history (see frozen_rules_56.json)
NOISY_C_EXCLUDE = {"Hearthstone Janitorial Co.", "Kettle Creek Coffee Service"}


def substitute_digit(number):
    """Replace one digit of a PREFIX-NNNN number with a different digit."""
    prefix, digits = number.split("-")
    i = rng.randrange(len(digits))
    new = rng.choice([c for c in "0123456789" if c != digits[i]])
    return f"{prefix}-{digits[:i]}{new}{digits[i + 1:]}"


def account_reference():
    """A legitimate payment reference that is not the invoice number."""
    form = rng.randrange(3)
    if form == 0:
        return f"ACCT-{rng.randint(10000, 99999)}"
    if form == 1:
        return f"CUST{rng.randint(1000, 9999)}"
    return f"AR-{rng.randint(100, 999)}-{rng.randint(10, 99)}"


def noisy_c_docs():
    plan = [(kind, group) for kind, group, n in NOISY_C_PLAN for _ in range(n)]
    rng.shuffle(plan)
    pool = [i for i, s in enumerate(US_SUPPLIERS) if s[0] not in NOISY_C_EXCLUDE]
    out, design = [], []
    for kind, group in plan:
        s = rng.choice(pool)
        while True:
            inv = us_invoice(s, conflict=False)
            if kind in ("drop", "double", "swap"):
                printed = damage_digits(inv["number"], kind)
            elif kind == "substitute":
                printed = substitute_digit(inv["number"])
            else:
                printed = inv["number"]
            if printed:
                break
            used_numbers.discard(inv["number"])
        if kind == "trap_rule6":
            used_numbers.discard(inv["number"])
            prefix = inv["number"].split("-")[0]
            inv["number"] = printed = unique_number(lambda: f"{prefix}-{rng.randint(10000, 99999)}")
        if kind == "trap_rule5":
            ref = account_reference()
        elif group == "second copy correct":
            ref = inv["number"]
        else:                       # identical damage, rule-6 trap, control: both copies the same
            ref = printed
        rows = render_us(inv, printed_number=printed, payment_ref=ref)
        out.append(("noisy_c", "\n".join(t for _, t in rows) + "\n", us_key(inv)))
        design.append({"kind": kind, "group": group})
    return out, design


def write_noisy_c(out_dir, seed):
    results, design = noisy_c_docs()
    docs_dir, exp_dir = out_dir / "docs", out_dir / "expected"
    docs_dir.mkdir(parents=True, exist_ok=True)
    exp_dir.mkdir(parents=True, exist_ok=True)
    for old in list(docs_dir.glob("b_*.txt")) + list(exp_dir.glob("b_*.json")):
        old.unlink()
    segments, plan = {}, {}
    for n, ((seg, text, key), d) in enumerate(zip(results, design), 1):
        stem = f"b_{n:03d}"
        (docs_dir / f"{stem}.txt").write_text(text, encoding="utf-8")
        (exp_dir / f"{stem}.json").write_text(dump_key(key), encoding="utf-8")
        segments[f"{stem}.txt"] = seg
        plan[f"{stem}.txt"] = d
    (out_dir / "segments.json").write_text(json.dumps(segments, indent=2) + "\n")
    (out_dir / "design.json").write_text(json.dumps(plan, indent=2) + "\n")
    shown = out_dir.relative_to(ROOT) if out_dir.is_relative_to(ROOT) else out_dir
    print(f"Wrote {len(results)} noisy_c documents, keys and design.json to {shown}/ (seed {seed}).")


# --------------------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description="Generate a stratified invoice batch with answer keys.")
    ap.add_argument("--seed", type=int, default=None, help=f"default {SEED} ({NOISY_C_SEED} with --noisy-c)")
    ap.add_argument("--out", default=None, help="default batch (batch3 with --noisy-c)")
    ap.add_argument("--extra-damage", action="store_true", help='add the "noisy_b" segment')
    ap.add_argument("--noisy-c", action="store_true", help='write only the "noisy_c" segment (rules 5/6 test)')
    args = ap.parse_args(argv)
    if args.noisy_c and args.extra_damage:
        ap.error("--noisy-c cannot be combined with --extra-damage")
    if args.seed is None:
        args.seed = NOISY_C_SEED if args.noisy_c else SEED
    if args.out is None:
        args.out = str(ROOT / "batch3") if args.noisy_c else str(BATCH)
    rng.seed(args.seed)
    used_numbers.clear()
    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    if args.noisy_c:
        write_noisy_c(out_dir, args.seed)
        return

    docs_dir, exp_dir = out_dir / "docs", out_dir / "expected"
    docs_dir.mkdir(parents=True, exist_ok=True)
    exp_dir.mkdir(parents=True, exist_ok=True)
    for old in list(docs_dir.glob("b_*.txt")) + list(exp_dir.glob("b_*.json")):
        old.unlink()

    conflict_at = {seg: rng.randrange(10) for seg in ("clean", "noisy", "foreign", "sparse")}
    results = []  # (segment, text, key)

    # clean
    for i, s in enumerate(rng.sample(range(len(US_SUPPLIERS)), 10)):
        inv = us_invoice(s, i == conflict_at["clean"])
        text = "\n".join(t for _, t in render_us(inv)) + "\n"
        results.append(("clean", text, us_key(inv)))

    # noisy: 7 decodable invoice-number confusions, 3 genuinely ambiguous
    ambiguous = set(rng.sample(range(10), 3))
    for i, s in enumerate(rng.sample(range(len(US_SUPPLIERS)), 10)):
        inv = us_invoice(s, i == conflict_at["noisy"])
        used_numbers.discard(inv["number"])
        if i in ambiguous:
            inv["number"], printed = ambiguous_number()
        else:
            inv["number"], printed = decodable_number(inv["number"].split("-")[0])
        illegible = rng.randrange(len(inv["lines"]))
        rows = render_us(inv, printed_name=damage_name(inv["name"]), printed_number=printed, illegible=illegible)
        results.append(("noisy", damage_layout(rows), us_key(inv, illegible)))

    # foreign: 3 German-language EUR, 2 English-language EUR, 5 UK GBP, shuffled
    kinds = ["de"] * 3 + ["de_en"] * 2 + ["uk"] * 5
    rng.shuffle(kinds)
    for i, k in enumerate(kinds):
        c = i == conflict_at["foreign"]
        text, key = foreign_uk(c) if k == "uk" else foreign_de(c, english=(k == "de_en"))
        results.append(("foreign", text, key))

    # sparse
    for i, plan in enumerate(SPARSE_PLAN):
        text, key = sparse_doc(plan, i == conflict_at["sparse"])
        results.append(("sparse", text, key))

    # noisy_b: only with --extra-damage, and last, so the first 40 documents are unaffected
    if args.extra_damage:
        results.extend(noisy_b_docs())

    segments = {}
    for n, (seg, text, key) in enumerate(results, 1):
        stem = f"b_{n:03d}"
        (docs_dir / f"{stem}.txt").write_text(text, encoding="utf-8")
        (exp_dir / f"{stem}.json").write_text(dump_key(key), encoding="utf-8")
        segments[f"{stem}.txt"] = seg
    (out_dir / "segments.json").write_text(json.dumps(segments, indent=2) + "\n")

    conflicts = [f"b_{n:03d}" for n, (_, _, k) in enumerate(results, 1) if k["conflict_detected"]]
    shown = out_dir.relative_to(ROOT) if out_dir.is_relative_to(ROOT) else out_dir
    print(f"Wrote {len(results)} documents and keys to {shown}/ (seed {args.seed}).")
    print(f"Conflict documents: {', '.join(conflicts)}")


if __name__ == "__main__":
    main()
