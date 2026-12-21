import json
import runpy
import sys

import pytest

from kibar import input_arbiter as ia


@pytest.mark.parametrize("state,code", [(False, 0), (True, 1), (None, 2)])
def test_check_only_reports_aggregate(monkeypatch, capsys, state, code):
    monkeypatch.setattr(sys, "argv", ["kibar", "--check"])
    monkeypatch.setattr(ia, "_windows_probe", lambda: None if state is None else lambda: state)
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("kibar", run_name="__main__")
    assert exc.value.code == code
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == ("gap", "busy", "unavailable")[code]
    assert set(result) == {"status", "waited_ms"}


def test_check_filtered(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["kibar", "--check", "--ignore-media-keys"])
    monkeypatch.setattr(ia, "_windows_probe", lambda **kw: lambda: not kw.get("ignore_media_keys"))
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("kibar", run_name="__main__")
    assert exc.value.code == 0
    assert json.loads(capsys.readouterr().out)["status"] == "gap"
