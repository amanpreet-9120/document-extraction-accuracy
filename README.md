# Project 3: document extraction with `claude -p`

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
  the examples were frozen (commit d3bec6a).
- Scoring rules matter: governing-law values must match the key's wording (case-insensitive),
  and any value where the key says null / no clause counts as a fabrication.

## Invoice routing: rules 5 and 6 on a fresh batch

Rules frozen in `frozen_rules_56.json` (commit fb01141) before `batch3/` existed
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
