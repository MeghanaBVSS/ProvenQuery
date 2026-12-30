import sys
from importlib.metadata import version

import pytest

from provenquery import cli


def test_version_prints_installed_distribution_metadata(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["provenquery", "--version"])

    with pytest.raises(SystemExit) as exc:
        cli.main()

    assert exc.value.code == 0
    assert capsys.readouterr().out == f"provenquery {version('provenquery')}\n"
