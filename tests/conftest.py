"""Shared fixtures: a recording fake bridge + an isolated changelog.

No live FL anywhere -- every test drives safety/plugin/connection code
against :class:`FakeBridge`, which answers scripted responses and records
every call for assertions.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys
import types

import pytest

from fl_studio_mcp import safety


class FakeBridge:
    """Minimal stand-in for FLBridge/TCPBridge: records calls, replays replies.

    ``replies`` maps a command name to either a single response dict (always
    the same) or a list of responses consumed in order (last one repeats).
    """

    def __init__(self, replies=None):
        self.replies = {"get_project_state": {"project_token": "fake-project", "project_loading": False}, **(replies or {})}
        self.calls = []          # [(command, params), ...] in order

    def call(self, command, params=None):
        params = dict(params or {})
        self.calls.append((command, params))
        r = self.replies.get(command)
        if r is None:
            return {}
        if isinstance(r, list):
            return r.pop(0) if len(r) > 1 else r[0]
        return dict(r) if isinstance(r, dict) else r

    def calls_to(self, command):
        return [p for c, p in self.calls if c == command]


@pytest.fixture
def fake_bridge():
    return FakeBridge()


@pytest.fixture
def changelog(tmp_path, monkeypatch):
    """Point the safety changelog at a tmp file; return a fresh empty log."""
    monkeypatch.setattr(safety, "_DIR", tmp_path)
    monkeypatch.setattr(safety, "_PATH", tmp_path / "changelog.jsonl")
    log = safety.ChangeLog()
    monkeypatch.setattr(safety, "_log", log)
    return log


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch, request):
    """Speed up safety unit tests without changing installer readiness waits."""
    if request.node.path.name not in {"test_e1_write_verify.py", "test_review_faults.py"}:
        return
    import time
    monkeypatch.setattr(time, "sleep", lambda *_: None)


@pytest.fixture
def controller(monkeypatch):
    for name in ("channels", "device", "general", "midi", "mixer", "patterns",
                 "playlist", "plugins", "transport", "ui", "arrangement", "utils"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    path = (Path(__file__).resolve().parents[1] / "fl_controller"
            / "FLStudioMCP" / "device_FLStudioMCP.py")
    spec = importlib.util.spec_from_file_location("fl_controller_regression", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _no_live_pacing(monkeypatch):
    """Tests talk to fakes: skip the 0.4 s pace used against a live FL Studio."""
    monkeypatch.setattr(safety, "PLUGIN_SETTLE_SECONDS", 0.0)


def pytest_runtest_logreport(report):
    if report.failed and os.environ.get("GITHUB_ACTIONS"):
        crash = getattr(report.longrepr, "reprcrash", None)
        text = crash.message if crash else str(report.longrepr)
        reason = text.splitlines()[0][:300] if text else "failed"
        print("\n::error title=%s failed::%s" % (report.nodeid.split("::")[-1], reason), flush=True)


@pytest.fixture
def song(tmp_path, monkeypatch):
    import struct

    from fl_studio_mcp.music import ost_project as fp
    from fl_studio_mcp.music import studio_edit as ed

    pytest.importorskip("flpkit")
    monkeypatch.setenv("FLSTUDIO_MCP_OUTPUT", str(tmp_path))
    src = tmp_path / "source.flp"
    header = struct.pack("<HHH", 0, 2, 96)
    note = struct.Struct("<IHHIHH8B")
    notes = b"".join(
        note.pack(i * 96, 16384, i, 48, 60 + i, 7, 120, 0, 64, 0, 64, 100, 128, 128)
        for i in range(2)
    )
    rows = [
        (199, b"25.1.0\0"),
        (156, struct.pack("<I", 120000)),
        (9, b"\1"),
        (146, bytes(4)),
        (65, b"\1\0"),
        (224, notes),
    ]
    for i in range(2):
        rows.extend(
            [
                (64, struct.pack("<H", i)),
                (21, b"\0"),
                (201, bytes(2)),
                (212, bytes(52)),
                (203, ed._text("ABC"[i])),
                (0, b"\1"),
                (104, struct.pack("<H", i + 1)),
                (219, struct.pack("<iIi", 6400, 10000, 0) + bytes(12)),
                (20, b"\0"),
            ]
        )
    rows.extend(
        [
            (99, bytes(2)),
            (233, b""),
            (236, bytes(12)),
            (201, ed._text("Example FX")),
            (212, bytes(52)),
            (213, b"opaque"),
            (98, bytes(2)),
            (98, b"\1\0"),
            (
                225,
                b"".join(
                    struct.pack("<IIi", 0, adr, v)
                    for adr, v in [
                        (0x70001FC0, 12800),
                        (0x70001FC1, 0),
                        (0x70011F01, 12800),
                        (0x70011F00, 1),
                    ]
                ),
            ),
        ]
    )
    fp.save(src, header, rows)
    fp.place(
        src,
        fp.Cue(title="Test", clips=[fp.Placement(pattern=1, track=2, start=0, length=4)]),
        fp.read(src),
    )
    return str(src)
