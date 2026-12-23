"""Exercise MCP through the actual controller with only FL's external APIs stubbed."""

import sys
from copy import copy
from types import SimpleNamespace

import pytest
from fastmcp import Client

from fl_studio_mcp import connection, pyscript_gen, safety
from fl_studio_mcp.server import build_server
from fl_studio_mcp.tools import studio_live


@pytest.fixture
def daw(controller, changelog, monkeypatch):
    c = controller
    state = SimpleNamespace(name="Bass", target=2, mode=0, global_index=7, beats=4)
    c.channels.channelCount = lambda: 1
    c.channels.getChannelIndex = lambda i: state.global_index
    c.channels.getChannelName = lambda i: state.name
    c.channels.setChannelName = lambda i, v: setattr(state, "name", v)
    c.channels.getTargetFxTrack = lambda i: state.target
    c.channels.setTargetFxTrack = lambda i, v: setattr(state, "target", v)
    c.channels.getGridBit = lambda i, s: s == 3
    c.channels.getChannelPan = lambda i: 0
    c.channels.getChannelVolume = lambda i: 0.8
    c.channels.isChannelMuted = c.channels.isChannelSolo = lambda i: False
    c.mixer.trackCount = lambda: 32
    c.transport.getLoopMode = lambda: state.mode
    c.transport.setLoopMode = lambda: setattr(state, "mode", 1 - state.mode)
    c._is_recording = lambda: False
    c.patterns.patternNumber = c.patterns.patternCount = lambda: 1
    c.patterns.getPatternName = lambda i: "Test"
    c.patterns.getPatternLength = lambda i: state.beats
    c.patterns.setPatternLength = lambda i, v: setattr(state, "beats", v)
    c.plugins.isValid = lambda i, s: s in (-1, 0)
    c.plugins.getPluginName = lambda i, s: "Synth" if s == -1 else "Limiter"
    c._project_token = lambda: "live-session"
    c._project_loading = False

    def call(command, params=None):
        if command == "get_project_state":
            return dict(
                project_token="live-session",
                project_loading=False,
                pattern_number=1,
                channel_count=1,
            )
        return c._dispatch(command, params or {})

    bridge = SimpleNamespace(call=call)
    monkeypatch.setattr(studio_live, "get_bridge", lambda: bridge)
    monkeypatch.setattr(connection, "_bridge", bridge)
    return state


@pytest.mark.asyncio
async def test_live_summary(daw):
    async with Client(build_server()) as client:
        page = (await client.call_tool("fl_live_overview", {"steps": 8})).data
        assert page["session"]["mode"] == "pattern"
        assert page["channels"][0]["steps_on"] == [3]
        assert page["channels"][0]["generator"] == "Synth"
        assert list(page["effects_by_insert"].values())[0][0]["name"] == "Limiter"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tool,params,field,value",
    [
        ("fl_set_channel_route", dict(channel=0, global_index=7, insert=3), "target", 3),
        ("fl_set_channel_name", dict(channel=0, global_index=7, name="Bass 2"), "name", "Bass 2"),
        ("fl_set_transport_mode", dict(mode="song"), "mode", 1),
        ("fl_set_pattern_length", dict(index=1, beats=16), "beats", 16),
    ],
)
async def test_restore(daw, tool, params, field, value):
    old = getattr(daw, field)
    async with Client(build_server()) as client:
        result = (await client.call_tool(tool, params)).data
        assert result["verified"] and getattr(daw, field) == value
        assert (await client.call_tool("fl_rollback_last_change", {})).data["ok"]
        assert getattr(daw, field) == old


def test_filter_change_guard(daw):
    with pytest.raises(ValueError, match="Rack channel changed"):
        studio_live.rack_change(0, 9, "target", 6)
    assert daw.target == 2
    studio_live.rack_change(0, 7, "target", 6)
    daw.global_index = 9
    assert not safety.rollback_last_change(connection._bridge)["ok"]
    assert daw.target == 6


def test_sparse(fake_bridge):
    fake_bridge.replies["plugin_get_params"] = [
        dict(total=155, next_start=150, params=[]),
        dict(total=155, next_start=None, params=[dict(i=154, name="Gain")]),
    ]
    data = connection.fetch_all_pages(fake_bridge, "plugin_get_params", "params")
    assert data["params"][0]["i"] == 154


def test_expression_survives_quantization(monkeypatch):
    class Note:
        def clone(self):
            return copy(self)

    notes = []
    score = SimpleNamespace(
        PPQ=96, getNote=notes.__getitem__, addNote=notes.append, clearNotes=lambda *_: notes.clear()
    )
    monkeypatch.setitem(sys.modules, "flpianoroll", SimpleNamespace(Note=Note, score=score))
    n = dict(pitch=57, time_bars=0.251, pan=0.35, release=0.3, slide=True, color=3, pitchofs=-4)
    exec(pyscript_gen.render_apply_script([n]), {})
    score.noteCount = 1
    exec(pyscript_gen.render_quantize_script(0.125), {})
    assert len(notes) == 1 and notes[0].time == 96
    assert (notes[0].pan, notes[0].release, notes[0].slide, notes[0].color, notes[0].pitchofs) == (
        0.35,
        0.3,
        True,
        3,
        -4,
    )
