"""DWG input and output through the ODA File Converter the user installed."""
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ..manifest import sha256_of
from ..oda import find_oda_converter
from ..postconditions import DeliveryRejected


def _free_name(path: Path) -> Path:
    """`path` if nothing is there yet, else `<stem>-2<suffix>`, `<stem>-3<suffix>`... that is free."""
    candidate, n = path, 1
    while candidate.exists():
        n += 1
        candidate = path.with_name(f"{path.stem}-{n}{path.suffix}")
    return candidate


logger = logging.getLogger(__name__)


class DwgMixin:
    def _find_oda_converter(self):
        """Find the ODA File Converter the user installed (see cadlingua/oda.py)."""
        return find_oda_converter(Path(__file__).parent.parent)

    def _get_subprocess_args(self):
        """Get appropriate subprocess arguments based on environment"""
        args = {}

        # If running from PyInstaller executable
        if getattr(sys, 'frozen', False):
            if os.name == 'nt':  # Windows
                # Create STARTUPINFO for Windows
                si = subprocess.STARTUPINFO()
                # Use CREATE_NEW_CONSOLE to show ODA window
                si.dwFlags = subprocess.CREATE_NEW_CONSOLE
                args['startupinfo'] = si

                # Also set environment to reset PyInstaller paths
                env = os.environ.copy()
                # Reset LD_LIBRARY_PATH to avoid conflicts
                if 'LD_LIBRARY_PATH' in env:
                    del env['LD_LIBRARY_PATH']
                # Set flag to reset PyInstaller environment
                env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
                args['env'] = env
        else:
            # Running from Python - use CREATE_NEW_CONSOLE directly
            if os.name == 'nt':
                args['creationflags'] = subprocess.CREATE_NEW_CONSOLE

        # Always redirect pipes to avoid blocking
        args['stdout'] = subprocess.PIPE
        args['stderr'] = subprocess.PIPE
        args['stdin'] = subprocess.PIPE

        return args

    def _translate_dwg(self, input_file, output_file):
        """Handle DWG translation with conversion"""
        logger.info(f"Processing DWG file: {input_file}")

        # Create temp directory for conversions
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)

            # Step 1: Convert DWG to DXF
            logger.info("Converting DWG to DXF...")
            temp_dxf = temp_path / f"{input_file.stem}.dxf"

            if not self._convert_dwg_to_dxf(input_file, temp_dxf):
                raise Exception("Failed to convert DWG to DXF")

            # Step 2: Translate DXF
            logger.info("Translating DXF...")
            translated_dxf = temp_path / f"{input_file.stem}_translated.dxf"
            try:
                self._translate_dxf(temp_dxf, translated_dxf)
            except DeliveryRejected:
                self._manifest_for_dwg(input_file, None)
                raise

            # Step 3: Convert back to DWG
            logger.info("Converting translated DXF back to DWG...")
            if not self._convert_dxf_to_dwg(translated_dxf, output_file):
                # If conversion back fails, at least save as DXF, under a name no file has yet:
                # <output>.dxf may be another drawing of the user's.
                kept = _free_name(output_file.with_suffix('.dxf'))
                logger.warning(f"Could not convert back to DWG, saving as DXF: {kept}")
                shutil.copy2(translated_dxf, kept)
                self._manifest_for_dwg(input_file, kept)
                return kept

            logger.info(f"Successfully translated DWG: {output_file}")
            self._manifest_for_dwg(input_file, output_file)
            return output_file

    def _manifest_for_dwg(self, dwg_file, delivered_file):
        """Point the manifest at the user's files: the checks ran on the DXF in between."""
        manifest = getattr(self, "manifest", None)
        if not manifest:
            return
        manifest["input"] = {"path": str(dwg_file), "sha256": sha256_of(dwg_file)}
        manifest["validated_as"] = "DXF converted from the DWG by the ODA File Converter"
        if delivered_file is None:
            manifest["rejected_output"] = None      # it was a temporary DXF, already gone
        else:
            manifest["output"] = {"path": str(delivered_file), "sha256": sha256_of(delivered_file)}

    def _run_oda_converter(self, cmd, operation_name):
        """Run ODA converter with robust error handling"""
        try:
            logger.info(f"Running ODA Converter for {operation_name}")

            # Get appropriate subprocess arguments
            subprocess_args = self._get_subprocess_args()

            # Try different methods based on environment
            if getattr(sys, 'frozen', False):
                # Method 1: Try with STARTUPINFO
                try:
                    result = subprocess.run(cmd, timeout=120, **subprocess_args)
                    if result.returncode == 0:
                        return True
                except Exception as e:
                    logger.warning(f"Method 1 failed: {e}")

                # Method 2: Try with shell=True
                try:
                    logger.info("Trying shell=True method...")
                    result = subprocess.run(
                        ' '.join([f'"{str(c)}"' if ' ' in str(c) else str(c) for c in cmd]),
                        shell=True,
                        timeout=120,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE
                    )
                    if result.returncode == 0:
                        return True
                except Exception as e:
                    logger.warning(f"Method 2 failed: {e}")

                # Method 3: Try without any special flags
                try:
                    logger.info("Trying simple subprocess...")
                    result = subprocess.run(cmd, timeout=120)
                    return result.returncode == 0
                except Exception as e:
                    logger.warning(f"Method 3 failed: {e}")

            else:
                # Running from Python - use standard method
                result = subprocess.run(cmd, **subprocess_args, timeout=120)
                return result.returncode == 0

        except subprocess.TimeoutExpired:
            logger.error(f"ODA Converter timeout for {operation_name}")
            return False
        except Exception as e:
            logger.error(f"Error running ODA Converter: {e}")
            return False

        return False

    def _convert_dwg_to_dxf(self, dwg_file, dxf_file):
        """Convert DWG to DXF using ODA Converter"""
        try:
            # First verify ODA exists
            if not self.oda_path or not self.oda_path.exists():
                logger.error(f"ODA Converter not found at: {self.oda_path}")
                raise Exception(f"ODA Converter not found at: {self.oda_path}")

            # Create temp directory and copy file
            temp_input = Path(tempfile.mkdtemp(prefix="oda_input_"))
            temp_output = Path(tempfile.mkdtemp(prefix="oda_output_"))

            try:
                # Copy DWG file to temp input directory
                temp_dwg = temp_input / dwg_file.name
                shutil.copy2(dwg_file, temp_dwg)

                # ODA Converter command
                cmd = [
                    str(self.oda_path),
                    str(temp_input),          # Input folder
                    str(temp_output),         # Output folder
                    "ACAD2018",              # Output version
                    "DXF",                   # Output type
                    "0",                     # Not recursive
                    "1"                      # Audit files
                ]

                logger.info("Running ODA File Converter: %s -> DXF (input %s, output %s)", dwg_file.name, temp_input, temp_output)

                # Run the converter with robust method
                success = self._run_oda_converter(cmd, f"DWG to DXF conversion of {dwg_file.name}")

                if success:
                    # Check for output file
                    expected_dxf = temp_output / dwg_file.stem / f"{dwg_file.stem}.dxf"
                    if not expected_dxf.exists():
                        # Try direct location
                        expected_dxf = temp_output / f"{dwg_file.stem}.dxf"

                    if expected_dxf.exists():
                        # Copy result to final location
                        dxf_file.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(expected_dxf, dxf_file)
                        logger.info(f"Successfully converted to DXF: {dxf_file}")
                        return True

                logger.error(f"DXF file not created")
                return False

            finally:
                # Clean up temp directories
                shutil.rmtree(temp_input, ignore_errors=True)
                shutil.rmtree(temp_output, ignore_errors=True)

        except Exception as e:
            logger.error(f"Error converting DWG to DXF: {e}")
            return False

    def _convert_dxf_to_dwg(self, dxf_file, dwg_file):
        """Convert DXF back to DWG using ODA Converter"""
        try:
            # Create temp directories
            temp_input = Path(tempfile.mkdtemp(prefix="oda_dxf_"))
            temp_output = Path(tempfile.mkdtemp(prefix="oda_dwg_"))

            try:
                # Copy DXF file to temp input directory
                temp_dxf = temp_input / dxf_file.name
                shutil.copy2(dxf_file, temp_dxf)

                cmd = [
                    str(self.oda_path),
                    str(temp_input),          # Input folder
                    str(temp_output),         # Output folder
                    "ACAD2018",              # Output version
                    "DWG",                   # Output type
                    "0",                     # Not recursive
                    "1"                      # Audit files
                ]

                logger.info("Running ODA File Converter: %s -> %s", dxf_file.name, dwg_file.name)

                # Run the converter with robust method
                success = self._run_oda_converter(cmd, f"DXF to DWG conversion of {dxf_file.name}")

                if success:
                    # Check for output file
                    expected_dwg = temp_output / dxf_file.stem / f"{dxf_file.stem}.dwg"
                    if not expected_dwg.exists():
                        # Try direct location
                        expected_dwg = temp_output / f"{dxf_file.stem}.dwg"

                    if expected_dwg.exists():
                        # Copy result to final location
                        dwg_file.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(expected_dwg, dwg_file)
                        logger.info(f"Successfully converted to DWG: {dwg_file}")
                        return True

                logger.error(f"DWG file not created")
                return False

            finally:
                # Clean up temp directories
                shutil.rmtree(temp_input, ignore_errors=True)
                shutil.rmtree(temp_output, ignore_errors=True)

        except Exception as e:
            logger.error(f"Error converting DXF to DWG: {e}")
            return False
