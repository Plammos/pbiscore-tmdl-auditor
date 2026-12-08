"""
File Handler — PBI Score
Manages temporary file upload, folder reconstruction, and auto-cleanup.
"""
from __future__ import annotations

import logging
import shutil
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

# ── Shared Upload Validation Constants ──────────────────────────────────
ALLOWED_EXTENSIONS = {".tmdl", ".tmd", ".json"}
BLOCKED_EXTENSIONS = {
    ".pbix", ".xlsx", ".xls", ".csv", ".tsv",
    ".abf", ".parquet", ".pbit",
    ".bak", ".zip", ".rar", ".7z",
}
MAX_INDIVIDUAL_FILE_SIZE = 5 * 1024 * 1024   # 5 MB per file
MAX_UPLOAD_SIZE = 50 * 1024 * 1024           # 50 MB total payload


class UploadSession:
    """Manages a temporary directory for uploaded TMDL files."""

    def __init__(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="pbiscore_"))

    def write_file(self, relative_path: str, content: bytes) -> Path:
        # Sanitize: remove directory traversal components
        clean = Path(relative_path)
        parts = [p for p in clean.parts if p not in ("..", ".", "/", "\\")]
        if not parts:
            raise ValueError(f"Invalid filename: {relative_path}")
        target = self.temp_dir / Path(*parts)
        # Belt-and-suspenders: verify target stays inside temp_dir
        if not target.resolve().is_relative_to(self.temp_dir.resolve()):
            raise ValueError(f"Path escape detected: {relative_path}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return target

    def find_definition_folder(self) -> Path | None:
        """Auto-detect the definition folder within uploaded files."""
        # Direct definition/ folder
        for candidate in self.temp_dir.rglob("definition"):
            if candidate.is_dir():
                model_file = candidate / "model.tmdl"
                tables_dir = candidate / "tables"
                if model_file.exists() or tables_dir.exists():
                    return candidate

        # .SemanticModel/definition pattern
        for candidate in self.temp_dir.rglob("*.SemanticModel"):
            if candidate.is_dir():
                defn = candidate / "definition"
                if defn.exists():
                    return defn

        # Fallback: look for model.tmdl anywhere
        for model_file in self.temp_dir.rglob("model.tmdl"):
            return model_file.parent

        # Last resort: look for tables/ folder with .tmdl files
        for tables_dir in self.temp_dir.rglob("tables"):
            if tables_dir.is_dir() and list(tables_dir.glob("*.tmdl")):
                return tables_dir.parent

        return None

    def cleanup(self):
        """Delete all uploaded files immediately."""
        try:
            shutil.rmtree(self.temp_dir, ignore_errors=True)
        except Exception as e:
            logger.warning("Failed to cleanup temp dir %s: %s", self.temp_dir, e)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.cleanup()
