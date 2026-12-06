from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from pentimento import hook

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(harness: str, name: str) -> str:
    return (FIXTURES / harness / name).read_text()


def _restore_env(key, previous):
    if previous is None:
        os.environ.pop(key, None)
    else:
        os.environ[key] = previous


class TouchedPlanPathTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.directory = Path(self._tmp.name)
        self.plans_dir = self.directory / "plans"
        self.plans_dir.mkdir()

        for key, value in (
            ("AGENT_PLANS_DIR", str(self.plans_dir)),
            ("CURSOR_PLANS_DIR", str(self.directory / "no-such-cursor-plans-dir")),
            ("ANTIGRAVITY_BRAIN_DIR", str(self.directory / "no-such-brain-dir")),
            ("CURSOR_SESSIONS_DIR", str(self.directory / "no-such-cursor-sessions-dir")),
        ):
            previous = os.environ.get(key)
            os.environ[key] = value
            self.addCleanup(_restore_env, key, previous)

    def _payload(self, tool_name: str, file_path) -> str:
        return json.dumps({"tool_name": tool_name, "tool_input": {"file_path": file_path}})

    def test_write_payload_returns_path(self):
        path = self.plans_dir / "root-plan.md"
        self.assertEqual(hook.touched_plan_path(self._payload("Write", str(path))), path)

    def test_edit_payload_returns_path(self):
        path = self.plans_dir / "root-plan.md"
        self.assertEqual(hook.touched_plan_path(self._payload("Edit", str(path))), path)

    def test_path_outside_every_source_is_none(self):
        path = self.directory / "elsewhere" / "root-plan.md"
        self.assertIsNone(hook.touched_plan_path(self._payload("Write", str(path))))

    def test_index_md_is_none(self):
        path = self.plans_dir / "INDEX.md"
        self.assertIsNone(hook.touched_plan_path(self._payload("Write", str(path))))

    def test_readme_md_is_none(self):
        path = self.plans_dir / "README.md"
        self.assertIsNone(hook.touched_plan_path(self._payload("Write", str(path))))

    def test_non_md_file_is_none(self):
        path = self.plans_dir / "root-plan.txt"
        self.assertIsNone(hook.touched_plan_path(self._payload("Write", str(path))))

    def test_nested_subdirectory_is_none(self):
        nested = self.plans_dir / "nested"
        nested.mkdir()
        path = nested / "root-plan.md"
        self.assertIsNone(hook.touched_plan_path(self._payload("Write", str(path))))

    def test_tilde_prefixed_path_expands(self):
        home_plans = Path.home() / ".claude" / "plans-test-marker"
        # Use the configured plans dir itself via a literal ~ prefix isn't meaningful
        # unless AGENT_PLANS_DIR is under $HOME; instead verify expansion happens by
        # pointing AGENT_PLANS_DIR at a directory under HOME.
        del home_plans
        home_plans_dir = Path.home() / "pentimento-hook-test-plans"
        previous = os.environ.get("AGENT_PLANS_DIR")
        os.environ["AGENT_PLANS_DIR"] = str(home_plans_dir)
        self.addCleanup(_restore_env, "AGENT_PLANS_DIR", previous)

        rel = "~/pentimento-hook-test-plans/root-plan.md"
        result = hook.touched_plan_path(self._payload("Write", rel))
        self.assertEqual(result, home_plans_dir / "root-plan.md")

    def test_cursor_plan_md_under_cursor_plans_dir(self):
        cursor_dir = self.directory / "cursor-plans"
        cursor_dir.mkdir()
        previous = os.environ.get("CURSOR_PLANS_DIR")
        os.environ["CURSOR_PLANS_DIR"] = str(cursor_dir)
        self.addCleanup(_restore_env, "CURSOR_PLANS_DIR", previous)

        path = cursor_dir / "refactor-auth.plan.md"
        self.assertEqual(hook.touched_plan_path(self._payload("Write", str(path))), path)

    def test_claude_post_tool_use_write_fixture_returns_path(self):
        plans_dir = Path("/home/user/.claude/plans")
        os.environ["AGENT_PLANS_DIR"] = str(plans_dir)
        result = hook.touched_plan_path(_fixture("claude", "post-tool-use-write.json"))
        self.assertEqual(result, plans_dir / "what-do-you-think-cozy-twilight.md")

    def test_cursor_payloads_name_no_plan_file(self):
        os.environ["CURSOR_PLANS_DIR"] = "/home/user/.cursor/plans"
        for name in sorted(p.name for p in (FIXTURES / "cursor").glob("*.json")):
            with self.subTest(name):
                self.assertIsNone(hook.touched_plan_path(_fixture("cursor", name)))

    def test_antigravity_write_fixture_returns_path(self):
        brain = Path("/home/user/.gemini/antigravity/brain")
        os.environ["ANTIGRAVITY_BRAIN_DIR"] = str(brain)
        result = hook.touched_plan_path(_fixture("antigravity", "post-tool-use-write.json"))
        self.assertEqual(
            result,
            brain / "0b1c2d3e-4f50-4a61-8b72-93a4b5c6d7e8" / "demo-plan.md",
        )

    def test_antigravity_write_to_file_payload_returns_path(self):
        brain = Path("/home/user/.gemini/antigravity/brain")
        os.environ["ANTIGRAVITY_BRAIN_DIR"] = str(brain)
        payload = json.loads(_fixture("antigravity", "post-tool-use-write.json"))
        payload["toolCall"]["name"] = "write_to_file"
        target = payload["toolCall"]["args"]["TargetFile"]
        self.assertEqual(hook.touched_plan_path(json.dumps(payload)), Path(target))

    def test_antigravity_v2_write_and_edit_payloads_return_path(self):
        brain = Path("/home/user/.gemini/antigravity/brain")
        os.environ["ANTIGRAVITY_BRAIN_DIR"] = str(brain)
        expected = brain / "0b1c2d3e-4f50-4a61-8b72-93a4b5c6d7e8" / "demo-plan.md"
        self.assertEqual(
            hook.touched_plan_path(_fixture("antigravity", "post-tool-use-write-v2.json")),
            expected,
        )
        edit_payload = json.loads(_fixture("antigravity", "post-tool-use-write-v2.json"))
        edit_payload["toolCall"]["name"] = "edit_file"
        self.assertEqual(hook.touched_plan_path(json.dumps(edit_payload)), expected)

    def test_antigravity_workspace_extracts_cwd_or_workspace_paths(self):
        self.assertEqual(
            hook.antigravity_workspace(_fixture("antigravity", "post-tool-use-write-v2.json")),
            "/home/user/src/tools",
        )
        payload = json.loads(_fixture("antigravity", "post-tool-use-write-v2.json"))
        del payload["cwd"]
        self.assertEqual(hook.antigravity_workspace(json.dumps(payload)), "/home/user/src/tools")
        payload["cwd"] = str(Path.home() / ".gemini" / "antigravity" / "scratch")
        payload["workspacePaths"] = [str(Path.home())]
        self.assertIsNone(hook.antigravity_workspace(json.dumps(payload)))
        self.assertIsNone(
            hook.antigravity_workspace(_fixture("claude", "post-tool-use-write.json"))
        )

    def test_antigravity_payloads_that_write_no_plan_are_none(self):
        os.environ["ANTIGRAVITY_BRAIN_DIR"] = "/home/user/.gemini/antigravity/brain"
        for name in ("post-tool-use-command.json", "stop.json"):
            with self.subTest(name):
                self.assertIsNone(hook.touched_plan_path(_fixture("antigravity", name)))

    def test_tool_input_without_file_path_falls_through_to_the_tool_call(self):
        brain = Path("/home/user/.gemini/antigravity/brain")
        os.environ["ANTIGRAVITY_BRAIN_DIR"] = str(brain)
        payload = json.loads(_fixture("antigravity", "post-tool-use-write.json"))
        payload["tool_input"] = {}
        self.assertIsNotNone(hook.touched_plan_path(json.dumps(payload)))

    def test_antigravity_task_artifact_is_none(self):
        brain = Path("/home/user/.gemini/antigravity/brain")
        os.environ["ANTIGRAVITY_BRAIN_DIR"] = str(brain)
        text = _fixture("antigravity", "post-tool-use-write.json").replace(
            "demo-plan.md", "task.md"
        )
        self.assertIsNone(hook.touched_plan_path(text))

    def test_is_antigravity(self):
        for name in ("post-tool-use-write.json", "post-tool-use-command.json", "stop.json"):
            with self.subTest(name):
                self.assertTrue(hook.is_antigravity(_fixture("antigravity", name)))
        self.assertTrue(hook.is_antigravity(json.dumps({"conversationId": "x"})))
        self.assertFalse(hook.is_antigravity(_fixture("claude", "post-tool-use-write.json")))
        for text in ("", "not json", "[]", "null"):
            with self.subTest(text):
                self.assertFalse(hook.is_antigravity(text))

    def test_is_cursor_stop(self):
        for name in ("stop-completed.json", "stop-aborted.json"):
            with self.subTest(name):
                self.assertTrue(hook.is_cursor_stop(_fixture("cursor", name)))
        for name in ("after-file-edit.json",):
            with self.subTest(name):
                self.assertFalse(hook.is_cursor_stop(_fixture("cursor", name)))
        self.assertFalse(hook.is_cursor_stop(_fixture("claude", "post-tool-use-write.json")))
        self.assertFalse(hook.is_cursor_stop(_fixture("antigravity", "stop.json")))
        self.assertTrue(hook.is_cursor_stop(json.dumps({"hook_event_name": "stop"})))
        self.assertFalse(hook.is_cursor_stop(json.dumps({"hook_event_name": "Stop"})))
        for text in ("", "not json", "[]", "null"):
            with self.subTest(text):
                self.assertFalse(hook.is_cursor_stop(text))

    def test_empty_string_is_none(self):
        self.assertIsNone(hook.touched_plan_path(""))

    def test_not_json_is_none(self):
        self.assertIsNone(hook.touched_plan_path("not json"))

    def test_json_null_is_none(self):
        self.assertIsNone(hook.touched_plan_path("null"))

    def test_json_array_is_none(self):
        self.assertIsNone(hook.touched_plan_path("[]"))

    def test_json_number_is_none(self):
        self.assertIsNone(hook.touched_plan_path("3"))

    def test_empty_tool_input_is_none(self):
        self.assertIsNone(hook.touched_plan_path(json.dumps({"tool_input": {}})))

    def test_non_string_file_path_is_none(self):
        self.assertIsNone(hook.touched_plan_path(json.dumps({"tool_input": {"file_path": 5}})))


if __name__ == "__main__":
    unittest.main()
