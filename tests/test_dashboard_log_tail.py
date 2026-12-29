"""Offline tests for the dashboard log tail, without importing the live UI."""
import ast
import os
from pathlib import Path
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "src/monitor/dashboard.py"
tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
node = next(item for item in tree.body
            if isinstance(item, ast.FunctionDef) and item.name == "get_recent_logs")
namespace = {"os": os}
exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), "exec"), namespace)
get_recent_logs = namespace["get_recent_logs"]


class TestDashboardLogTail(unittest.TestCase):
    def test_tail_skips_blank_lines_across_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic.log"
            path.write_bytes(b"first\nsecond\nthird\n" + b"\n" * 9000)
            self.assertEqual(get_recent_logs(path, 2), ["second", "third"])

    def test_split_multibyte_line_and_final_no_newline(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic.log"
            long_line = "한" * 4000
            path.write_text("older\n" + long_line + "\nfinal", encoding="utf-8")
            self.assertEqual(get_recent_logs(path, 2), [long_line, "final"])


if __name__ == "__main__":
    unittest.main()
