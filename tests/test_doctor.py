import socket
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from prlconv.cli import app
from prlconv.doctor import check_environment
from prlconv.prl.length import Text, calculate_length


@pytest.fixture
def tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    revtex = tmp_path / "revtex4-2.cls"
    revtex.write_text(
        "% Previous release 4.2e\n\\ProvidesClass{revtex4-2}\n [2022/06/05 4.2f REVTeX]\n",
        encoding="ascii",
    )
    versions = {
        "pandoc": "pandoc 3.10.1\nFeatures: +server\n",
        "pdflatex": "pdfTeX 3.141592653",
        "latexmk": "Latexmk Version 4.87",
        "latexpand": "latexpand version v1.7",
        "kpsewhich": str(revtex),
    }

    def run(
        args: list[str], *, capture_output: bool, text: bool, timeout: int, check: bool
    ) -> subprocess.CompletedProcess[str]:
        tool = Path(args[0]).name
        assert args[1] == {"latexmk": "-v", "kpsewhich": "revtex4-2.cls"}.get(
            tool, "--version"
        )
        return subprocess.CompletedProcess(args, 0, versions[tool], "")

    monkeypatch.setattr(
        "prlconv.doctor.shutil.which",
        lambda tool: str(tmp_path / tool) if tool in versions else None,
    )
    monkeypatch.setattr("prlconv.doctor.subprocess.run", run)
    return versions


def test_m0_runs_offline(
    tools: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def block_connect(*args: object) -> None:
        pytest.fail("M0 must work with the network blocked")

    monkeypatch.setattr(socket.socket, "connect", block_connect)
    result = CliRunner().invoke(app, ["doctor"])
    assert result.exit_code == 0
    assert result.output.count("[OK]") == 5
    assert calculate_length([Text(4)]).total == 4


def test_doctor_reports_all_unavailable_or_old_tools(tools: dict[str, str]) -> None:
    tools["pandoc"] = "pandoc 3.9.9"
    del tools["latexpand"]
    Path(tools["kpsewhich"]).write_text(
        "\\ProvidesClass{revtex4-2}\n [2020/10/03 4.2e REVTeX]\n", encoding="ascii"
    )
    result = CliRunner().invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert result.output.count("[FAIL]") == 3
    assert "Version 3.10 or newer required." in result.output
    assert "brew install pandoc" in result.output
    assert "latexpand  Missing from PATH." in result.output
    assert "4.2e" in result.output
    assert "REVTeX 4.2f or newer is required." in result.output


def test_doctor_handles_unreadable_revtex_path(tools: dict[str, str]) -> None:
    tools["kpsewhich"] = str(Path(tools["kpsewhich"]).with_name("missing.cls"))
    revtex = check_environment()[-1]
    assert revtex.hint
    assert "Could not locate or read revtex4-2.cls" in revtex.detail
