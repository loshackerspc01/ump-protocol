from pathlib import Path
import unittest
from unittest.mock import patch

from diagnostics import project


class DiagnosticEvidence(unittest.TestCase):
    def test_retains_only_known_fields_and_existing_source_locations(self):
        with patch("diagnostics.ROOT", Path("/audit")):
            output = list(project([
                "Authorization: Bearer test-secret",
                "password=unsafe-value",
                "AssertionError: {'token': 'test-secret'}",
                'File "/app/tests/distributed/scenario.py", line 56, in corrupt_rejected',
                'File "/app/secrets/test-secret.py", line 4, in fail',
                "Artifact corruption repetition 4 passed",
                "Ran 4 tests in 1.200s",
                "500 GET /objects/test-secret",
            ]))
        self.assertEqual(output, [
            "AssertionError (details withheld)",
            "Traceback tests/distributed/scenario.py:56",
            "Artifact corruption repetition 4 passed",
            "Ran 4 tests in 1.200s",
            "Omitted 4 raw lines from the publishable diagnostic.",
        ])


if __name__ == "__main__":
    unittest.main()
