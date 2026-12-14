import shutil
import subprocess
import unittest
from pathlib import Path


class StartupScriptTests(unittest.TestCase):
    def test_start_script_has_valid_bash_syntax(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash is unavailable on this runner")
        script = Path(__file__).resolve().parents[1] / "start.sh"
        result = subprocess.run([bash, "-n", str(script)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_miniapp_inline_javascript_has_valid_syntax(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is unavailable on this runner")
        import re
        page = Path(__file__).resolve().parents[1] / "miniapp" / "index.html"
        source = page.read_text(encoding="utf-8")
        scripts = re.findall(r"<script>(.*?)</script>", source, flags=re.DOTALL)
        self.assertTrue(scripts, "Mini App inline script was not found")
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as handle:
            handle.write(scripts[-1])
            handle.flush()
            result = subprocess.run([node, "--check", handle.name], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_start_script_uses_single_command_and_python_preflight(self):
        script = (Path(__file__).resolve().parents[1] / "start.sh").read_text(encoding="utf-8")
        self.assertIn('exec "$PYTHON_BIN" -u main.py', script)
        self.assertIn('import main; print("[MASIH GUARD] Startup checks passed.")', script)
        self.assertIn("requirements.sha256", script)
        self.assertIn("--retries 3", script)
        self.assertIn("automatic crash recovery", script)
        self.assertIn('trap request_stop TERM INT', script)
        self.assertIn('"$PYTHON_BIN" -u main.py &', script)
        self.assertIn("Restarting in", script)


if __name__ == "__main__":
    unittest.main()
