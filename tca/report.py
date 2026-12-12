"""Write the TCA review as a Markdown report and an Excel workbook with charts."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import metrics as m

HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
HEADER_FONT = Font(bold=True, color="FFFFFF")


def build_tables(fills: pd.DataFrame, orders: pd.DataFrame) -> dict[str, pd.DataFrame]:
    by_size = m.summarize_orders(m.add_size_bucket(orders), "size_bucket")
    by_size["size_bucket"] = by_size["size_bucket"].astype(str)
    by_size = by_size.merge(m.aggressive_by_size(fills, orders)[["size_bucket", "eff_spread_bps"]]
                            .rename(columns={"eff_spread_bps": "aggressive_spread_bps"}), on="size_bucket")
    return {
        "By size": by_size,
        "By strategy": m.summarize_orders(orders, "strategy"),
        "By client": m.summarize_orders(orders, "client"),
        "By venue": m.summarize_fills(fills, ["venue", "liquidity"]),
    }


def _md_table(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for row in df.itertuples(index=False):
        cells = [f"{v:,.2f}" if isinstance(v, float) else f"{v:,}" if isinstance(v, int) else str(v)
                 for v in (x.item() if hasattr(x, "item") else x for x in row)]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def write_markdown(path: Path, fills: pd.DataFrame, orders: pd.DataFrame, seed: int) -> None:
    tables = build_tables(fills, orders)
    parts = [
        "# Transaction Cost Analysis Review",
        "",
        f"Synthetic data, seed {seed}: {len(orders)} parent orders from 3 clients, "
        f"{len(fills):,} child fills across 3 venues and 6 symbols, over one trading day. "
        "Costs are in basis points (bps); a positive number means the client paid more than the benchmark.",
        "",
        "## Key findings",
        "",
        *[f"- {x}" for x in m.findings(fills, orders)],
        "",
        "## Suggested next steps",
        "",
        *[f"- {x}" for x in m.recommendations()],
        "",
    ]
    for name, df in tables.items():
        parts += [f"## {name}", "", _md_table(df), ""]
    parts += [
        "## How each number is calculated",
        "",
        "- **Implementation shortfall** = side x (average fill price - mid price when the order arrived) / arrival mid.",
        "- **Interval VWAP slippage** = side x (average fill price - market VWAP while the order was working) / VWAP.",
        "- **Effective spread** = 2 x side x (fill price - mid at the fill) / mid. Negative means the fill earned the spread.",
        "- **Markout at h seconds** = side x (mid h seconds later - fill price) / fill price. Negative means the price moved against the client after the fill.",
        "- Order results are weighted by notional value; fill results are weighted by shares.",
        "- The market tape used for VWAP does not include the client's own fills.",
        "",
    ]
    path.write_text("\n".join(parts), encoding="utf-8")


def _write_sheet(wb: Workbook, name: str, df: pd.DataFrame) -> None:
    ws = wb.create_sheet(name)
    ws.append(list(df.columns))
    for row in df.itertuples(index=False):
        ws.append([v.item() if hasattr(v, "item") else v for v in row])
    for cell in ws[1]:
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(horizontal="center", wrap_text=True)
    for i, col in enumerate(df.columns, start=1):
        letter = get_column_letter(i)
        ws.column_dimensions[letter].width = max(12, len(col) + 2)
        if df[col].dtype.kind == "f":
            fmt = "#,##0" if col.endswith("_cad") else "0.00"
            for c in ws[letter][1:]:
                c.number_format = fmt
    ws.freeze_panes = "A2"


def _bar_chart(ws, title: str, y_col: int, n_rows: int, anchor: str) -> None:
    chart = BarChart()
    chart.title, chart.y_axis.title = title, "bps"
    chart.add_data(Reference(ws, min_col=y_col, min_row=1, max_row=n_rows + 1), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=n_rows + 1))
    chart.height, chart.width, chart.legend = 7, 14, None
    ws.add_chart(chart, anchor)


def write_excel(path: Path, fills: pd.DataFrame, orders: pd.DataFrame) -> None:
    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    summary["A1"] = "Transaction Cost Analysis Review (synthetic data)"
    summary["A1"].font = Font(bold=True, size=14)
    r = 3
    for heading, lines in (("Key findings", m.findings(fills, orders)),
                           ("Suggested next steps", m.recommendations())):
        summary.cell(row=r, column=1, value=heading).font = Font(bold=True)
        r += 1
        for line in lines:
            c = summary.cell(row=r, column=1, value=line)
            c.alignment = Alignment(wrap_text=True, vertical="top")
            summary.row_dimensions[r].height = 45
            r += 1
        r += 1
    summary.column_dimensions["A"].width = 120

    tables = build_tables(fills, orders)
    for name, df in tables.items():
        _write_sheet(wb, name, df)
    _bar_chart(wb["By size"], "Aggressive fill cost by order size", 8, len(tables["By size"]), "J2")
    _bar_chart(wb["By strategy"], "Implementation shortfall by strategy", 4, len(tables["By strategy"]), "I2")

    order_cols = ["order_id", "client", "symbol", "side", "strategy", "qty", "pct_adv", "arrival_mid",
                  "avg_price", "interval_vwap", "participation", "shortfall_bps", "vwap_slippage_bps"]
    _write_sheet(wb, "Orders", orders[order_cols].round(4))
    wb.save(path)
