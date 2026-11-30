from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pentimento import archive, cli

OLD = 1_000_000_000


class _Brain(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.brain = Path(self._tmp.name) / "brain"
        self.archive = Path(self._tmp.name) / "plans" / "antigravity"
        env = mock.patch.dict(
            os.environ,
            {
                "AGENT_PLANS_DIR": str(self.archive.parent),
                "ANTIGRAVITY_BRAIN_DIR": str(self.brain),
            },
        )
        env.start()
        self.addCleanup(env.stop)

    def write(self, root: Path, key: str, body: str = "# Plan\n", sidecar: str | None = "{}"):
        path = root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        if sidecar is not None:
            path.with_name(path.name + ".metadata.json").write_text(sidecar)
        return path

    def archived(self) -> dict[str, str]:
        return {
            p.relative_to(self.archive).as_posix(): p.read_text()
            for p in self.archive.rglob("*")
            if p.is_file()
        }


class RunTests(_Brain):
    def test_copies_the_plan_and_its_sidecar(self):
        self.write(self.brain, "aaaa/plan.md")
        self.assertEqual(archive.run(dry_run=False), (["aaaa/plan.md"], []))
        self.assertEqual(
            self.archived(),
            {"aaaa/plan.md": "# Plan\n", "aaaa/plan.md.metadata.json": "{}"},
        )

    def test_skips_files_that_are_not_plans(self):
        self.write(self.brain, "aaaa/task.md")
        self.write(self.brain, "aaaa/stray.md", sidecar=None)
        self.assertEqual(archive.run(dry_run=False), ([], []))
        self.assertEqual(self.archived(), {})

    def test_a_second_run_changes_nothing(self):
        self.write(self.brain, "aaaa/plan.md")
        archive.run(dry_run=False)
        copies = list(self.archive.rglob("*.*"))
        for copy in copies:
            os.utime(copy, (OLD, OLD))
        self.assertEqual(archive.run(dry_run=False), ([], []))
        self.assertEqual([copy.stat().st_mtime for copy in copies], [OLD, OLD])

    def test_a_changed_sidecar_alone_recopies(self):
        self.write(self.brain, "aaaa/plan.md")
        archive.run(dry_run=False)
        self.write(self.brain, "aaaa/plan.md", sidecar='{"summary": "new"}')
        self.assertEqual(archive.run(dry_run=False), (["aaaa/plan.md"], []))
        self.assertEqual(self.archived()["aaaa/plan.md.metadata.json"], '{"summary": "new"}')

    def test_an_archive_only_plan_is_left_as_it_is(self):
        self.write(self.archive, "bbbb/plan.md", body="# Kept\n")
        before = self.archived()
        self.assertEqual(archive.run(dry_run=False), ([], []))
        self.assertEqual(self.archived(), before)

    def test_an_unreadable_directory_is_a_failure(self):
        conversation = self.write(self.brain, "aaaa/plan.md").parent
        for directory in (conversation, self.brain):
            directory.chmod(0)
            self.addCleanup(directory.chmod, 0o755)
            with self.subTest(directory=directory):
                changed, failures = archive.run(dry_run=False)
                self.assertEqual((changed, [path for path, _ in failures]), ([], [directory]))
            directory.chmod(0o755)

    def test_dry_run_writes_nothing(self):
        self.write(self.brain, "aaaa/plan.md")
        self.assertEqual(archive.run(dry_run=True), (["aaaa/plan.md"], []))
        self.assertFalse(self.archive.parent.exists())


class CmdArchiveTests(_Brain):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["archive", *argv])
        return code, out.getvalue().splitlines(), err.getvalue()

    def test_prints_each_key_then_the_count(self):
        self.write(self.brain, "aaaa/plan.md")
        self.write(self.brain, "bbbb/plan.md")
        keys = ["aaaa/plan.md", "bbbb/plan.md"]
        self.assertEqual(
            self.run_cli("--dry-run"),
            (0, [*keys, "2 plans would be archived (dry run)"], ""),
        )
        self.assertEqual(self.run_cli(), (0, [*keys, f"2 plans archived to {self.archive}"], ""))
        self.assertEqual(self.run_cli(), (0, ["no changes"], ""))

    def test_an_unreadable_source_file_exits_one_and_the_rest_are_archived(self):
        secret = self.write(self.brain, "aaaa/plan.md")
        self.write(self.brain, "bbbb/plan.md")
        secret.chmod(0)
        self.addCleanup(secret.chmod, 0o644)
        code, out, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertEqual(out, ["bbbb/plan.md", f"1 plan archived to {self.archive}"])
        self.assertTrue(err.startswith(f"pentimento: cannot archive {secret}: "), err)

    def test_a_missing_brain_is_named(self):
        self.assertEqual(
            self.run_cli(),
            (0, [f"no changes; no Antigravity brain at {self.brain}"], ""),
        )

    def test_a_failure_alone_does_not_report_no_changes(self):
        secret = self.write(self.brain, "aaaa/plan.md")
        secret.chmod(0)
        self.addCleanup(secret.chmod, 0o644)
        code, out, _ = self.run_cli()
        self.assertEqual((code, out), (1, []))


if __name__ == "__main__":
    unittest.main()
