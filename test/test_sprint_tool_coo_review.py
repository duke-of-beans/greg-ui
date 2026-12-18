import asyncio
import importlib.util
import pathlib
import sys
import types
from datetime import datetime, timedelta, timezone

root = pathlib.Path(__file__).resolve().parents[1] / "backend/open_webui/greg"


def _load(name, fname):
    spec = importlib.util.spec_from_file_location(name, root / fname)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# Stub the heavy deps/package so the tool imports in a bare sandbox.
for name in ("open_webui", "open_webui.greg", "aiohttp"):
    sys.modules.setdefault(name, types.ModuleType(name))
pyd = types.ModuleType("pydantic")
pyd.BaseModel = type("BaseModel", (), {})
pyd.Field = lambda default=None, **kw: default
sys.modules["pydantic"] = pyd
_load("open_webui.greg.coo_triage", "coo_triage.py")
tool = _load("sprint_tool", "sprint_tool.py")


def _run(result):
    t = tool.Tools()

    async def fake(path, method="GET", data=None):
        fake.path = path
        return result

    t._supabase_query = fake
    return asyncio.run(t.coo_review()), fake.path


def test_stale_p0_escalates_and_queries_open_statuses():
    old = (datetime.now(timezone.utc) - timedelta(hours=10)).isoformat()
    out, path = _run([{"sprint_id": "S1", "title": "T", "project": "P", "priority": "P0",
                       "status": "pending", "created_at": old}])
    assert "Needs David (1)" in out
    assert "status=in.(running,pending,deferred,failed)" in path


def test_empty_queue_is_all_clear():
    assert _run([])[0] == "Queue is moving. Nothing needs David."


def test_unreachable_is_never_all_clear():
    assert "Could not check" in _run(None)[0]
    assert "Error querying" in _run({"error": "HTTP 500"})[0]
