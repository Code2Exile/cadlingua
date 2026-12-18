#!/usr/bin/env python3
"""ODA File Converter: how it is found, and that a .dwg run keeps stdout clean.

No real ODA here (it is not installed and cannot be redistributed). A fake converter, a small
script with ODA's argument shape (in_dir out_dir version type recurse audit), copies the file and
changes its extension, which is enough to check discovery by environment variable, by install
folder (newest version wins) and by PATH, and that the whole .dwg -> .dxf -> translate -> .dwg
round trip through the CLI leaves stdout as plain JSON.

Run:  python engine/tests/test_oda_discovery.py
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from cadlingua import oda  # noqa: E402

FAKE_PY = r'''import os
import sys
from pathlib import Path
# A fake "DWG" is DXF text behind a one-line header, so ezdxf cannot read it as DXF (like a real DWG).
HEADER = b"FAKEDWG\n"
src, dst, _version, kind = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4].upper()
if kind == "DWG" and os.environ.get("FAKE_ODA_FAILS_BACK"):
    sys.exit(1)            # a converter that reads the DWG but cannot write one back
for f in src.iterdir():
    data = f.read_bytes()
    if kind == "DXF":      # DWG -> DXF
        data = data[len(HEADER):] if data.startswith(HEADER) else data
    else:                  # DXF -> DWG
        data = HEADER + data
    (dst / (f.stem + "." + kind.lower())).write_bytes(data)
'''


def _make_fake_oda(folder: Path) -> Path:
    """A launcher with ODA's command line; returns the executable path."""
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / "fake_oda.py"
    script.write_text(FAKE_PY, encoding="utf-8")
    if os.name == "nt":
        exe = folder / "ODAFileConverter.cmd"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        exe = folder / "ODAFileConverter"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    return exe


def _clean_env(**extra):
    env = {k: v for k, v in os.environ.items()
           if k not in ("DEEPL_API_KEY", "ENGINE_MOCK", "ENGINE_DEMO", oda.ENV_VAR)}
    env.update(PYTHONIOENCODING="utf-8", **extra)
    return env


def test_env_var_file_and_folder():
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "ODAFileConverter.exe"
        exe.write_bytes(b"")
        for value in (str(exe), tmp):
            os.environ[oda.ENV_VAR] = value
            try:
                assert oda.find_oda_converter() == exe, value
            finally:
                os.environ.pop(oda.ENV_VAR, None)
        os.environ[oda.ENV_VAR] = str(Path(tmp) / "nope")
        try:
            assert oda.find_oda_converter() != Path(tmp) / "nope"   # bad value: falls through, no crash
        finally:
            os.environ.pop(oda.ENV_VAR, None)
    print("  [PASS] CADLINGUA_ODA_PATH accepts the executable or its folder; a bad value does not crash")


def test_install_folders_newest_version_wins():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "ODA"
        for name in ("ODAFileConverter 25.12.0", "ODAFileConverter 26.4.0", "ODA File Converter 9.9.0",
                     "ODA File Converter 27.11.0", "ODAFileConverter 27.9.0", "Other Tool 99.0"):
            (root / name).mkdir(parents=True)
            (root / name / "ODAFileConverter.exe").write_bytes(b"")
        saved = oda._install_roots
        oda._install_roots = lambda: [root]
        try:
            found = oda._from_install_folders()
        finally:
            oda._install_roots = saved
    assert found is not None and found.parent.name == "ODA File Converter 27.11.0", found
    print("  [PASS] install folders, with or without spaces (the official MSI uses spaces): 27.11 beats 27.9, numeric order")


def test_path_lookup():
    with tempfile.TemporaryDirectory() as tmp:
        exe = _make_fake_oda(Path(tmp))
        saved_roots, saved_path = oda._install_roots, os.environ.get("PATH", "")
        oda._install_roots = lambda: []
        os.environ["PATH"] = tmp + os.pathsep + saved_path
        os.environ.pop(oda.ENV_VAR, None)
        try:
            found = oda.find_oda_converter()
        finally:
            oda._install_roots = saved_roots
            os.environ["PATH"] = saved_path
    assert found is not None and found.stem.lower() == "odafileconverter", found
    print("  [PASS] found through PATH")


def test_dwg_round_trip_keeps_stdout_json():
    """The fake 'DWG' is DXF text with a .dwg name: enough to follow the whole round trip."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        exe = _make_fake_oda(tmp / "oda with space")
        dwg = tmp / "piece.dwg"
        dwg.write_bytes(b"FAKEDWG\n" + (REPO / "public_corpus" / "demo_piece_es.dxf").read_bytes())
        out = tmp / "piece_DE.dwg"
        r = subprocess.run([sys.executable, "-m", "cadlingua.cli", str(dwg), "--target", "DE", "-o", str(out)],
                           cwd=ROOT, env=_clean_env(ENGINE_DEMO="1", **{oda.ENV_VAR: str(exe)}),
                           capture_output=True, text=True, timeout=180)
        assert r.returncode == 0, (r.returncode, r.stderr[-500:])
        summary = json.loads(r.stdout)            # stdout must be JSON and nothing else
        assert summary["ok"] is True and summary["demo"] is True, summary
        assert "=== " not in r.stdout and "EJECUTANDO" not in r.stdout
        assert out.exists(), "the fake converter should have written the .dwg back"
        assert "[DE] CHAPA DE ACERO" in out.read_text(encoding="utf-8", errors="ignore")
    print("  [PASS] .dwg -> .dxf -> translate -> .dwg through the CLI: stdout is plain JSON, output written")


def test_dwg_summary_counts_gaps_of_the_converted_dxf():
    """A table inside a DWG must not pass in silence: the summary scans the DXF the converter made."""
    import ezdxf
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        exe = _make_fake_oda(tmp / "oda")
        doc = ezdxf.new("R2010")
        doc.modelspace().add_text("PLANO GENERAL").set_placement((0, 0))
        table = doc.blocks.new("*T1")                      # an AutoCAD table keeps its text here
        for word in ("Titulo", "Cantidad"):
            table.add_text(word)
        dwg = tmp / "table.dwg"
        dxf = tmp / "table.dxf"
        doc.saveas(str(dxf))
        dwg.write_bytes(b"FAKEDWG\n" + dxf.read_bytes())  # fake "DWG": not readable as DXF
        r = subprocess.run([sys.executable, "-m", "cadlingua.cli", str(dwg), "--target", "DE",
                            "-o", str(tmp / "table_DE.dwg")],
                           cwd=ROOT, env=_clean_env(ENGINE_DEMO="1", **{oda.ENV_VAR: str(exe)}),
                           capture_output=True, text=True, timeout=180)
        assert r.returncode == 0, (r.returncode, r.stderr[-500:])
        summary = json.loads(r.stdout)
    assert summary.get("anonymous_block_text_count", 0) >= 2, summary
    assert "gdt_lossy_count" in summary and "proxy_entity_count" in summary, summary
    print(f"  [PASS] .dwg summary carries the gap counters (anonymous_block_text_count={summary['anonymous_block_text_count']})")


def test_failed_conversion_back_names_the_file_that_exists():
    """If the converter cannot write the DWG back, the translation is kept as DXF. The summary
    used to say ok, exit 0, and name the .dwg that was never written."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        exe = _make_fake_oda(tmp / "oda")
        dwg = tmp / "piece.dwg"
        dwg.write_bytes(b"FAKEDWG\n" + (REPO / "public_corpus" / "demo_piece_es.dxf").read_bytes())
        out = tmp / "piece_DE.dwg"
        r = subprocess.run([sys.executable, "-m", "cadlingua.cli", str(dwg), "--target", "DE", "-o", str(out)],
                           cwd=ROOT, env=_clean_env(ENGINE_DEMO="1", FAKE_ODA_FAILS_BACK="1", **{oda.ENV_VAR: str(exe)}),
                           capture_output=True, text=True, timeout=180)
        assert r.returncode == 1, (r.returncode, r.stderr[-500:])
        summary = json.loads(r.stdout)
        kept = tmp / "piece_DE.dxf"
        assert summary["ok"] is False and summary["output"] == str(kept), summary
        assert not out.exists() and kept.is_file(), sorted(p.name for p in tmp.iterdir())
        assert "could not be converted back to DWG" in summary["error"] and "piece_DE.dxf" in summary["error"]
        assert "ERROR: The translated drawing could not be converted back to DWG" in r.stderr, r.stderr[-400:]
        assert "[DE] CHAPA DE ACERO" in kept.read_text(encoding="utf-8", errors="ignore")
        manifest = json.loads(Path(summary["manifest"]).read_text(encoding="utf-8"))
        assert manifest["output"]["path"] == str(kept) and manifest["delivery"] == "delivered", manifest["output"]
    print("  [PASS] conversion back to DWG fails: exit 1, ok false, the summary and the manifest name "
          "the .dxf that exists, one ERROR line")


def test_failed_conversion_back_never_overwrites_an_existing_dxf():
    """The DXF kept when the DWG cannot be written back went to <output>.dxf even if a drawing of
    the user's was already there, and replaced it. It now goes to the first free name."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        exe = _make_fake_oda(tmp / "oda")
        dwg = tmp / "piece.dwg"
        dwg.write_bytes(b"FAKEDWG\n" + (REPO / "public_corpus" / "demo_piece_es.dxf").read_bytes())
        out = tmp / "piece_DE.dwg"
        mine = tmp / "piece_DE.dxf"
        mine.write_bytes(b"the user's own drawing")
        (tmp / "piece_DE-2.dxf").write_bytes(b"and another one")
        r = subprocess.run([sys.executable, "-m", "cadlingua.cli", str(dwg), "--target", "DE", "-o", str(out)],
                           cwd=ROOT, env=_clean_env(ENGINE_DEMO="1", FAKE_ODA_FAILS_BACK="1", **{oda.ENV_VAR: str(exe)}),
                           capture_output=True, text=True, timeout=180)
        assert r.returncode == 1, (r.returncode, r.stderr[-500:])
        assert mine.read_bytes() == b"the user's own drawing", "an existing DXF was overwritten"
        assert (tmp / "piece_DE-2.dxf").read_bytes() == b"and another one"
        kept = tmp / "piece_DE-3.dxf"
        summary = json.loads(r.stdout)
        assert summary["ok"] is False and summary["output"] == str(kept), summary
        assert "[DE] CHAPA DE ACERO" in kept.read_text(encoding="utf-8", errors="ignore")
        manifest = json.loads(Path(summary["manifest"]).read_text(encoding="utf-8"))
        assert manifest["output"]["path"] == str(kept), manifest["output"]
    print("  [PASS] conversion back to DWG fails with piece_DE.dxf and piece_DE-2.dxf already there: both "
          "intact, the translation kept as piece_DE-3.dxf, named in the summary and the manifest")


def test_missing_oda_gives_one_actionable_line():
    with tempfile.TemporaryDirectory() as tmp:
        dwg = Path(tmp) / "x.dwg"
        dwg.write_bytes(b"AC1027")
        env = _clean_env(ENGINE_DEMO="1", PATH=str(Path(sys.executable).parent))
        code = ("import sys; sys.path.insert(0, '.'); from cadlingua import oda; "
                "oda._install_roots = lambda: []; from cadlingua import cli; "
                f"sys.exit(cli.main([r'{dwg}', '-o', r'{Path(tmp) / 'o.dwg'}']))")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 1, r.returncode
    err = [l for l in r.stderr.splitlines() if l.startswith("ERROR")]
    assert len(err) == 1 and "oda_file_converter" in err[0] and "CADLINGUA_ODA_PATH" in err[0], r.stderr[-400:]
    print("  [PASS] no ODA: one ERROR line with the download page and CADLINGUA_ODA_PATH")


if __name__ == "__main__":
    import traceback
    tests = [test_env_var_file_and_folder, test_install_folders_newest_version_wins, test_path_lookup,
             test_dwg_round_trip_keeps_stdout_json, test_dwg_summary_counts_gaps_of_the_converted_dxf,
             test_failed_conversion_back_names_the_file_that_exists,
             test_failed_conversion_back_never_overwrites_an_existing_dxf,
             test_missing_oda_gives_one_actionable_line]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\noda-discovery: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
