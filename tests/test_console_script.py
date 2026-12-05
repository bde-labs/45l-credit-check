"""Smoke test for the packaged console script."""
import importlib
import inspect
import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

COMMAND = "45l-credit-check"
SPEC = "credit_45l_check.cli:main"
ROOT = Path(__file__).resolve().parents[1]


def project_scripts(path: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    in_scripts = False
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            in_scripts = line == "[project.scripts]"
            continue
        if not in_scripts or not line or line.startswith("#"):
            continue
        script_name, value = line.split("=", 1)
        value = value.strip().strip("\"'")
        found[script_name.strip()] = value
    return found


def invoke(func, argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    saved = sys.argv
    sys.argv = list(argv)
    try:
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = func()
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 1
    finally:
        sys.argv = saved
    return code, out.getvalue(), err.getvalue()


class ConsoleScriptTest(unittest.TestCase):
    def test_packaged_command_runs_sample_and_bundles_table(self) -> None:
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertEqual(project_scripts(ROOT / "pyproject.toml"), {COMMAND: SPEC})
        self.assertIn("version_table.json", pyproject)
        mod_name, fn_name = SPEC.split(":")
        func = getattr(importlib.import_module(mod_name), fn_name)
        required = [
            p for p in inspect.signature(func).parameters.values()
            if p.default is inspect.Parameter.empty
            and p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        self.assertEqual(required, [])
        code, out, err = invoke(
            func,
            [COMMAND, str(ROOT / "samples/valid.csv"), "--totals", str(ROOT / "samples/valid-totals.json")],
        )
        self.assertEqual(code, 0, err)
        self.assertIn("summary: homes=8 lines=1:3,2:1,3:1,4:1,5:1,6:1 total=$21500 errors=0 warnings=0 infos=1", out)
        help_code, help_out, _ = invoke(func, [COMMAND, "--help"])
        self.assertEqual(help_code, 0)
        self.assertIn("usage:", help_out.lower())
        bad_code, _, bad_err = invoke(func, [COMMAND, "--bogus"])
        self.assertEqual(bad_code, 2)
        self.assertIn("error:", bad_err)


if __name__ == "__main__":
    unittest.main()
