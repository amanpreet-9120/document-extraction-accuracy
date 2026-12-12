# Document extraction with accuracy checks

**The problem.** A model that reads invoices and contracts will sometimes invent a value when the document
does not say it, and a plain accuracy score hides this. Inventing a clause is worse than missing one.

**The approach.** Fields that may be absent are allowed to be empty. Every field is scored on its own,
separating fabrications (an invented value) from misses (a missing one). Each quoted clause is checked word
for word against the contract. Rules for routing doubtful invoices to a human are frozen in a commit before
the test documents are created, so they cannot be tuned to the answers.

**Results.**
- On four contracts the model had never seen, a strict instruction scored 58 of 60 fields (one invented
  clause reference, one wrongly worded answer). Adding worked examples fixed both: 60 of 60, with every
  quote found in the contract.
- On 12 invoices with damaged invoice numbers, two simple routing rules together caught 9 of 12. The other 3
  carry identical damage in both printed copies and cannot be caught from the page alone. The rules also
  flagged 12 correct invoices that were traps built to test them.
- A confidence threshold of 90 did not do the job: its result did not repeat on a second batch.

These are small samples written by one author, and each row is a single run. The caveats under each table
say so. All invoices, contracts and company names are invented.

## How it works

```mermaid
flowchart LR
    D["Document"] --> E["Extract<br/>empty allowed"]
    E --> Q["Check quotes<br/>in code"]
    Q --> H["Human review<br/>doubtful values"]
    Q -.-> S["Scoring, offline<br/>fabrication, miss, correct<br/>counted apart"]
```

Fields may come back empty, every quote is checked against the document, and doubtful values are routed to a person.

## Where this applies

Any workflow that turns documents into data people will rely on:

- **Law firms:** key terms from contracts, such as governing law, termination and notice periods, with the clause cited so a lawyer can check it.
- **Finance and accounts payable:** invoice numbers, totals and dates, with doubtful ones sent to a person before payment.
- **Insurance claims and onboarding:** fields from forms and statements, where an invented value is worse than a blank.

The same structure carries over: allow empty fields, score fabrications apart from misses, verify each quote against the source, and route doubtful values to a human.

## What production would add

- Real documents in the client's formats: scans, tables, several languages.
- A larger test set written by someone other than the builder, and answer keys approved by the client's own experts.
- Repeated runs, so a one- or two-field difference is not mistaken for progress.
- A matching step against outside sources (purchase orders, supplier records), because some errors cannot be caught from the page alone.
- A review screen for routed items, and tracking of how often reviewers overrule the model.
- Privacy handling for sensitive documents.

---


## Sample: one field, two instructions

Contract C8 (invented, held out from the examples) has no clause allowing termination for convenience. It has
one clause about termination for cause:

> § 15 Termination for Cause. Either party may terminate this Agreement for cause without notice. [...]
> Ordinary termination is excluded during the fixed term.

The answer key for the `termination` field says: no convenience termination, no sections.

| Instruction | What the model returned for `termination` | Score |
|---|---|---|
| Strict | `for_convenience: false`, `sections: ["15"]`, with two quotes from § 15 | Fabrication: it cited the for-cause clause as the termination section |
| With worked examples | `for_convenience: false`, `sections: []`, no quotes | Correct |

The quotes were real and found word for word, so the quote check passed. The mistake was in what the
quotes were used for, which is why fabrications are scored apart from misses. This single field is the one
fabrication in the held-out run (58 of 60 fields with the strict instruction, 60 of 60 with examples).

## What is in this repo

Invoice extraction (`extract.py`, `docs/`, `batch*/`) and contract key-term extraction
(`contract_extract.py`, `contracts/`, `contracts_heldout/`). Scoring is plain Python, no model.

## Contract extraction results

15 fields per contract, scored by `score_contracts.py` against author-written keys;
quotes checked verbatim and in the cited section by `check_quotes.py`.

| Set | Instruction | Accuracy | Fabrication | Mismatch | Miss | Quotes verified / failed | Cost |
|---|---|---|---|---|---|---|---|
| Held-out C7-C10 | strict | 58/60 (96.7%) | 1 | 1 | 0 | 20 / 0 | $0.1437 |
| Held-out C7-C10 | examples | 60/60 (100%) | 0 | 0 | 0 | 18 / 0 | $0.1595 |
| C1-C6 | baseline | 83/90 (92.2%) | 3 | 4 | 0 | 33 / 0 | $0.2474 |
| C1-C6 | strict | 88/90 (97.8%) | 0 | 2 | 0 | 28 / 0 | $0.1938 |
| C1-C6 (regression) | examples | 90/90 (100%) | 0 | 0 | 0 | 27 / 0 | $0.2348 |

Held-out errors under strict, both fixed by examples: C8 `termination.sections` cited the
for-cause clause 15 (fabrication; the key has no convenience clause), and C7 governing law
returned "Province of Ontario and the federal laws of Canada applicable therein".

Runs (in `runs/`, gitignored): baseline `contracts-20261209-224329`, strict
`contracts-20261209-225235`, held-out strict `contracts-20261209-232033`, held-out examples
`contracts-20261209-232107`, regression examples `contracts-20261209-232136`.

### Caveats
- **Single runs.** Each row is one run; run-to-run variation is not measured, so a
  one- or two-field difference may be noise.
- **Four unseen contracts.** The held-out set is C7-C10 only (60 fields). 100% there
  is a small sample, not evidence of 100% in general.
- **Author-written keys and examples.** The contracts, keys and worked examples were
  all written by the same author (Claude, from the user's facts), so they share
  assumptions about what a "correct" answer is.
- **The C1-C6 regression is not independent.** The examples instruction was written after
  seeing the C1-C6 strict errors (convenience-only termination sections; jurisdiction
  without a country suffix), so 90/90 there is expected. The held-out set was written after
  the examples were frozen (commit c75070a).
- Scoring rules matter: governing-law values must match the key's wording (case-insensitive),
  and any value where the key says null / no clause counts as a fabrication.

## Invoice routing: rules 5 and 6 on a fresh batch

Rules frozen in `frozen_rules_56.json` (commit 90bda9b) before `batch3/` existed
(`make_batch.py --noisy-c`, seed 2027: 12 damaged invoice numbers, 6 rule-5 traps,
6 rule-6 traps, 6 controls). One extraction run (`runs/batch3/batch-20261209-232842.json`,
$1.1785); report from `rules56_test.py` saved as `runs/rules56-20261209-233110.txt`
(`runs/` is gitignored). Error = extracted invoice_number wrong, no adjudication.
The model copied the damaged "Invoice Number" line in all 12 damaged documents, so there are 12 errors.

| Combination | Caught | Escaped | invoice_number routed | False positives | All fields routed |
|---|---|---|---|---|---|
| rule 5 alone | 7/12 | 5 | 13 | 6 (all rule-5 traps) | 13/390 |
| rule 6 alone | 6/12 | 6 | 12 | 6 (all rule-6 traps) | 12/390 |
| frozen best (conf<70 + rule 3) | 0/12 | 12 | 0 | 0 | 0/390 |
| frozen best + rule 5 | 7/12 | 5 | 13 | 6 | 13/390 |
| frozen best + rule 6 | 6/12 | 6 | 12 | 6 | 12/390 |
| frozen best + rules 5 and 6 | 9/12 | 3 | 21 | 12 | 21/390 |

By design: rule 5 caught 7/7 damaged documents whose second copy was correct and 0/5 with
identical damage; rule 6 caught every drop and double (6/6) and no swap or substitute (0/6).
No clean control was routed. Escaped under best + 5 + 6: b_001 and b_017 (identical swap),
b_019 (identical substitute), all with confidence 98.

### Caveats
- **Single run, one generator.** One extraction of 30 documents from one generator and seed.
- **12 real damage cases.** Every catch rate above rests on 3 documents per damage type.
- **Author-written traps.** The false positives come from traps the same author designed
  (6 per rule, 12 of 30 documents), so the false-positive *count* reflects the design, not a
  real-world rate; the clean controls (0 routed) are the only "normal" documents.
- **Identical swaps and identical damage cannot be caught from the page.** When both copies
  carry the same swapped or substituted digits, the number looks normal and consistent; only an
  outside source (PO match, supplier statement, ERP lookup) could catch it. Identical drops and
  doubles are caught only because the digit count changes.
- Two US suppliers (Hearthstone Janitorial, Kettle Creek Coffee) have no "XX-NNNN" history, so
  rule 6 would route all their normal invoices; they were left out of this batch by design.

## Invoice routing: confidence 90 on a fresh batch

Question: does a confidence threshold of 90 on its own route the invoice numbers whose two printed
copies disagree (they came back at confidence 80-92 in batch3), without the trap false positives of
rules 5 and 6? Variants, predictions and the "held up" thresholds were frozen in `frozen_rules_90.json`
(commit 12de5a0) before `batch4/` existed (`make_batch.py --noisy-c --seed 2028`, same design as
batch3, commit 737a2d0). One extraction run (`runs/batch4/batch-20261211-160231.json`, $1.3373);
report from `threshold90_test.py` saved as `runs/threshold90-20261211-160356.txt` (`runs/` is
gitignored). Error = extracted value != key; only adjudication is `adjudication_rules_v2.json`
total_only_no_lines (applied 0 times). 12 invoice_number errors, no other field wrong.

| Variant | Caught (inv#) | 2nd copy correct | Identical damage | inv# false pos | All fields routed | All-fields false pos |
|---|---|---|---|---|---|---|
| T90 alone | 3/12 | 3/7 | 0/5 | 0 | 55/390 | 52 (all dates) |
| T85 alone | 0/12 | 0/7 | 0/5 | 0 | 4/390 | 4 |
| T90 + rule 3 | 3/12 | 3/7 | 0/5 | 0 | 55/390 | 52 |
| T90 + rules 3, 5, 6 | 9/12 | 7/7 | 2/5 | 12 | 73/390 | 64 |
| old best (T70 + r3) + rules 5, 6 | 9/12 | 7/7 | 2/5 | 12 | 21/390 | 12 |

**The main prediction did not hold.** T90 alone routed 3 of 7 second-copy-correct errors (threshold:
at least 5). Their confidences were 85, 85, 85, 92, 93, 95, 96 (batch3: 80, 85, 85, 85, 85, 85, 92):
four came back at 92 or above. Identical-damage errors were again all 98 and none was routed, as
predicted. The other predictions held: T85 caught almost nothing (0/7), rule 3 routed nothing, T90 +
rules 3, 5, 6 escaped exactly the 3 identical swaps/substitute (b_007, b_023, b_030) with 12 trap false
positives, the threshold added no catch on top of rules 5 and 6, and T90 on all fields routed about 50
correct date fields (dates at 85-88). Rules 5 and 6 reproduced their batch3 result exactly (9/12, 12 FP).

### Caveats
- **Single run, one generator.** One extraction of 30 documents from one generator and seed; the
  batch3 result (6/7 at T90) and this one (3/7) are two runs, which is enough to show the confidence
  signal is unstable, not to estimate how often it works.
- **12 real damage cases.** 7 second-copy-correct and 5 identical-damage documents per batch.
- **Confidence is the model's self-report.** It is not calibrated; the same kind of damage came back
  at 85 in one document and 96 in another.
- **Author-written traps and controls**; the false-positive counts reflect the design.
