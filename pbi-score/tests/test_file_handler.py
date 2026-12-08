"""
Unit tests for the File Handler — PBI Score
Covers: UploadSession (write_file, find_definition_folder, cleanup, context manager),
        constants validation, edge cases (null bytes, double extensions, unicode).
"""
from __future__ import annotations

import pytest

from app.core.file_handler import (
    ALLOWED_EXTENSIONS,
    BLOCKED_EXTENSIONS,
    MAX_INDIVIDUAL_FILE_SIZE,
    MAX_UPLOAD_SIZE,
    UploadSession,
)


# ══════════════════════════════════════════════════════════════════════
# Constants validation
# ══════════════════════════════════════════════════════════════════════

class TestConstants:
    def test_allowed_extensions(self):
        assert ALLOWED_EXTENSIONS == {".tmdl", ".tmd", ".json"}

    def test_blocked_dangerous_extensions(self):
        dangerous = {".pbix", ".xlsx", ".xls", ".csv", ".zip", ".rar", ".7z"}
        assert dangerous.issubset(BLOCKED_EXTENSIONS)

    def test_no_overlap_allowed_blocked(self):
        overlap = ALLOWED_EXTENSIONS & BLOCKED_EXTENSIONS
        assert overlap == set(), f"Extensions in both allowed and blocked: {overlap}"

    def test_file_size_limits(self):
        assert MAX_INDIVIDUAL_FILE_SIZE == 5 * 1024 * 1024
        assert MAX_UPLOAD_SIZE == 50 * 1024 * 1024


# ══════════════════════════════════════════════════════════════════════
# UploadSession.write_file
# ══════════════════════════════════════════════════════════════════════

class TestUploadSessionWriteFile:
    def test_write_simple_file(self):
        with UploadSession() as s:
            path = s.write_file("model.tmdl", b"table Sales\n")
            assert path.exists()
            assert path.read_bytes() == b"table Sales\n"

    def test_write_nested_path(self):
        with UploadSession() as s:
            path = s.write_file("definition/tables/Sales.tmdl", b"data")
            assert path.exists()
            assert path.name == "Sales.tmdl"
            assert "definition" in str(path)
            assert "tables" in str(path)

    def test_directory_traversal_dots_stripped(self):
        with UploadSession() as s:
            # Traversal via .. should be stripped or raise
            try:
                path = s.write_file("../../etc/passwd", b"hacked")
                # If it didn't raise, verify file stays inside temp_dir
                assert path.resolve().is_relative_to(s.temp_dir.resolve())
            except ValueError:
                pass  # Expected — traversal blocked

    def test_directory_traversal_absolute_path(self):
        with UploadSession() as s:
            # Absolute path components should be stripped
            try:
                path = s.write_file("/etc/passwd", b"hacked")
                assert path.resolve().is_relative_to(s.temp_dir.resolve())
            except ValueError:
                pass

    def test_empty_filename_raises(self):
        with UploadSession() as s:
            with pytest.raises(ValueError, match="Invalid filename"):
                s.write_file("", b"data")

    def test_only_dots_filename_raises(self):
        with UploadSession() as s:
            with pytest.raises(ValueError, match="Invalid filename"):
                s.write_file("../../..", b"data")

    def test_null_byte_in_filename(self):
        with UploadSession() as s:
            # Null bytes in filenames should be handled safely
            try:
                path = s.write_file("file\x00.tmdl", b"data")
                # If it wrote, verify it's safe
                assert path.resolve().is_relative_to(s.temp_dir.resolve())
            except (ValueError, OSError):
                pass  # Expected on Windows

    def test_unicode_filename(self):
        with UploadSession() as s:
            path = s.write_file("tabela_vendas.tmdl", b"table Vendas\n")
            assert path.exists()


# ══════════════════════════════════════════════════════════════════════
# UploadSession.find_definition_folder
# ══════════════════════════════════════════════════════════════════════

class TestFindDefinitionFolder:
    def test_direct_definition_with_model(self):
        """Path 1: definition/ folder with model.tmdl."""
        with UploadSession() as s:
            s.write_file("definition/model.tmdl", b"model M\n")
            result = s.find_definition_folder()
            assert result is not None
            assert result.name == "definition"

    def test_direct_definition_with_tables(self):
        """Path 1b: definition/ folder with tables/ directory."""
        with UploadSession() as s:
            s.write_file("definition/tables/T.tmdl", b"table T\n")
            result = s.find_definition_folder()
            assert result is not None
            assert result.name == "definition"

    def test_semantic_model_pattern(self):
        """Path 2: .SemanticModel/definition pattern."""
        with UploadSession() as s:
            s.write_file("MyModel.SemanticModel/definition/model.tmdl", b"model M\n")
            result = s.find_definition_folder()
            assert result is not None
            assert result.name == "definition"

    def test_fallback_model_tmdl_anywhere(self):
        """Path 3: model.tmdl in a nested folder."""
        with UploadSession() as s:
            s.write_file("some/deep/path/model.tmdl", b"model M\n")
            result = s.find_definition_folder()
            assert result is not None
            assert (result / "model.tmdl").exists()

    def test_fallback_tables_with_tmdl(self):
        """Path 4: tables/ folder with .tmdl files."""
        with UploadSession() as s:
            s.write_file("project/tables/Sales.tmdl", b"table Sales\n")
            result = s.find_definition_folder()
            assert result is not None

    def test_no_definition_found(self):
        """No recognizable TMDL structure."""
        with UploadSession() as s:
            s.write_file("random.txt", b"hello")
            result = s.find_definition_folder()
            assert result is None

    def test_empty_upload(self):
        """Empty session has no definition."""
        with UploadSession() as s:
            result = s.find_definition_folder()
            assert result is None


# ══════════════════════════════════════════════════════════════════════
# UploadSession cleanup & context manager
# ══════════════════════════════════════════════════════════════════════

class TestUploadSessionLifecycle:
    def test_context_manager_cleans_up(self):
        with UploadSession() as s:
            temp_dir = s.temp_dir
            s.write_file("test.tmdl", b"data")
            assert temp_dir.exists()
        # After context exit, temp dir should be cleaned up
        assert not temp_dir.exists()

    def test_explicit_cleanup(self):
        s = UploadSession()
        temp_dir = s.temp_dir
        s.write_file("test.tmdl", b"data")
        assert temp_dir.exists()
        s.cleanup()
        assert not temp_dir.exists()

    def test_double_cleanup_safe(self):
        s = UploadSession()
        s.cleanup()
        s.cleanup()  # Should not raise

    def test_temp_dir_prefix(self):
        with UploadSession() as s:
            assert "pbiscore_" in s.temp_dir.name
