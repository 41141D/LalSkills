"""LalLite MCP server over stdio. Thin translation layer: all logic lives in lallite.core
(architecture §2.1, §8). The only module that imports the MCP SDK."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import anyio
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

import lallite
from lallite.core.app import TOOLS, LalLite

from .schemas import DESCRIPTIONS, SCHEMAS

AGENT_RE = re.compile(r"[^A-Za-z0-9._/-]+")


def agent_id_from(ctx: Any) -> str:
    try:
        info = ctx.session.client_params.client_info
        name = AGENT_RE.sub("-", f"{info.name}/{info.version}")[:80]
        return name or "unknown-agent"
    except AttributeError:
        return "unknown-agent"


def build_server(app: LalLite) -> Server:
    async def list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=[
            types.Tool(name=name, description=DESCRIPTIONS[name], input_schema=SCHEMAS[name]) for name in TOOLS])

    async def call_tool(ctx, params) -> types.CallToolResult:
        name = params.name
        args = dict(params.arguments or {})
        agent = agent_id_from(ctx)
        result = await anyio.to_thread.run_sync(app.call, name, args, agent)
        text = json.dumps(result, ensure_ascii=False, default=str)
        return types.CallToolResult(content=[types.TextContent(type="text", text=text)],
                                    structured_content=result, is_error=not result["ok"])

    return Server("lallite", version=lallite.__version__, on_list_tools=list_tools, on_call_tool=call_tool)


async def _serve(data_dir: Path | None) -> None:
    app = LalLite(data_dir)
    server = build_server(app)
    try:
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())
    finally:
        app.close()


def run(data_dir: Path | None = None) -> None:
    anyio.run(_serve, data_dir)
