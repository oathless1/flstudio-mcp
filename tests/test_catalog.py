"""Exercise catalog tools against the MCP client and a simulated FL controller."""

from types import SimpleNamespace

import pytest
from fastmcp import Client

from fl_studio_mcp import protocol, safety
from fl_studio_mcp.music.catalog import CHAINS, PROFILES, identify, plan
from fl_studio_mcp.server import build_server
from fl_studio_mcp.tools import chains


@pytest.mark.parametrize("p", PROFILES, ids=lambda p: p.name)
def test_names(p):
    assert identify(p.name) is p
    for alias in p.aliases:
        assert identify(alias + " (VST3)") is p
    if p.mono:
        assert identify(p.name + " (Mono).dll") is p


def test_identity():
    assert identify("Pro-Q 3") is None
    assert identify("My Pro-Q 4 mix") is None
    assert identify("FL Studio VSTi") != identify("FL Studio VSTi (multi)")
    assert identify("Pro-Q 4") == identify("FabFilter Pro-Q 4.dll")
    assert identify("Valhalla Vintage Verb") == identify("ValhallaVintageVerb")


def test_effect_order():
    slots = [{"slot": 0, "name": "Pro-L 2"}, {"slot": 1, "name": "Pro-Q 4"}]
    assert plan("master", track=0, slots=slots)["effect_order"] == "out_of_order"
    slots[0]["slot"] = 4
    assert plan("master", track=0, slots=slots)["effect_order"] == "incomplete"
    slots.append({"slot": 3, "name": "FabFilter Pro-MB (Mono)"})
    assert plan("master", track=0, slots=slots)["effect_order"] == "matches"


@pytest.mark.asyncio
async def test_offline_catalog(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Offline catalog attempted discovery")

    monkeypatch.setattr(chains, "get_bridge", forbidden)
    async with Client(build_server()) as client:
        tools = {t.name for t in await client.list_tools()}
        assert not tools.intersection(
            {"fl_list_installed_plugins", "fl_list_presets", "fl_suggest_preset"}
        )
        result = await client.call_tool("fl_plugin_catalog", {"query": "guitar"})
        assert result.data["count"] == 2
        recipes = (await client.call_tool("fl_list_chains", {})).data
        assert set(recipes) == set(CHAINS)
        for recipe in CHAINS:
            result = await client.call_tool("fl_setup_chain", {"chain_type": recipe})
            assert all(s["state"] == "unchecked" for s in result.data["steps"])


@pytest.mark.asyncio
async def test_separate_addresses(monkeypatch, fake_bridge):
    monkeypatch.setattr(chains, "get_bridge", lambda: fake_bridge)
    fake_bridge.replies.update(
        {
            protocol.CMD_PLUGIN_LIST: {
                "slots": [
                    {"name": "Archetype: Gojira", "slot": 3},
                    {"name": "Pro-Q 4", "slot": 4},
                    {"name": "FabFilter Pro-Q 4", "slot": 5},
                ]
            },
            protocol.CMD_PLUGIN_GET_PARAMS: {"plugin": "Ample Metal Hellrazer"},
        }
    )
    async with Client(build_server()) as client:
        result = await client.call_tool(
            "fl_setup_chain", {"chain_type": "metal rhythm", "track": 1, "channel": 0}
        )
    steps = result.data["steps"]
    assert [s["state"] for s in steps] == [
        "loaded",
        "missing",
        "loaded",
        "choose_instance",
        "missing",
    ]
    assert steps[0]["matches"][0]["track"] == 0
    assert steps[0]["matches"][0]["slot"] == -1
    assert steps[2]["matches"][0]["track"] == 1
    assert len(steps[3]["matches"]) == 2
    assert not plan("unknown")["ok"]


def test_sparse_pages(fake_bridge):
    base = {"plugin": "Pro-Q 4", "total": 600}
    fake_bridge.replies[protocol.CMD_PLUGIN_GET_PARAMS] = [
        dict(base, params=[], next_start=150),
        dict(
            base,
            params=[{"i": 186, "name": "Band 1 Gain"}, {"i": 187, "name": "Band 2 Gain"}],
            next_start=188,
        ),
    ]
    out = chains.inspect_controls(fake_bridge, 0, 1, "gain", limit=1)
    assert out["controls"][0]["i"] == 186 and out["next_start"] == 187


@pytest.mark.parametrize("plugin,slot", [("Ample Metal R", -1), ("Pro-C 3", 1)])
def test_inspect_change_and_undo(controller, changelog, fake_bridge, plugin, slot):
    state = {"plugin": plugin, "name": "Very long control name that would be truncated", "v": 0.25}
    controller.plugins = SimpleNamespace(
        isValid=lambda *_: True,
        getParamCount=lambda *_: 1,
        getPluginName=lambda *_: state["plugin"],
        getParamName=lambda *_: state["name"],
        getParamValue=lambda *_: state["v"],
        getParamValueString=lambda *_: str(state["v"]),
        setParamValue=lambda v, *_: state.update(v=v),
    )

    class Bridge:
        def call(self, cmd, args):
            if cmd == "get_project_state":
                return fake_bridge.call(cmd, args)
            return {
                "plugin_get_params": controller._h_plugin_get_params,
                "plugin_get_param": controller._h_plugin_get_param,
                "plugin_set_param": controller._h_plugin_set_param,
            }[cmd](args)

    b = Bridge()
    control = chains.inspect_controls(b, 0, slot)["controls"][0]
    assert control["name"] == state["name"]
    args = (b, 0, slot, plugin, 0, control["name"], 0.55)
    safety.set_dry_run(True)
    try:
        assert chains.change(*args)["dry_run"] and state["v"] == 0.25
    finally:
        safety.set_dry_run(False)
    result = chains.change(*args)
    assert result["verified"] and state["v"] == 0.55
    state["plugin"] = "Something else"
    with pytest.raises(ValueError, match="changed"):
        chains.change(*args)
    assert not safety.rollback_last_change(b)["ok"]
    assert state["v"] == 0.55
    state["plugin"] = plugin
    state["name"] = "Unrelated control"
    assert not safety.rollback_last_change(b)["ok"]
    state["name"] = control["name"]
    assert safety.rollback_last_change(b)["ok"] and state["v"] == 0.25


def test_refuse_legacy_controller(fake_bridge):
    fake_bridge.replies[protocol.CMD_PLUGIN_GET_PARAMS] = {"plugin": "Pro-Q 4"}
    with pytest.raises(ValueError, match="controller"):
        chains.change(fake_bridge, 1, 2, "Pro-Q 4", 1, "Gain", 0.4)
    assert not fake_bridge.calls_to(protocol.CMD_PLUGIN_SET_PARAM)


def test_rejected_value_is_reported(fake_bridge, changelog):
    fake_bridge.replies.update(
        {
            protocol.CMD_PLUGIN_GET_PARAMS: {
                "plugin": "Pro-Q 4",
                "catalog_guard": True,
                "params": [{"i": 5, "name": "Band 1 Gain"}],
            },
            protocol.CMD_PLUGIN_GET_PARAM: {"v": 0.31},
            protocol.CMD_PLUGIN_SET_PARAM: {"v": 0.6},
        }
    )
    result = chains.change(fake_bridge, 1, 2, "Pro-Q 4", 5, "Band 1 Gain", 0.6)
    assert not result["ok"] and not result["verified"]
    assert result["after"]["v"] == 0.31
    assert all(
        call["expected_plugin"] == "Pro-Q 4"
        for call in fake_bridge.calls_to(protocol.CMD_PLUGIN_SET_PARAM)
    )
