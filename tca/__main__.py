"""Run the full review: python -m tca --seed 7 --orders 400 --out reports"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

from . import db, report
from .simulate import SimConfig, simulate


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Transaction cost analysis on synthetic equity executions.")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--orders", type=int, default=400)
    ap.add_argument("--out", type=Path, default=Path("reports"))
    ap.add_argument("--db", type=Path, default=None, help="optional SQLite file to keep the data in")
    args = ap.parse_args(argv)

    t0 = time.perf_counter()
    tables = simulate(SimConfig(seed=args.seed, n_orders=args.orders))
    if args.db is not None:
        args.db.unlink(missing_ok=True)
    con = db.connect(args.db or ":memory:")
    db.load(con, tables)
    fills, orders = db.fill_metrics(con), db.order_metrics(con)

    args.out.mkdir(parents=True, exist_ok=True)
    report.write_markdown(args.out / "tca_report.md", fills, orders, args.seed)
    report.write_excel(args.out / "tca_review.xlsx", fills, orders)
    print(f"{len(orders)} orders, {len(fills):,} fills -> {args.out}/tca_report.md, "
          f"{args.out}/tca_review.xlsx ({time.perf_counter() - t0:.1f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
