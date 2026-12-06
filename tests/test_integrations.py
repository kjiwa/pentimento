from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from pentimento import record

ROOT = Path(__file__).parent.parent
CURSOR_HOOKS = ROOT / "integrations" / "cursor" / "hooks.json"
STOP_PAYLOAD = ROOT / "tests" / "fixtures" / "cursor" / "stop-completed.json"


INTEGRATION_CONFIGS = sorted((ROOT / "integrations").rglob("*.json"))
_SINGLE_INVOCATION = re.compile(r"pentimento [a-z]+(?: --[a-z-]+)*")


def _commands(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "command":
                yield value
            else:
                yield from _commands(value)
    elif isinstance(node, list):
        for item in node:
            yield from _commands(item)


class IntegrationCommandTests(unittest.TestCase):
    def test_every_command_is_one_pentimento_invocation(self):
        self.assertTrue(INTEGRATION_CONFIGS)
        offenders = []
        for path in INTEGRATION_CONFIGS:
            for command in _commands(json.loads(path.read_text())):
                if not _SINGLE_INVOCATION.fullmatch(command):
                    offenders.append(f"{path.relative_to(ROOT)}: {command}")
        self.assertEqual([], offenders)


PRIOR_PLANS_SKILL = ROOT / "integrations" / "claude" / "skills" / "prior-plans" / "SKILL.md"
_CUT_LIST = re.compile(r"\| cut -f([\d,-]+)` prints\s+([^.]+)\.")


def _cut_columns(spec: str) -> list[int]:
    columns = []
    for part in spec.split(","):
        first, _, last = part.partition("-")
        columns.extend(range(int(first), int(last or first) + 1))
    return columns


class PriorPlansSkillTests(unittest.TestCase):
    def test_cut_columns_are_the_fields_the_skill_names(self):
        match = _CUT_LIST.search(PRIOR_PLANS_SKILL.read_text())
        self.assertIsNotNone(match)
        spec, prose = match.groups()
        named = re.split(r",\s*(?:and\s+)?|\s+and\s+", " ".join(prose.split()))
        selected = [record.FIELDS[column - 1] for column in _cut_columns(spec)]
        self.assertEqual(named, selected)


ANTIGRAVITY_HOOKS = ROOT / "integrations" / "antigravity" / "hooks.json"
ANTIGRAVITY_FIXTURES = ROOT / "tests" / "fixtures" / "antigravity"


class AntigravityHooksTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(ANTIGRAVITY_HOOKS.read_text())
        (self.group,) = self.config["pentimento"]["PostToolUse"]

    def test_config_shape(self):
        self.assertEqual(list(self.config), ["pentimento"])
        self.assertEqual(list(self.config["pentimento"]), ["PostToolUse"])
        self.assertEqual(self.group["hooks"], [{"command": "pentimento hook"}])

    def test_matcher_covers_the_plan_write_tools_seen_in_payloads(self):
        names = {"edit_file"}
        for path in ANTIGRAVITY_FIXTURES.glob("post-tool-use-write*.json"):
            names.add(json.loads(path.read_text())["toolCall"]["name"])
        self.assertTrue(names)
        for name in names:
            self.assertRegex(name, f"^(?:{self.group['matcher']})$")


class CursorHooksTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(CURSOR_HOOKS.read_text())
        self.command = self.config["hooks"]["stop"][0]["command"]

    def test_config_shape(self):
        self.assertEqual(self.config["version"], 1)
        self.assertEqual(list(self.config["hooks"]), ["stop"])
        self.assertEqual(len(self.config["hooks"]["stop"]), 1)

    def test_command_form(self):
        self.assertEqual(self.command, "pentimento hook")

    def _run(
        self, tmp: str, command: str, payload: Path = STOP_PAYLOAD, **env_overrides: str
    ) -> subprocess.CompletedProcess:
        env = dict(
            os.environ,
            PYTHONPATH=str(ROOT),
            AGENT_PLANS_DIR=tmp,
            CURSOR_PLANS_DIR=tmp,
            ANTIGRAVITY_BRAIN_DIR=str(Path(tmp) / "no-such-brain-dir"),
            CURSOR_SESSIONS_DIR=tmp,
            AGENT_SESSIONS_DIR=tmp,
            XDG_CACHE_HOME=str(Path(tmp) / "cache"),
        )
        env.update(env_overrides)
        return subprocess.run(
            ["/bin/sh", "-c", command],
            input=payload.read_text(),
            capture_output=True,
            text=True,
            env=env,
            cwd=ROOT,
        )

    def test_command_prints_only_json_and_exits_zero(self):
        command = self.command.replace("pentimento", f"{sys.executable} -m pentimento", 1)
        for payload in sorted(STOP_PAYLOAD.parent.glob("stop-*.json")):
            with self.subTest(payload.name), tempfile.TemporaryDirectory() as tmp:
                result = self._run(tmp, command, payload)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "{}\n")

    def test_failure_exits_one_with_stderr(self):
        command = self.command.replace("pentimento", f"{sys.executable} -m pentimento", 1)
        with tempfile.TemporaryDirectory() as tmp:
            cursor_plans = Path(tmp) / "cursor"
            cursor_plans.mkdir()
            for path in (Path(tmp) / "x.md", cursor_plans / "x.plan.md"):
                path.write_text("# T\n\n## Progress\n- [x] done\n")
            result = self._run(tmp, command, CURSOR_PLANS_DIR=str(cursor_plans))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("duplicate plan id", result.stderr)

    def test_missing_pentimento_exits_nonzero_with_stderr(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run(tmp, self.command, PATH=tmp)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertNotEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
