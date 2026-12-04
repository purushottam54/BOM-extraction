"""Compare extracted BOM row counts against tests/expected_counts.py."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from expected_counts import EXPECTED


def main() -> int:
    out_dir = Path("out")
    total_pages = 0
    exact_matches = 0

    print(f"{'PDF':<24} | {'PAGE':>4} | {'EXPECTED':>8} | {'GOT':>5} | STATUS")
    print("-" * 60)

    for stem, exp_pages in EXPECTED.items():
        json_path = out_dir / f"{stem}.json"
        if not json_path.exists():
            print(f"{stem:<24} | MISSING {json_path}")
            continue

        data = json.loads(json_path.read_text(encoding="utf-8"))
        got_by_page = {
            p["page"]: sum(len(b["rows"]) for b in p["boms"])
            for p in data["pages"]
        }

        all_pages = sorted(set(exp_pages) | {pg for pg, cnt in got_by_page.items() if cnt > 0})
        for pg in all_pages:
            exp = exp_pages.get(pg, 0)
            got = got_by_page.get(pg, 0)
            total_pages += 1
            if exp == got:
                exact_matches += 1
                status = "OK"
            else:
                status = f"DIFF ({got - exp:+d})"
            print(f"{stem:<24} | {pg:4d} | {exp:8d} | {got:5d} | {status}")

    print("-" * 60)
    print(f"Matched {exact_matches} / {total_pages} BOM pages.")
    return 0 if exact_matches == total_pages else 1


if __name__ == "__main__":
    raise SystemExit(main())
