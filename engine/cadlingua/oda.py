"""Find the ODA File Converter that the user installed (DWG <-> DXF).

CADlingua neither includes nor redistributes it: the Open Design Alliance licence lets non-members
use it for non-commercial applications only, so each user installs it from the official download
page. This module only looks for an installed copy; order of the search:

1. ``CADLINGUA_ODA_PATH``: the executable, or the folder that holds it.
2. Next to a frozen CADlingua executable, or in ``engine/cadlingua/ODAFileConverter/`` (the
   user's own copy; git-ignored).
3. The usual install folders: ``C:/Program Files/ODA/ODA File Converter 27.11.0/`` or ``ODAFileConverter*/`` (the newest
   version wins), ``C:/Program Files (x86)/ODA/...``, ``/Applications`` on macOS, ``/usr/bin`` and
   ``/opt/ODAFileConverter*`` on Linux.
4. ``PATH``.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

ENV_VAR = "CADLINGUA_ODA_PATH"
_NAMES = ("ODAFileConverter.exe", "ODAFileConverter")
# Install folders seen in the wild: "ODAFileConverter", "ODAFileConverter 26.4.0", and the official
# MSI's "ODA File Converter 27.11.0" (spaces), also "ODAFileConverter_QT6_..." on Linux.
_FOLDER_RX = re.compile(r"^oda[ _]?file[ _]?converter", re.IGNORECASE)


def _version_key(path: Path) -> tuple[int, ...]:
    """Sort key so that ``ODAFileConverter 26.4.0`` beats ``ODAFileConverter 25.12.0``."""
    return tuple(int(n) for n in re.findall(r"\d+", str(path.parent.name))) or (0,)


def _executable_in(folder: Path) -> Path | None:
    for name in _NAMES:
        candidate = folder / name
        if candidate.is_file():
            return candidate
    return None


def _from_env() -> Path | None:
    raw = os.environ.get(ENV_VAR, "").strip().strip('"')
    if not raw:
        return None
    path = Path(raw)
    found = path if path.is_file() else (_executable_in(path) if path.is_dir() else None)
    if found is None:
        logger.warning("%s=%s does not point to an ODA File Converter; searching the usual places", ENV_VAR, raw)
    return found


def _install_roots() -> list[Path]:
    roots: list[Path] = []
    if os.name == "nt":
        for var in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
            value = os.environ.get(var)
            if value:
                roots.append(Path(value) / "ODA")
        roots += [Path("C:/Program Files/ODA"), Path("C:/Program Files (x86)/ODA")]
    elif sys.platform == "darwin":
        roots.append(Path("/Applications"))
    else:
        roots += [Path("/usr/bin"), Path("/usr/local/bin"), Path("/opt")]
    seen: set[str] = set()
    return [r for r in roots if not (str(r).lower() in seen or seen.add(str(r).lower()))]


def _from_install_folders() -> Path | None:
    candidates: list[Path] = []
    for root in _install_roots():
        if not root.is_dir():
            continue
        direct = _executable_in(root)
        if direct:
            candidates.append(direct)
        for folder in sorted(root.iterdir()):
            if folder.is_dir() and _FOLDER_RX.match(folder.name):
                found = _executable_in(folder)
                if found is None and folder.suffix == ".app":
                    found = _executable_in(folder / "Contents" / "MacOS")
                if found:
                    candidates.append(found)
    return max(candidates, key=_version_key) if candidates else None


def find_oda_converter(package_dir: Path | None = None) -> Path | None:
    """Return the path of an installed ODA File Converter, or None (DXF input still works)."""
    found = _from_env()
    if found:
        logger.info("ODA File Converter from %s: %s", ENV_VAR, found)
        return found

    own_dirs: list[Path] = []
    if getattr(sys, "frozen", False):
        own_dirs.append(Path(sys.executable).parent / "ODAFileConverter")
    if package_dir is not None:
        own_dirs.append(package_dir / "ODAFileConverter")
    for folder in own_dirs:
        found = _executable_in(folder)
        if found:
            logger.info("ODA File Converter installed next to CADlingua: %s", found)
            return found

    found = _from_install_folders()
    if found:
        logger.info("ODA File Converter found at: %s", found)
        return found

    for name in _NAMES:
        on_path = shutil.which(name)
        if on_path:
            logger.info("ODA File Converter found in PATH: %s", on_path)
            return Path(on_path)

    logger.debug("ODA File Converter not found (only needed for .dwg input)")
    return None
