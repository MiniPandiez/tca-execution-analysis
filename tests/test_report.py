from openpyxl import load_workbook

from tca.__main__ import main


def test_cli_writes_markdown_and_excel(tmp_path):
    assert main(["--seed", "3", "--orders", "120", "--out", str(tmp_path), "--db", str(tmp_path / "tca.db")]) == 0
    md = (tmp_path / "tca_report.md").read_text(encoding="utf-8")
    assert "## Key findings" in md and "## By venue" in md
    wb = load_workbook(tmp_path / "tca_review.xlsx")
    assert wb.sheetnames == ["Summary", "By size", "By strategy", "By client", "By venue", "Orders"]
    assert len(wb["By size"]._charts) == 1 and len(wb["By strategy"]._charts) == 1
    assert wb["Orders"].max_row == 121
    assert (tmp_path / "tca.db").stat().st_size > 0
