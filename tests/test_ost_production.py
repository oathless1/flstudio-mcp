"""Regression tests for saved-project performance, native mix jobs and WAV finishing."""

import json
import shutil
import threading
from pathlib import Path

import mido
import numpy as np
import pytest
from fastmcp import Client

from fl_studio_mcp import safety
from fl_studio_mcp.music import ost_finish as finish
from fl_studio_mcp.music import ost_mix as mix
from fl_studio_mcp.music import ost_performance as perf
from fl_studio_mcp.music import ost_project as fp
from fl_studio_mcp.music import studio_edit as ed
from fl_studio_mcp.server import build_server


@pytest.mark.parametrize(
    "kind", ["smooth", "ease_in", "ease_out", "hold", "sine", "triangle", "pump"]
)
def test_curve(kind):
    periodic = kind in ("sine", "triangle", "pump")
    points = perf.Shape(kind=kind, cycles=2 if periodic else 1).expand([(0, 0.1), (4, 0.9)])
    assert points[0] == (0, 0.1)
    assert points[-1] == pytest.approx((4, 0.1 if periodic else 0.9))
    assert all(a[0] < b[0] for a, b in zip(points, points[1:], strict=False))
    assert min(x[1] for x in points) >= 0.1
    assert max(x[1] for x in points) > 0.85


def test_curve_limit():
    with pytest.raises(ValueError, match="2048"):
        ed.Lane(
            target="channel_pan",
            index=0,
            track=1,
            points=[(0, 0), (4, 1)],
            shape=dict(kind="sine", cycles=128),
        )


def test_performance_preview_and_commit(song):
    path = str(Path(song))
    before = Path(path).read_bytes()
    plan = perf.Feel(
        template=path,
        revision=ed.revision(before),
        channel=1,
        pattern=1,
        velocity_jitter=10,
        gate=0.75,
        transpose=2,
        seed=22,
        grid=1,
        swing=0.25,
    )
    preview = perf.perform(plan, True)
    assert "project" not in preview
    result = perf.perform(plan, False)
    assert result["changed"] == 1 and result["preview"] == preview["preview"]
    assert Path(path).read_bytes() == before
    notes = ed.page(result["project"], "notes")["items"]
    assert notes[0]["key"] == 60 and notes[1]["key"] == 63
    assert notes[1]["position"] == 120 and notes[1]["length"] == 36 and notes[1]["group"] == 7
    with pytest.raises(ValueError, match="Stale"):
        perf.perform(plan.model_copy(update={"revision": "0" * 64}), True)


def test_strum(song):
    cue = fp.Cue(
        title="Strum",
        template=song,
        parts=[dict(channel=1, pattern=2, notes=[(k, 0, 1, 90) for k in (60, 64, 67)])],
    )
    src = fp.build(cue, fp.new_folder("strum"))["project"]
    feel = perf.Feel(
        template=src,
        revision=ed.page(src, "notes")["revision"],
        channel=1,
        pattern=2,
        strum_ms=50,
        order="down",
    )
    path = perf.perform(feel, False)["project"]
    assert [(n["key"], n["position"]) for n in ed.page(path, "notes", pattern=2)["items"]] == [
        (67, 0),
        (64, 10),
        (60, 19),
    ]


def test_midi(tmp_path):
    midi = mido.MidiFile(ticks_per_beat=480)
    track = midi.add_track()
    track.extend(
        [
            mido.Message("control_change", control=64, value=127),
            mido.Message("note_on", note=60),
            mido.Message("note_off", note=60, time=480),
            mido.MetaMessage("set_tempo", tempo=1000000),
            mido.Message("pitchwheel", pitch=-8192),
            mido.Message("note_on", note=60, time=240),
            mido.Message("note_off", note=60, time=240),
            mido.Message("pitchwheel", pitch=8191),
            mido.Message("control_change", control=64, value=0, time=480),
        ]
    )
    path = tmp_path / "song.mid"
    midi.save(path)
    with pytest.raises(ValueError, match="flatten_bpm"):
        perf.midi_data(path, True, None)
    notes, length, _, events, summary = perf.midi_data(path, True, 120)
    assert notes[0] == [(60, 0, 2, 64), (60, 2, 3, 64)] and length == 5
    assert summary["extended_notes"] == 2
    assert perf.midi_data(path, False, 120)[0][0][0][2] == 1
    lane = perf.Control(midi=0, track=2, source="pitch", target="channel_pitch").lane(
        events[0, "pitch"], 3, length, 96
    )
    assert lane.index == 3 and lane.points[0] == (0, 0.5) and lane.points[-1] == (5, 1)
    assert (1, 0) in lane.points and (3, 1) in lane.points


@pytest.mark.parametrize("failure", ["none", "cancel", "blocked", "stale", "silent", "limit"])
def test_mix_manifest(song, monkeypatch, failure):
    stop = threading.Event()
    if failure == "cancel":
        stop.set()
    monkeypatch.setattr(mix.shutil, "which", lambda _: "ffmpeg")
    renders = []

    def render(path, timeout, minimum):
        renders.append(path)
        if failure == "blocked":
            return dict(ok=False, pid=42, error="blocked")
        if failure == "silent":
            return dict(ok=False, error="silence")
        vol = ed.page(path, "mixer", insert=0)["items"][0]["volume_raw"] / 12800
        db = 50 * np.log10(vol)
        return dict(
            ok=True,
            wav="example.wav",
            metrics=dict(
                integrated_lufs=-12 + db,
                true_peak_dbtp=-2 + db,
                frames=88200,
                sample_rate=44100,
                channels=2,
                rms_dbfs=-14 + db,
            ),
        )

    monkeypatch.setattr(mix.audio, "render", render)
    rev = ed.page(song, "notes")["revision"] if failure != "stale" else "0" * 64
    goal = -8 if failure == "limit" else -18
    plan = mix.Mix(template=song, revision=rev, target_lufs=goal)
    logs = []
    mix.run(plan, fp.new_folder("testmix"), stop, logs.append)
    result = logs[-1]
    assert json.loads(Path(result["manifest"]).read_text()) == result
    if failure == "none":
        assert result["target_met"] and result["completed"] == 2
        assert result["selected"]["metrics"]["integrated_lufs"] == pytest.approx(goal, abs=0.01)
        assert ed.page(song, "mixer")["items"][0]["volume_raw"] == 12800
    elif failure == "limit":
        assert result["ok"] and not result["target_met"] and len(renders) == 1
    else:
        assert (
            result["state"]
            == dict(cancel="cancelled", blocked="blocked_by_fl", stale="failed", silent="failed")[
                failure
            ]
        )
        assert len(renders) == int(failure in ("blocked", "silent"))


def test_group_guard():
    with pytest.raises(ValueError, match="disjoint"):
        mix.Mix(
            template="x",
            revision="0" * 64,
            groups=[dict(name="a", channels=[1]), dict(name="b", channels=[1, 2])],
        )


@pytest.fixture
def waves(tmp_path):
    stream = pytest.importorskip("pedalboard.io").AudioFile
    paths = []
    for i in range(2):
        path = tmp_path / f"{i}.wav"
        x = 0.8 * np.sin(2 * np.pi * 440 * np.arange(144000) / 48000) / (i + 1)
        with stream(str(path), "w", 48000, 2, bit_depth=24) as out:
            out.write(np.array([x, x], dtype=np.float32))
        paths.append(str(path))
    return paths


@pytest.mark.parametrize("mode", ["cut", "wrap_tail", "crossfade"])
def test_loops(tmp_path, waves, mode):
    plan = finish.Loop(
        paths=waves,
        bpm=120,
        start_beat=1,
        beats=4,
        save_intro=True,
        mode=mode,
        post_ms=0 if mode == "cut" else 250,
        peak_dbfs=-6,
    )
    result = finish.loop(plan, tmp_path)
    metrics = [o["metrics"] for o in result["outputs"]]
    assert result["ok"] and result["shared_gain_db"] < 0
    assert [m["frames"] for m in metrics] == [24000, 96000] * 2
    assert metrics[1]["sample_peak_dbfs"] - metrics[3]["sample_peak_dbfs"] == pytest.approx(
        6.02, abs=0.02
    )
    assert max(m["sample_peak_dbfs"] for m in metrics) <= -6


def test_short_loop(tmp_path, waves):
    with pytest.raises(ValueError, match="Short WAV"):
        finish.loop(
            finish.Loop(paths=waves, bpm=120, beats=6, mode="crossfade", post_ms=50), tmp_path
        )


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed")
def test_master(tmp_path, waves):
    plan = finish.Master(
        path=waves[0],
        target_lufs=-16,
        width=0.9,
        ratio=1.5,
        limit_db=2,
        eq=[dict(frequency=400, gain_db=-1)],
    )
    result = finish.master(plan, tmp_path)
    assert result["target_met"] and result["ok"]
    assert result["metrics"]["frames"] == 144000
    assert result["metrics"]["true_peak_dbtp"] <= -1.5
    assert json.loads(Path(result["report"]).read_text()) == result


@pytest.mark.asyncio
async def test_preview_no_io(monkeypatch):
    monkeypatch.setattr(safety, "_dry_run", True)
    opts = dict(template="absent", revision="0" * 64)
    async with Client(build_server()) as client:
        for name, args in [
            ("automix", opts),
            ("perform", dict(**opts, channel=0, pattern=1)),
            ("master", dict(path="absent")),
            ("loop", dict(paths=["absent"], bpm=90, beats=4)),
        ]:
            data = dict(plan=args)
            if name == "perform":
                data["preview_only"] = False
            result = await client.call_tool("fl_ost_" + name, data)
            assert result.data["dry_run"]
