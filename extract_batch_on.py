"""Run extract_batch.py, unchanged, on another batch folder.

Usage:
    python3 extract_batch_on.py batch2

extract_batch.py's prompt, schema, model call and output format are used as they are; only
its input folder (BATCH) and output folder (RUNS) are pointed elsewhere. The run is written
to runs/<folder>/batch-<timestamp>.json so it never becomes the "newest" batch-1 run.
"""
import sys
from pathlib import Path

import extract_batch

ROOT = Path(__file__).resolve().parent


def main(argv):
    if len(argv) != 1:
        raise SystemExit("usage: extract_batch_on.py <batch folder>")
    folder = Path(argv[0])
    folder = folder if folder.is_absolute() else ROOT / folder
    if not (folder / "segments.json").is_file():
        raise SystemExit(f"not a batch folder (no segments.json): {folder}")
    extract_batch.BATCH = folder
    extract_batch.RUNS = ROOT / "runs" / folder.name
    return extract_batch.main()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
