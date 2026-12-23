"""No desktop, microphone, real VST, or user project needed."""

import json
import shutil
import struct
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastmcp import Client

from fl_studio_mcp import safety
from fl_studio_mcp.music import ost_audio as audio
from fl_studio_mcp.music import ost_project as project
from fl_studio_mcp.music import ost_sound as sound
from fl_studio_mcp.server import build_server
from fl_studio_mcp.tools import ost


@pytest.fixture
def template(tmp_path, monkeypatch):
    pytest.importorskip("flpkit")
    monkeypatch.setenv("FLSTUDIO_MCP_OUTPUT", str(tmp_path))
    path = tmp_path / "seed.flp"
    project.save(
        path,
        struct.pack("<HHH", 0, 1, 96),
        [
            (199, b"25.1.0.0\0"),
            (156, struct.pack("<I", 120000)),
            (9, b"\0"),
            (146, bytes(4)),
            (64, bytes(2)),
            (21, b"\0"),
            (201, bytes(2)),
            (212, bytes(52)),
            (203, "Test\0".encode("utf-16-le")),
            (128, bytes(4)),
            (20, b"\0"),
            (99, bytes(2)),
            (233, b""),
        ],
    )
    return path


def cue(**fields):
    return project.Cue(
        title="Room",
        bpm=120,
        parts=[project.Part(channel=0, pattern=2, notes=[(60, 0, 0.25, 100), (67, 0.5, 0.25, 85)])],
        clips=[project.Placement(track=4, start=0, length=1, pattern=2, repeat=2)],
        **fields,
    )


def test_placement_and_donor(template, tmp_path):
    original = template.read_bytes()
    c = cue(
        template=str(template), instruments=[project.Instrument(bank=str(template), name="Extra")]
    )
    r = project.build(c, tmp_path)
    assert r["added_instruments"] == [{"channel": 1, "instrument": "Sampler"}]
    saved = project.inspect_project(r["project"])
    assert saved["channels"][1]["name"] == "Extra" and saved["note_count"] == 2
    assert [(p["track"], p["position"]) for p in saved["playlist"]] == [(4, 0), (4, 96)]
    assert original == template.read_bytes()
    more = project.Cue(
        title="New",
        template=r["project"],
        clips=[project.Placement(track=5, start=3, length=1, pattern=2)],
    )
    assert project.build(more, tmp_path)["total_clips"] == 3
    more.title = "Replaced"
    more.replace_playlist = True
    assert project.build(more, tmp_path)["total_clips"] == 1
    with pytest.raises(ValueError, match="Occupied"):
        project.build(cue(template=r["project"]), project.new_folder("trial"))


@pytest.mark.parametrize("field", ["pattern", "pitch", "channel"])
def test_failed_build_has_no_partial(template, tmp_path, field):
    c = cue(template=str(template))
    if field == "pattern":
        c.clips[0].pattern = 8
    elif field == "pitch":
        c.parts[0].notes = [(200, 0, 0.25, 100)]
    else:
        c.parts[0].channel = 12
    with pytest.raises(ValueError):
        project.build(c, tmp_path)
    assert not (tmp_path / "Room.flp").exists()


def test_fl_exit_code_alone_is_not_success(monkeypatch, template):
    monkeypatch.setattr(audio, "application", lambda: template.parent / "FL64.exe")
    monkeypatch.setattr(
        audio.subprocess, "Popen", lambda *a, **kw: SimpleNamespace(wait=lambda **k: 0)
    )
    assert not audio.render(str(template), 20)["ok"]


def test_batch_partial_failure_report(template, tmp_path, monkeypatch):
    job = tmp_path.name
    monkeypatch.setitem(ost._jobs, job, {"stop": threading.Event()})
    ost._run(tmp_path, [cue(template=str(template)), cue(template="nonexistent")], "projects", 15)
    report = json.loads((tmp_path / "results.json").read_text())
    assert report["failed"] == 1 and report["state"] == "done_with_errors"
    assert Path(report["results"][0]["project"]).is_file()


def test_bad_targets():
    with pytest.raises(ValueError):
        project.Cue(title="../danger")
    with pytest.raises(ValueError):
        sound.expand(sound.Score(cue=cue(), voices={}))
    with pytest.raises(ValueError):
        project.source("relative.flp")


@pytest.mark.parametrize("voice", sound.VOICES)
def test_voices(voice):
    x = sound.synth(voice, 36, 0.22, np.random.default_rng(9))
    assert np.isfinite(x).all() and np.abs(x).max() > 0.02


def test_real_audio_and_stems(tmp_path):
    pytest.importorskip("pedalboard")
    s = sound.Score(cue=cue(), loop=True, stems=True, voices={0: sound.Voice(sound="glass")})
    r = sound.bounce(s, tmp_path)
    assert r["ok"] and r["metrics"]["frames"] == 48000
    assert r["metrics"]["samples_at_full_scale"] == 0
    assert audio.meters(Path(r["stems"][0]))["frames"] == 48000
    if shutil.which("ffmpeg"):
        assert r["metrics"]["integrated_lufs"] < 0 and r["metrics"]["true_peak_dbtp"] < 0


def test_loopback_scope(monkeypatch):
    pytest.importorskip("pedalboard")
    from pedalboard.io import AudioFile

    class Capture:
        def __init__(self, pid, output_path):
            assert pid == 123
            self.path = output_path

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def start(self):
            with AudioFile(self.path, "w", 48000, 2) as file:
                file.write(np.array([np.sin(np.arange(96000) * 0.2) * 0.1] * 2, dtype="float32"))

        @staticmethod
        def is_supported():
            return True

    monkeypatch.setattr(audio, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(audio, "fl_pids", lambda: [123])
    monkeypatch.setattr(audio, "time", SimpleNamespace(sleep=lambda t: None))
    monkeypatch.setitem(
        sys.modules, "process_audio_capture", SimpleNamespace(ProcessAudioCapture=Capture)
    )
    assert not audio.live(2, pid=321)["ok"]
    result = audio.live(2)
    assert result["ok"] and result["metrics"]["frames"] == 96000 and "wav" not in result


@pytest.mark.asyncio
async def test_mcp(tmp_path, monkeypatch):
    pytest.importorskip("pedalboard")
    monkeypatch.setenv("FLSTUDIO_MCP_OUTPUT", str(tmp_path))
    async with Client(build_server()) as client:
        safety.set_dry_run(True)
        try:
            for name, opts in [
                ("listen", {}),
                ("record_mix", {"seconds": 5}),
                ("render", {"project_path": "skip"}),
                ("build", {"cue": cue().model_dump()}),
            ]:
                assert (await client.call_tool("fl_ost_" + name, opts)).data["dry_run"]
        finally:
            safety.set_dry_run(False)
        assert not list(tmp_path.iterdir())
        r = await client.call_tool(
            "fl_ost_bounce",
            {
                "score": {
                    "cue": cue().model_dump(),
                    "voices": {"0": {"sound": "piano"}},
                    "loop": True,
                }
            },
        )
        if shutil.which("ffmpeg"):
            clip = await client.call_tool("fl_ost_audition", {"path": r.data["wav"], "seconds": 1})
            assert (
                clip.content[0].type == "audio"
                and clip.content[0].model_dump(by_alias=True)["mimeType"] == "audio/wav"
            )
            game = await client.call_tool(
                "fl_ost_deliver", {"path": r.data["wav"], "format": "ogg"}
            )
            assert game.data["ok"] and game.data["metrics"]["frames"] == 48000
