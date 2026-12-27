"""What the DWG path does when the ODA File Converter misbehaves. No real converter: `subprocess.run`
is replaced. The round trip that works is in test_oda_discovery.py."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cadlingua.engines import dwg as module  # noqa: E402
from cadlingua.postconditions import DeliveryRejected  # noqa: E402


@pytest.fixture
def work(tmp_path, monkeypatch):
    """A mixin with a converter that exists, a source file and a private temp folder to check for leftovers."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    engine = module.DwgMixin()
    engine.oda_path = tmp_path / "ODAFileConverter"
    engine.oda_path.write_bytes(b"")
    source = tmp_path / "piece.dwg"
    source.write_bytes(b"dwg")
    return SimpleNamespace(engine=engine, source=source, scratch=scratch, out=tmp_path / "out" / "piece.dxf")


def _converter(monkeypatch, returncode=0, place=None, error=None):
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        if error:
            raise error
        if place:
            target = Path(cmd[2]) / place
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"converted")
        return SimpleNamespace(returncode=returncode)

    monkeypatch.setattr(module.subprocess, "run", run)
    return calls


@pytest.mark.parametrize("place", ["piece.dxf", "piece/piece.dxf"])
def test_takes_the_result_from_the_folder_or_a_subfolder(work, monkeypatch, place):
    calls = _converter(monkeypatch, place=place)
    assert work.engine._convert_dwg_to_dxf(work.source, work.out) is True
    assert work.out.read_bytes() == b"converted"
    cmd, kwargs = calls[0]
    assert cmd[3:] == ["ACAD2018", "DXF", "0", "1"] and kwargs["timeout"] == 120
    assert not list(work.scratch.iterdir()), "temporary folders left behind"


@pytest.mark.parametrize("behaviour", [
    {"returncode": 1, "place": "piece.dxf"},                              # failed, whatever it wrote
    {"returncode": 0},                                                    # says ok and writes nothing
    {"error": subprocess.TimeoutExpired("oda", 120)},
    {"error": PermissionError("not executable")},
])
def test_a_failed_conversion_writes_nothing_and_cleans_up(work, monkeypatch, behaviour):
    _converter(monkeypatch, **behaviour)
    assert work.engine._convert_dwg_to_dxf(work.source, work.out) is False
    assert work.engine._convert_dxf_to_dwg(work.source, work.out.with_suffix(".dwg")) is False
    assert not work.out.parent.exists() and not list(work.scratch.iterdir())


def test_a_missing_converter_never_runs_anything(work, monkeypatch):
    calls = _converter(monkeypatch)
    work.engine.oda_path = None
    assert work.engine._convert_dwg_to_dxf(work.source, work.out) is False
    with pytest.raises(Exception, match="Failed to convert DWG to DXF"):
        work.engine._translate_dwg(work.source, work.out.with_suffix(".dwg"))
    assert calls == []


def test_a_rejected_drawing_is_not_converted_back(work, monkeypatch):
    calls = _converter(monkeypatch, place="piece.dxf")
    work.engine.manifest = {"rejected_output": "/tmp/x/piece.rejected.dxf"}

    def reject(source, target):
        raise DeliveryRejected("a number changed")

    work.engine._translate_dxf = reject
    with pytest.raises(DeliveryRejected):
        work.engine._translate_dwg(work.source, work.out.with_suffix(".dwg"))
    assert len(calls) == 1, "only DWG -> DXF may have run"
    assert work.engine.manifest["input"]["path"] == str(work.source)
    assert work.engine.manifest["rejected_output"] is None, "it was in a temporary folder that is gone"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
