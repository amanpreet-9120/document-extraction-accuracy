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
