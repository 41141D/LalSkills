"""MCP over stdio, schema/contract consistency and dependency boundaries (§2.2, §8, Appendix B)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import anyio
import pytest

from lallite.core.app import TOOLS
from lallite.mcp_server.schemas import SCHEMAS

SRC = Path(__file__).resolve().parents[2] / "src"


def test_schema_set_matches_tool_surface():
    assert tuple(SCHEMAS) == TOOLS and len(TOOLS) == 16
    for name, schema in SCHEMAS.items():
        assert schema["type"] == "object", name


def _walk(schema):
    if isinstance(schema, dict):
        if schema.get("type") == "object" and "properties" in schema:
            assert schema.get("additionalProperties") is False, schema
        for v in schema.values():
            _walk(v)
    elif isinstance(schema, list):
        for v in schema:
            _walk(v)


def test_all_objects_closed():
    _walk(SCHEMAS)


@pytest.mark.parametrize("tool,args", [
    ("create_memory", {"content": "x", "kind": "fact", "origin": "user_stated", "surprise": 1}),
    ("update_memory", {"operation": "edit", "id": "mem_" + "0" * 32, "expected_version": 1, "changes": {},
                       "reason": "r"}),
    ("delete_memory", {}),
    ("search_memories", {"statuses": ["deleted"]}),
    ("pause_observer", {"minutes": 0}),
    ("import_user_model", {"file_name": "x.txt"}),
    ("get_project_context", {"project_id": "nope"}),
    ("request_workspace_authorization", {"path": "/tmp", "scope": "all", "reason": "r"}),
])
def test_schema_and_core_both_reject(app, tool, args):
    import jsonschema
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(args, SCHEMAS[tool])
    r = app.call(tool, args, "t")
    assert not r["ok"] and r["error"]["code"] in ("INVALID_INPUT", "NOT_FOUND")


def test_core_imports_without_mcp_or_watchdog():
    code = ("import sys\nclass Block:\n  def find_spec(self, n, *a, **k):\n"
            "    if n.split('.')[0] in ('mcp','mcp_types','watchdog','pydantic'): raise ImportError(n)\n"
            "sys.meta_path.insert(0, Block())\n"
            "import lallite.core.app, lallite.core.portability, lallite.cli.main\n"
            "from lallite.cli.main import main\nmain(['--data-dir', sys.argv[1], 'doctor'])\nprint('ok')")
    import tempfile
    out = subprocess.run([sys.executable, "-c", code, tempfile.mkdtemp()], capture_output=True, text=True,
                         env={"PYTHONPATH": str(SRC), "PATH": ""})
    assert out.returncode == 0 and out.stdout.strip().endswith("ok"), out.stderr


def test_skill_folder_has_no_code():
    skill = Path(__file__).resolve().parents[2] / "lallite"
    assert not [p for p in skill.rglob("*.py")]


def test_stdio_end_to_end(tmp_path):
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    async def main():
        params = StdioServerParameters(command=sys.executable,
                                       args=["-m", "lallite", "--data-dir", str(tmp_path / "d"), "mcp"],
                                       env={"PYTHONPATH": str(SRC)})
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                tools = await s.list_tools()
                assert [t.name for t in tools.tools] == list(TOOLS)
                res = await s.call_tool("create_memory", {"content": "Prefers short answers.", "kind": "preference",
                                                          "origin": "user_stated"})
                body = json.loads(res.content[0].text)
                assert not res.is_error and body["ok"] and body["data"]["memory"]["agent_id"]
                res = await s.call_tool("update_memory", {"operation": "retract", "id": "mem_" + "a" * 32,
                                                          "expected_version": 1, "reason": "r"})
                assert res.is_error and json.loads(res.content[0].text)["error"]["code"] == "NOT_FOUND"
                prof = json.loads((await s.call_tool("get_user_profile", {})).content[0].text)
                assert prof["data"]["preferences"][0]["content"] == "Prefers short answers."

    anyio.run(main)
