"""Extract key terms from contracts/C*.txt with `claude -p`, with a supporting quote per term.

Reuses extract.ask_claude, so the CLAUDE.md isolation and the no-tools settings are the same
as for the invoice extractor.

Usage:
    python3 contract_extract.py                       # baseline instruction, every contract
    python3 contract_extract.py --instruction strict  # strict instruction (kept for later)
    python3 contract_extract.py --instruction examples  # strict + worked examples
    python3 contract_extract.py --contracts contracts_heldout --instruction strict
    python3 contract_extract.py C3                    # one contract
Writes runs/contracts-<stamp>/C1.json ... (extraction + cost) and run.json (instruction, costs).
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from extract import ask_claude

ROOT = Path(__file__).resolve().parent
CONTRACTS = ROOT / "contracts"
RUNS = ROOT / "runs"

CONTRACT_PROMPT_BASELINE = (
    "Extract the key terms from this contract. For each term, give the section number "
    "and the exact words from the contract that support it."
)
# Not used yet: kept for a later comparison run.
CONTRACT_PROMPT_STRICT = (
    CONTRACT_PROMPT_BASELINE + " "
    "Use only what the contract itself states. If the contract has no clause for a term, return "
    "null for that term's values, section and quote (an empty list for termination sections and "
    "quotes), and false for has_cap or auto_renews; never fill a gap from general knowledge or "
    "from a different clause. Give section numbers exactly as printed (for example 12.1 or 3), "
    "the most specific subsection that contains the supporting words. Copy each quote character "
    "for character from that section, without changing, shortening inside, or joining words. "
    "Do not treat payment terms, cure periods for breach or insolvency rights as termination "
    "for convenience, and do not treat exclusions of indirect loss as a liability cap."
)
# Strict rule + convenience-only termination sections + three worked examples
# (examples_contract.txt, frozen before the held-out contracts existed).
CONTRACT_PROMPT_EXAMPLES = (
    CONTRACT_PROMPT_STRICT + " "
    "termination.sections must list only the section(s) that give a right to terminate for "
    "convenience (without cause), never breach, insolvency or non-payment termination."
    " Worked examples follow.\n\n"
    + (ROOT / "examples_contract.txt").read_text(encoding="utf-8")
)
INSTRUCTIONS = {"baseline": CONTRACT_PROMPT_BASELINE, "strict": CONTRACT_PROMPT_STRICT,
                "examples": CONTRACT_PROMPT_EXAMPLES}

N = lambda t: {"type": [t, "null"]}
STR_LIST = {"type": "array", "items": {"type": "string"}}


def obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


CONTRACT_SCHEMA = obj({
    "governing_law": obj({"value": N("string"), "section": N("string"), "quote": N("string")}),
    "termination": obj({"for_convenience": N("boolean"), "notice_days": N("integer"),
                        "sections": STR_LIST, "quotes": STR_LIST}),
    "liability_cap": obj({"has_cap": {"type": "boolean"}, "amount": N("number"), "currency": N("string"),
                          "basis": N("string"), "section": N("string"), "quote": N("string")}),
    "auto_renewal": obj({"auto_renews": {"type": "boolean"}, "renewal_term_months": N("integer"),
                         "opt_out_notice_days": N("integer"), "section": N("string"), "quote": N("string")}),
    "confidentiality": obj({"term_years": N("integer"), "section": N("string"), "quote": N("string")}),
})


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("only", nargs="*", metavar="CONTRACT", help="e.g. C1 C3 (default: all)")
    ap.add_argument("--instruction", choices=sorted(INSTRUCTIONS), default="baseline")
    ap.add_argument("--contracts", default=str(CONTRACTS), help="folder of C*.txt (default contracts)")
    ap.add_argument("--keys", help="answer-key folder, recorded in run.json (default <contracts>/keys)")
    args = ap.parse_args(argv)
    contracts_dir = Path(args.contracts).resolve()
    keys_dir = Path(args.keys).resolve() if args.keys else contracts_dir / "keys"

    paths = sorted(contracts_dir.glob("C*.txt"), key=lambda p: int(p.stem[1:]) if p.stem[1:].isdigit() else 0)
    if args.only:
        want = {Path(c).stem for c in args.only}
        paths = [p for p in paths if p.stem in want]
        if len(paths) != len(want):
            raise SystemExit(f"unknown contract(s): {sorted(want - {p.stem for p in paths})}")

    out_dir = RUNS / f"contracts-{datetime.now():%Y%m%d-%H%M%S}"
    out_dir.mkdir(parents=True, exist_ok=False)
    instruction = INSTRUCTIONS[args.instruction]

    costs = {}
    for p in paths:
        extraction, cost = ask_claude(instruction, p.read_text(encoding="utf-8"), CONTRACT_SCHEMA)
        costs[p.stem] = round(cost, 6)
        record = {"contract": p.name, "instruction": args.instruction, "extraction": extraction,
                  "cost_usd": costs[p.stem]}
        (out_dir / f"{p.stem}.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
        print(f"{p.stem}  ${cost:.4f}")

    total = round(sum(costs.values()), 6)
    (out_dir / "run.json").write_text(json.dumps(
        {"instruction": args.instruction, "prompt": instruction,
         "contracts": str(contracts_dir.relative_to(ROOT)), "keys": str(keys_dir.relative_to(ROOT)),
         "cost_usd": costs, "total_cost_usd": total},
        indent=2) + "\n")
    print(f"\n{len(paths)} contract(s), instruction={args.instruction}, total cost ${total:.4f}, "
          f"results in {out_dir.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
