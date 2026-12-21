from __future__ import annotations

import json

from recalldeck.cli import main


def test_cli_import_and_stats_smoke(tmp_path, capsys) -> None:
    db_path = tmp_path / "cli.db"
    md_path = tmp_path / "notes.md"
    md_path.write_text(
        "### 核心\n"
        "1. **1840 鸦片战争**\n"
        "   核心：中国开始沦为半殖民地半封建社会。\n",
        encoding="utf-8",
    )

    rc_import = main(
        [
            "--db",
            str(db_path),
            "import",
            str(md_path),
            "--deck",
            "vocabulary",
            "--home",
            "self",
        ]
    )
    assert rc_import == 0
    out_import = capsys.readouterr().out
    assert "1 entries added" in out_import

    rc_stats = main(["--db", str(db_path), "stats", "--deck", "vocabulary"])
    assert rc_stats == 0
    stats_data = json.loads(capsys.readouterr().out)
    assert stats_data["decks"] == 1
    assert stats_data["cards_total"] == 0
    assert stats_data["due_now"] == 0


def test_reimport_same_file_does_not_duplicate_entries(tmp_path, capsys):
    md = tmp_path / "notes.md"
    md.write_text(
        "### 章节\n\n1. **标题甲**\n   核心：内容甲。\n\n2. **标题乙**\n   核心：内容乙。\n",
        encoding="utf-8",
    )
    db = str(tmp_path / "t.db")
    assert main(["--db", db, "import", str(md), "--deck", "D"]) == 0
    assert main(["--db", db, "import", str(md), "--deck", "D"]) == 0
    out = capsys.readouterr().out
    assert "0 entries added, 2 duplicates skipped" in out
