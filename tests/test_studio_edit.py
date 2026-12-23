"""Synthetic FLP tests. No installed DAW, plugin scan or factory data needed."""

import struct
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastmcp import Client

from fl_studio_mcp import safety
from fl_studio_mcp.music import ost_audio as audio
from fl_studio_mcp.music import ost_project as fp
from fl_studio_mcp.music import studio_edit as ed
from fl_studio_mcp.server import build_server


@pytest.fixture
def song(tmp_path, monkeypatch):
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


def plan(path, **kw):
    return ed.Edit(template=path, revision=ed.page(path, "notes")["revision"], **kw)


def run(path, **kw):
    return ed.edit(plan(path, **kw), fp.new_folder("edited"))["project"]


def test_partial_changes(song):
    original = Path(song).read_bytes()
    page = ed.page(song, "notes", limit=1)
    assert page["next_offset"] == 1 and page["total"] == 2
    assert ed.page(song, "notes", channel=1)["items"][0]["index"] == 1
    assert ed.page(song, "patterns")["items"][0]["notes_by_channel"] == {0: 1, 1: 1}
    out = run(
        song,
        bpm=90,
        notes=[dict(index=1, pitch=74, start=2, length=1, velocity=85, pan=32)],
        clips=[dict(index=0, action="duplicate", start=4, track=3)],
        channels=[dict(channel=1, replace_with=dict(bank=song, channel=0), volume=0.5, pan=-1)],
    )
    notes = ed.page(out, "notes")["items"]
    assert notes[0] == page["items"][0]
    assert (notes[1]["key"], notes[1]["position"], notes[1]["pan"], notes[1]["velocity"]) == (
        74,
        192,
        32,
        85,
    )
    assert ed.page(out, "playlist", arrangement=0)["items"][1]["track"] == 3
    ch = ed.page(out, "channels", channel=1)["items"][0]
    assert (ch["name"], ch["mixer"], ch["volume"], ch["pan"]) == ("A", 2, 0.5, -1)
    out = run(out, notes=[dict(index=0, delete=True)], clips=[dict(index=0, action="delete")])
    assert ed.page(out, "notes")["total"] == 1 and ed.page(out, "playlist")["total"] == 1
    assert Path(song).read_bytes() == original


@pytest.mark.parametrize(
    "bad",
    [
        dict(notes=[dict(index=5, pitch=63)]),
        dict(clips=[dict(index=0, action="duplicate")]),
        dict(notes=[dict(index=0, delete=True, pan=2)]),
        dict(effects=[dict(insert=0, slot=0, remove=True, expected="Wrong")]),
        dict(mixer=[dict(insert=2, volume=0.2)]),
        dict(channels=[dict(channel=4, name="Unknown")]),
    ],
)
def test_atomic_failures(song, tmp_path, bad):
    with pytest.raises(ValueError):
        ed.edit(plan(song, **bad), tmp_path)
    assert not (tmp_path / "Edited.flp").exists()


def test_revision(song, tmp_path):
    change = plan(song, bpm=131)
    fp.engine().set_tempo(Path(song), 125)
    with pytest.raises(ValueError, match="Stale"):
        ed.edit(change, tmp_path)


def test_mixer_and_slot_state(song):
    out = run(
        song,
        effects=[dict(insert=0, slot=1, bank=song)],
        mixer=[dict(insert=0, slot=1, volume=0.6, pan=-0.5, wet=0.25, enabled=False)],
    )
    info = ed.page(out, "mixer", insert=0)["items"][0]
    assert info["effects"] == {"0": "Example FX", "1": "Example FX"}
    assert info["volume_raw"] == 7680 and info["pan_raw"] == -3200
    assert info["slots"][1] == dict(slot=1, wet_raw=3200, enabled=0)
    out = run(out, effects=[dict(insert=0, slot=1, remove=True, expected="Example FX")])
    assert ed.page(out, "effects")["total"] == 1


def test_create_lane(song, tmp_path):
    seed = tmp_path / "sfx.flp"
    h, rows = fp.events(Path(song))
    at = next(i for i, (tag, _) in enumerate(rows) if tag == 64)
    rows.insert(at, (227, struct.pack("<HHIIII", 0, 5, 0, 0, 8, 469)))
    at = next(i for i, (tag, _) in enumerate(rows) if tag == 99)
    h[2:4] = struct.pack("<H", 6)
    rows[at:at] = [
        (64, b"\5\0"),
        (21, b"\5"),
        (212, bytes(52)),
        (203, ed._text("Volume")),
        (144, bytes(4)),
        (145, bytes(4)),
        (234, bytes(133)),
    ]
    fp.save(seed, h, rows)
    lane = dict(
        target="channel_volume",
        index=1,
        track=4,
        start=1,
        points=[[0, 0], [2, 0.75]],
        seed=str(seed),
    )
    out = run(song, automation=[lane])
    assert ed.page(out, "automation")["items"][1]["value"] == 0.75
    assert ed.page(out, "playlist", channel=2)["items"][0]["position"] == 96
    with pytest.raises(ValueError, match="Already linked"):
        run(out, automation=[lane])


def test_stem_isolation(song, tmp_path):
    paths = ed.stem_projects(
        song,
        ed.page(song, "channels")["revision"],
        [ed.Stem(name="One", channels=[0]), ed.Stem(name="Two", channels=[1])],
        tmp_path,
    )
    assert [[x["enabled"] for x in ed.page(str(p), "channels")["items"]] for p in paths] == [
        [True, False],
        [False, True],
    ]


@pytest.mark.asyncio
async def test_read_edit_via_mcp(song):
    async with Client(build_server()) as client:
        res = (await client.call_tool("fl_ost_read", {"template": song, "section": "notes"})).data
        change = {"plan": {"template": song, "revision": res["revision"], "bpm": 108}}
        safety.set_dry_run(True)
        try:
            assert (await client.call_tool("fl_ost_edit", change)).data["dry_run"]
        finally:
            safety.set_dry_run(False)
        assert (await client.call_tool("fl_ost_edit", change)).data["bpm"] == 108


@pytest.mark.parametrize(
    "silent,duration,ok", [(True, 4, False), (False, 1, False), (False, 4, True)]
)
def test_native_render_validation(song, monkeypatch, silent, duration, ok):
    def launch(args, **kwargs):
        (Path(args[-1]).parent / "score.wav").write_bytes(bytes(50))
        return SimpleNamespace(wait=lambda **kw: 0)

    monkeypatch.setattr(audio, "application", lambda: Path(song).parent / "FL64.exe")
    monkeypatch.setattr(audio.subprocess, "Popen", launch)
    monkeypatch.setattr(
        audio, "meters", lambda path: dict(silent=silent, duration_seconds=duration)
    )
    assert audio.render(song, 20, 3)["ok"] is ok


@pytest.mark.asyncio
async def test_midi_import(song, tmp_path):
    import mido

    midi = mido.MidiFile(ticks_per_beat=480)
    for n in [0, 9]:
        t = midi.add_track()
        t.append(mido.Message("note_on", channel=n, note=60 + n, time=0))
        t.append(mido.Message("note_off", channel=n, note=60 + n, time=960))
    path = tmp_path / "input.mid"
    midi.save(path)
    args = dict(path=str(path), template=song)
    async with Client(build_server()) as client:
        name = "fl_ost_import_midi"
        info = (await client.call_tool(name, args)).data
        assert info["beats"] == 2 and len(info["channels"]) == 2
        args.update(mapping={"0": 1, "9": 0}, first_pattern=2, replace_playlist=True)
        result = (await client.call_tool(name, args)).data
        notes = ed.page(result["project"], "notes", pattern=3)["items"]
        assert len(notes) == 1 and notes[0]["key"] == 69 and notes[0]["channel"] == 0
        assert result["total_clips"] == 2


def test_resize_and_note_expression(song):
    path = run(
        song,
        clips=[dict(index=0, length=2)],
        notes=[dict(index=1, pitchofs=-12, color=3, release_raw=60, mod_x=88, mod_y=127)],
    )
    assert ed.page(path, "playlist")["items"][0]["length_beats"] == 2
    note = ed.page(path, "notes")["items"][1]
    assert (note["pitchofs"], note["color"], note["release_raw"], note["mod_x"], note["mod_y"]) == (
        -12,
        3,
        60,
        88,
        127,
    )


def test_automation_needs_exact_plugin_name(song):
    with pytest.raises(ValueError, match="Effect label"):
        run(
            song,
            automation=[
                dict(
                    target="effect_param",
                    index=0,
                    slot=0,
                    parameter=1,
                    plugin="Wrong",
                    track=3,
                    points=[[0, 0], [1, 1]],
                )
            ],
        )


def test_render_timeout_blocks_duplicate_launch(song, monkeypatch):
    calls = []

    def launch(args, **kw):
        calls.append(args)

        def wait(**kw):
            raise audio.subprocess.TimeoutExpired("test", 1)

        return SimpleNamespace(pid=3, wait=wait, poll=lambda: None)

    monkeypatch.setattr(audio, "_pending", None)
    monkeypatch.setattr(audio, "application", lambda: Path(song).parent / "FL64.exe")
    monkeypatch.setattr(audio.subprocess, "Popen", launch)
    assert audio.render(song, 30)["pid"] == 3
    assert not audio.render(song, 30)["ok"] and len(calls) == 1
