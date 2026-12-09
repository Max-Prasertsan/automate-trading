from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tfex.jobs import job, status


class JobsTest(TestCase):
    def test_completion_retries_when_windows_status_reader_blocks_replace(self):
        replace = Path.replace
        blocked = PermissionError("Access is denied")
        blocked.winerror = 5
        attempts = 0

        def replace_with_contention(pending, destination):
            nonlocal attempts
            attempts += 1
            if attempts == 2:
                raise blocked
            return replace(pending, destination)

        with TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(Path, "replace", replace_with_contention):
                with job(root, "demo", root / "demo"):
                    self.assertEqual(status(root)["state"], "running")
            self.assertEqual(status(root)["state"], "completed")
            self.assertEqual(attempts, 3)
