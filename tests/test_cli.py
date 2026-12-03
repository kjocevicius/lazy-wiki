import json
import subprocess
import tempfile
import unittest


class ConsoleEntryPoint(unittest.TestCase):
    def test_list_from_an_unrelated_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run(["lwiki", "--root", folder, "list"], cwd=folder,
                                    capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), [])

    def test_page_format_is_available_from_the_cli(self):
        result = subprocess.run(["lwiki", "page-format"], capture_output=True, text=True, check=True)
        self.assertIn("Dig deeper", result.stdout)
