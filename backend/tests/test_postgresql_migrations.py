"""Unit tests for PostgreSQL migration discovery."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import migrate_postgresql as runner


class MigrationDiscoveryTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

        self.root = Path(self.temp_dir.name)

        patcher = patch.object(
            runner, "MIGRATIONS_DIR", self.root
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_migration(self, filename, content="SELECT 1;\n"):
        path = self.root / filename
        path.write_text(content, encoding="utf-8")
        return path

    def test_valid_migrations_and_checksums(self):
        second = self.write_migration(
            "002_second.sql", "SELECT 2;\n"
        )
        first = self.write_migration("001_initial.sql")

        migrations = runner.discover_migrations()

        self.assertEqual(list(migrations), [1, 2])

        for version, path in [(1, first), (2, second)]:
            filename, checksum, sql = migrations[version]

            self.assertEqual(filename, path.name)
            self.assertEqual(
                checksum,
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
            self.assertEqual(sql, path.read_text())

    def test_empty_directory_rejected(self):
        with self.assertRaisesRegex(
            RuntimeError, "No migrations found"
        ):
            runner.discover_migrations()

    def test_invalid_filename_rejected(self):
        self.write_migration("invalid.sql")

        with self.assertRaisesRegex(
            RuntimeError, "Invalid migration filename"
        ):
            runner.discover_migrations()

    def test_zero_version_rejected(self):
        self.write_migration("000_initial.sql")

        with self.assertRaisesRegex(
            RuntimeError, "Invalid or duplicate version"
        ):
            runner.discover_migrations()

    def test_duplicate_version_rejected(self):
        self.write_migration("001_initial.sql")
        self.write_migration("001_duplicate.sql")

        with self.assertRaisesRegex(
            RuntimeError, "Invalid or duplicate version"
        ):
            runner.discover_migrations()

    def test_missing_version_rejected(self):
        self.write_migration("001_initial.sql")
        self.write_migration("003_third.sql")

        with self.assertRaisesRegex(
            RuntimeError, "Migration versions must be contiguous"
        ):
            runner.discover_migrations()

    def test_checksum_changes_when_content_changes(self):
        path = self.write_migration("001_initial.sql")

        before = runner.discover_migrations()[1][1]

        path.write_text("SELECT 2;\n", encoding="utf-8")

        after = runner.discover_migrations()[1][1]

        self.assertNotEqual(before, after)


if __name__ == "__main__":
    unittest.main()
