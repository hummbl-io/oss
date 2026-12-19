from __future__ import annotations

from governed_compression.cli import main


def test_main_reports_current_implementation_status(capsys) -> None:
    assert main() == 0
    assert capsys.readouterr().out.splitlines() == [
        "governed-compression: CPU reference core ready",
        "next steps: implement benchmark harness and method-specific backends",
    ]
