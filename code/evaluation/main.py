"""Evaluator entry point.

Run from code/ after `python main.py` has produced runs/final and ../output.csv:
  python evaluation/main.py --run-dir runs/final --judge subq --workers 8

From the shipped traces only (no results.jsonl, no API key; judge off = deterministic checks only):
  python evaluation/main.py --traces traces/ --judge none --out evaluation/evaluation_from_traces.md

Writes evaluation/evaluation.md (one verdict per scored case) and evaluation/usage_report.md (only when run-dir has ledger.jsonl).
The checks live in eval/judge.py (deterministic verifier checks + an LLM judge on a different model).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval.report import main  # noqa: E402

if __name__ == "__main__":
    main()
