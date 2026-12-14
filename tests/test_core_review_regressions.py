from __future__ import annotations

import io
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import zipfile

from core.error_context import sanitize_text
from core.error_report_bundle import collect_logs, create_error_bundle, prune_report_bundles
from core.error_reporter import ErrorReporter
from core import software_update as update, update_launcher as launcher, update_runner as runner
from gui.error_center import ErrorCenterDialog
from tools.camera_linearity_qualification.settings import QualificationCriteria
from tests.qt_test_utils import ensure_qapplication
from tests import test_software_update as update_tests


class CoreReviewTests(unittest.TestCase):
    def test_prefixed_credentials_redacted_and_numeric_formatting_preserved(self):
        for key in ("client_secret", "auth_token", "my_password", "private_key"):
            self.assertNotIn("sensitive-value", sanitize_text(f"{key}=sensitive-value"))
        event = ErrorReporter().report("SYS-001", present=False,
            message_args={"detail": "auth_token=sensitive-value " + "x" * 5000, "number": 1.25})
        self.assertNotIn("sensitive-value", event.message_args["detail"])
        self.assertLess(len(event.message_args["detail"]), 2100)
        self.assertEqual(1.25, event.message_args["number"])

    def test_main_log_priority_and_no_duplicate_zip_names(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            logs = root / "logs"
            logs.mkdir()
            for i in range(33):
                (logs / f"camera_temperature_{i}.csv").write_text("temperature")
            (logs / "system.log").write_text("client_secret=hidden")
            (logs / "at_error.log").write_text("original")
            files, inventory = collect_logs(logs)
            self.assertIn("logs/system.log", files)
            self.assertNotIn("hidden", files["logs/system.log"])
            self.assertTrue(any(item.get("status") == "omitted_size_limit" for item in inventory))
            bundle = create_error_bundle(root / "reports", {"error_code": "SYS-001"}, "", "event", None, logs)
            with zipfile.ZipFile(bundle) as archive:
                self.assertEqual(len(archive.namelist()), len(set(archive.namelist())))
                self.assertEqual(b"event", archive.read("event/at_error.log"))
                self.assertEqual(b"original", archive.read("logs/at_error.log"))

    def test_log_caps_and_handler_lock_released_before_read(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "main.log"
            handler = logging.FileHandler(path)
            logging.getLogger().addHandler(handler)
            try:
                handler.acquire = Mock(wraps=handler.acquire)
                handler.release = Mock(wraps=handler.release)
                path.write_text("x" * 100 + "\nclient_secret=hidden\n")
                with patch("core.error_report_bundle.MAX_LOG_FILE", 50):
                    files, inventory = collect_logs(root)
                self.assertTrue(inventory[0]["truncated"])
                self.assertLessEqual(inventory[0]["copied_bytes"], 50)
                self.assertNotIn("hidden", files["logs/main.log"])
                self.assertEqual(handler.acquire.call_count, handler.release.call_count)
            finally:
                logging.getLogger().removeHandler(handler)
                handler.close()

    def test_hidden_error_center_defers_rebuild_until_shown(self):
        app = ensure_qapplication()
        reporter = ErrorReporter()
        dialog = ErrorCenterDialog(reporter)
        try:
            with patch.object(dialog, "refresh_history", wraps=dialog.refresh_history) as refresh:
                reporter.report("SYS-001", present=False)
                refresh.assert_not_called()
                dialog.show()
                app.processEvents()
                self.assertEqual(1, dialog.history_table.rowCount())
        finally:
            dialog.close()

    def test_report_retention_preserves_unrelated_files(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for i in range(22):
                folder = root / f"SYS-001_20261214_120000_{i:02}"
                folder.mkdir()
                (folder / "SYS-001.zip").write_bytes(b"zip")
                (folder / "notes.txt").write_text("user")
            prune_report_bundles(root)
            self.assertEqual(20, len(list(root.rglob("*.zip"))))
            self.assertEqual(22, len(list(root.rglob("notes.txt"))))

    def test_corrupt_records_quarantined_and_untrusted_paths_rejected(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            record = root / "runtime.json"
            record.write_text("{broken")
            with self.assertRaises(ValueError):
                launcher.read_record(record)
            launcher.quarantine(record, ValueError("corrupt"))
            self.assertFalse(record.exists())
            self.assertEqual(1, len(list(root.glob("runtime.json.invalid-*"))))
            with self.assertRaises(ValueError):
                launcher.validated_interpreter(str(root / "evil.exe"), root / "updates")
            with self.assertRaises(ValueError):
                launcher.validated_job({"job": str(root / "evil/job.json")}, root, root / "updates")

    def test_streamed_zip_limit_checks_before_writing_oversized_chunk(self):
        with TemporaryDirectory() as temporary:
            entry = zipfile.ZipInfo("Luminescence_System-" + "a" * 40 + "/main.py")
            entry.file_size = 1
            archive = Mock()
            archive.infolist.return_value = [entry]
            archive.open.return_value = io.BytesIO(b"too large")
            archive.__enter__ = Mock(return_value=archive)
            archive.__exit__ = Mock(return_value=False)
            with patch.object(update.zipfile, "ZipFile", return_value=archive):
                with self.assertRaisesRegex(update.UpdateError, "streamed size"):
                    update.extract_package(Path("unused.zip"), Path(temporary), update.UpdateOffer("a" * 40, []))
            self.assertEqual(b"", (Path(temporary) / "main.py").read_bytes())

    def test_terminate_timeout_kills_then_rolls_back(self):
        harness = update_tests.TransactionTests()
        harness.setUp()
        try:
            harness.installation()
            job = harness.job()
            process = Mock(poll=Mock(return_value=None))
            process.wait.side_effect = [subprocess.TimeoutExpired("new", 15), 0]
            with patch.object(runner, "start_application", return_value=process):
                runner.finish_update(harness.work, job, health_timeout=0)
            process.kill.assert_called_once()
            self.assertEqual("rolled_back", update.read_json(harness.work / "result.json")["status"])
            self.assertFalse((harness.root / update.PENDING_RECORD).exists())
        finally:
            harness.doCleanups()

    def test_invalid_qualification_criteria_are_rejected(self):
        for payload in ([], {"pass_r2": float("nan")}, {"early_stop_consecutive": "2"},
                        {"compression_ratio": 2}, {"pilot_low_dn": 5000}, {"version": "unknown"}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                QualificationCriteria.from_dict(payload)
        self.assertEqual(QualificationCriteria(), QualificationCriteria.from_dict({}))

    @unittest.skipUnless(os.name == "nt", "PowerShell backup integration is Windows-specific")
    def test_backup_same_minute_does_not_overwrite_and_rotates_only_matching_files(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            scripts = root / "scripts"
            scripts.mkdir()
            shutil.copy2(Path(__file__).resolve().parents[1] / "scripts/backup_before_push.ps1", scripts)
            backup = root / "backup"
            backup.mkdir()
            (backup / "user.zip").write_bytes(b"user")
            for i in range(11):
                path = backup / f"backup_old_{i}.zip"
                path.write_bytes(b"old")
                os.utime(path, (1000 + i, 1000 + i))
            harness = root / "test.ps1"
            harness.write_text('''$ErrorActionPreference = 'Stop'
function global:git {
    if ($args[0] -eq 'archive') {
        $output = ($args | Where-Object { $_ -like '--output=*' }) -replace '^--output=', ''
        [System.IO.File]::WriteAllBytes($output, [byte[]](80,75,3,4))
    }
    $global:LASTEXITCODE = 0
}
& "$PSScriptRoot/scripts/backup_before_push.ps1"
& "$PSScriptRoot/scripts/backup_before_push.ps1"
''', encoding="utf-8")
            result = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(harness)],
                                    capture_output=True, timeout=30)
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            files = list(backup.glob("backup_*.zip"))
            self.assertEqual(10, len(files))
            self.assertEqual(2, len([path for path in files if not path.name.startswith("backup_old")]))
            self.assertEqual(b"user", (backup / "user.zip").read_bytes())
