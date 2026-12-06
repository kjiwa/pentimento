"""Every shell file in the repo parses under its own shell, and `.sh` and
`.bash` files pass shellcheck. A tool that is not installed skips its test, as
does a source tree that is not a git work tree.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).parent.parent
_REGEX_GREP = re.compile(r'grep\s+-(?![A-Za-z]*F)[A-Za-z]+\s+"\$')
_INLINE_PYTHON = re.compile(r"\bpython3?\s+-c\b")


def _in_work_tree() -> bool:
    result = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=_REPO_ROOT,
        capture_output=True,
        check=False,
    )
    return result.returncode == 0


def _files(*suffixes: str) -> list[str]:
    output = subprocess.run(
        ["git", "ls-files"],
        cwd=_REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [line for line in output.splitlines() if line.endswith(suffixes)]


def _failures(command: list[str], paths: list[str]) -> list[str]:
    failures = []
    for path in paths:
        result = subprocess.run(
            [*command, path], cwd=_REPO_ROOT, capture_output=True, text=True, check=False
        )
        if result.returncode != 0:
            failures.append(f"{path}:\n{result.stdout}{result.stderr}")
    return failures


@unittest.skipUnless(_in_work_tree(), "not inside a git work tree")
class ShellFileTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("shellcheck"), "shellcheck is not installed")
    def test_sh_and_bash_files_pass_shellcheck(self):
        paths = _files(".sh", ".bash")
        self.assertTrue(paths)
        self.assertEqual([], _failures(["shellcheck", "-x"], paths))

    @unittest.skipUnless(shutil.which("dash"), "dash is not installed")
    def test_sh_files_parse_under_dash(self):
        paths = _files(".sh")
        self.assertTrue(paths)
        self.assertEqual([], _failures(["dash", "-n"], paths))

    def test_sh_files_hold_no_inline_python(self):
        offenders = []
        for path in _files(".sh"):
            for number, line in enumerate((_REPO_ROOT / path).read_text().splitlines(), 1):
                if _INLINE_PYTHON.search(line):
                    offenders.append(f"{path}:{number}: {line.strip()}")
        self.assertEqual([], offenders)

    @unittest.skipUnless(shutil.which("zsh"), "zsh is not installed")
    def test_zsh_files_parse(self):
        paths = _files(".zsh")
        self.assertTrue(paths)
        self.assertEqual([], _failures(["zsh", "-n"], paths))

    @unittest.skipUnless(shutil.which("fish"), "fish is not installed")
    def test_fish_files_parse(self):
        paths = _files(".fish")
        self.assertTrue(paths)
        self.assertEqual([], _failures(["fish", "--no-execute"], paths))

    def test_grep_of_a_variable_is_not_a_regex(self):
        offenders = []
        for path in _files(".sh"):
            for number, line in enumerate((_REPO_ROOT / path).read_text().splitlines(), 1):
                if _REGEX_GREP.search(line):
                    offenders.append(f"{path}:{number}: {line.strip()}")
        self.assertEqual([], offenders)


@unittest.skipUnless(shutil.which("awk"), "awk is not installed")
class SpliceTests(unittest.TestCase):
    def _splice(self, readme: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "README.md").write_text(readme)
            (Path(tmp) / "new.txt").write_text("new\n")
            return subprocess.run(
                ["awk", "-v", "marker=a", "-v", f"contentfile={tmp}/new.txt"]
                + ["-f", str(_REPO_ROOT / "demo" / "splice.awk"), f"{tmp}/README.md"],
                capture_output=True,
                text=True,
                check=False,
            )

    def test_replaces_the_body_between_markers(self):
        result = self._splice("x\n<!-- sample:a -->\nold\n<!-- /sample -->\ny\n")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(
            result.stdout, "x\n<!-- sample:a -->\n```\nnew\n```\n<!-- /sample -->\ny\n"
        )

    def test_missing_opening_marker_fails(self):
        self.assertEqual(self._splice("x\n").returncode, 1)

    def test_missing_closing_marker_fails(self):
        self.assertEqual(self._splice("<!-- sample:a -->\nold\n").returncode, 1)


if __name__ == "__main__":
    unittest.main()
