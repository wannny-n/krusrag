"""Usage: .venv/Scripts/python scripts/ingest_corpus.py"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from kh_rag.ingest import Ingestor

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=ROOT / "inspection")
    parser.add_argument("--output", type=Path, default=ROOT / "data")
    parser.add_argument("--reports", type=Path, default=ROOT / "reports")
    args = parser.parse_args()
    Ingestor(args.input, args.output, args.reports).run()
