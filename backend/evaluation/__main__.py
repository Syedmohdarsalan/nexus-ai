"""Run from backend with python -m evaluation."""
import argparse
import json
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Write aggregate JSON to this file. Defaults to stdout.")
    args = parser.parse_args()
    # Importing the production policy registers SQLAlchemy models. Isolate that
    # initialization from the local workspace even when DATABASE_URL is configured.
    os.environ["DATABASE_URL"] = "sqlite://"
    from .benchmark import run

    report = json.dumps(run(), indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.write_text(report, encoding="utf-8")
    else:
        print(report, end="")


if __name__ == "__main__":
    main()
