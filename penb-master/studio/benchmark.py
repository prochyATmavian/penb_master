"""Reproduce the two interviews offline without sending documents or changing a project."""
import argparse
import json
from pathlib import Path

from . import building, model_extract, records
from .engine import penb


def report(path):
    ex = records.read(path)
    if not ex:
        raise ValueError("Chybí uložený rozbor.")
    cache = model_extract.load(path.parent, ex)
    if not cache:
        raise ValueError("Pro tento rozbor chybí model. V kroku Doplnění údajů nejprve zvolte V2.")
    # Do not export the path, project identifiers, original content or user answers.
    return dict(input_hash=penb.digest(ex), model_hash=penb.digest(cache["data"]),
                settings=cache.get("settings", {}),
                results=[building.compare(ex, cache, state) for state in model_extract.STATES])


def main():
    parser = argparse.ArgumentParser(description="Porovnání otázek V1 a V2 bez volání AI")
    parser.add_argument("extraction", type=Path, nargs="+", help="Soubor extraction.json z projektu")
    args = parser.parse_args()
    try:
        results = [report(path) for path in args.extraction]
    except (ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
