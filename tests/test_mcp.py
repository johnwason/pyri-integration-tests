"""The PyRI MCP server (pyri-mcp), driven by an MCP client over stdio, as Claude Code runs it, against the real
services. Skipped when pyri-mcp isn't installed."""

import json
from concurrent.futures import ThreadPoolExecutor

import anyio
import numpy as np
import pytest
import RobotRaconteur as RR

import pyri_test_util as util

pytest.importorskip("pyri.mcp")

from mcp import Client, StdioServerParameters  # noqa: E402


def _result(r):
    assert not r.is_error, r.content
    if r.structured_content is not None:
        return r.structured_content.get("result", r.structured_content)
    return json.loads(r.content[0].text)


def _error(r):
    assert r.is_error, r.content
    return r.content[0].text


@pytest.fixture
def mcp_server(pyri_core, pyri_env, tmp_path):
    params = StdioServerParameters(
        command=util.console_script("pyri-mcp"),
        args=["--device-manager-url", util.DEVICE_MANAGER_URL, "--checkout-dir", str(tmp_path / "checkout")],
        env=pyri_env,
        cwd=str(tmp_path),
    )
    return params


def _run(mcp_server, fn):
    async def main():
        async with Client(mcp_server, read_timeout_seconds=60) as client:
            await fn(client)

    # In a thread of its own: with the browser tests, pytest-playwright's sync API keeps an asyncio loop running in
    # this thread, and anyio.run refuses to start another
    with ThreadPoolExecutor(1) as pool:
        pool.submit(anyio.run, main).result()


def test_mcp_tools(mcp_server):
    async def check(client):
        tools = {t.name for t in (await client.list_tools()).tools}
        assert {
            "list_procedures",
            "list_globals",
            "list_sandbox_functions",
            "read_procedure",
            "write_procedure",
            "release_procedure",
        } <= tools

        functions = _result(await client.call_tool("list_sandbox_functions", {"query": "global_variable_add"}))
        assert "global_variable_add" in [f["name"] for f in functions]

    _run(mcp_server, check)


def test_mcp_procedure_checkout(mcp_server, variable_storage, sandbox):
    """Create a procedure through the MCP server, run it in the sandbox, then edit it while it changes in PyRI"""
    name = "mcp_test_hello"

    async def check(client):
        r = _result(await client.call_tool("read_procedure", {"name": name}))
        assert r["new"] is True
        with open(r["path"], "w") as f:
            f.write(f"def {name}():\n    print('hello from mcp')\n")
        assert _result(await client.call_tool("write_procedure", {"name": name}))["result"] == "created"

        [p] = [p for p in _result(await client.call_tool("list_procedures", {})) if p["name"] == name]
        assert p["kind"] == "pyri"
        assert p["tags"] == ["procedure:pyri"]
        assert p["uid"] == variable_storage.getf_variable_info("procedure", name).uid
        assert p["checkout"]["local_changes"] is False

        res = await anyio.to_thread.run_sync(lambda: util.run_procedure(sandbox, name))
        assert "hello from mcp" in "\n".join(res.printed)

        # Someone else edits it in PyRI: the write is refused, and goes through with force
        await anyio.to_thread.run_sync(
            lambda: variable_storage.setf_variable_value(
                "procedure", name, RR.VarValue(f"def {name}():\n    print('theirs')\n", "string")
            )
        )
        with open(r["path"], "w") as f:
            f.write(f"def {name}():\n    print('mine')\n")
        assert "changed in PyRI since it was checked out" in _error(
            await client.call_tool("write_procedure", {"name": name})
        )
        assert "not written" in _error(await client.call_tool("release_procedure", {"name": name}))
        assert _result(await client.call_tool("write_procedure", {"name": name, "force": True}))["result"] == "written"
        assert variable_storage.getf_variable_value("procedure", name).data == f"def {name}():\n    print('mine')\n"

        # Renamed in PyRI: the write says the new name instead of creating the old one again
        await anyio.to_thread.run_sync(lambda: variable_storage.rename_variable("procedure", name, name + "_renamed"))
        with open(r["path"], "w") as f:
            f.write(f"def {name}():\n    print('mine again')\n")
        assert f"renamed in PyRI to {name}_renamed" in _error(await client.call_tool("write_procedure", {"name": name}))
        assert name not in variable_storage.getf_variable_names("procedure")
        # Renamed back, it is the same procedure, but the renames changed it (updated_on): a conflict, then force
        await anyio.to_thread.run_sync(lambda: variable_storage.rename_variable("procedure", name + "_renamed", name))
        assert "changed in PyRI since it was checked out" in _error(
            await client.call_tool("write_procedure", {"name": name})
        )
        assert _result(await client.call_tool("write_procedure", {"name": name, "force": True}))["result"] == "written"

        # A syntax error is refused before anything is written
        with open(r["path"], "w") as f:
            f.write(f"def {name}(:\n")
        assert "line 1" in _error(await client.call_tool("write_procedure", {"name": name}))

        assert _result(await client.call_tool("release_procedure", {"name": name, "discard": True}))["released"]

    try:
        _run(mcp_server, check)
    finally:
        try:
            variable_storage.delete_variable("procedure", name)
        except Exception:
            pass
        try:
            variable_storage.delete_variable("procedure", name + "_renamed")
        except Exception:
            pass


def test_mcp_globals(mcp_server, variable_storage):
    util.add_global(variable_storage, "mcp_test_pose", "double[]", np.zeros(6), tags=["kind:joint_pose"])

    async def check(client):
        globals_ = _result(await client.call_tool("list_globals", {"filter": {"tags": "kind:joint_pose"}}))
        [g] = [g for g in globals_ if g["name"] == "mcp_test_pose"]
        assert g["datatype"] == "double[]"
        assert "kind:joint_pose" in g["tags"]
        assert g["updated_on"].endswith("Z")
        assert g["uid"] == variable_storage.getf_variable_info("globals", "mcp_test_pose").uid

    try:
        _run(mcp_server, check)
    finally:
        variable_storage.delete_variable("globals", "mcp_test_pose")
