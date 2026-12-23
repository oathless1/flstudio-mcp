"""Opt-in FL Studio 2025 integration test. Only uses factory projects in fresh folders."""

import os
import shutil
import sys
import threading
from pathlib import Path

import numpy as np
import pytest

from fl_studio_mcp.music import ost_audio as audio
from fl_studio_mcp.music import ost_mix as mix_job
from fl_studio_mcp.music import ost_project as fp
from fl_studio_mcp.music import studio_edit as ed


@pytest.mark.skipif(
    sys.platform != "win32" or os.getenv("FLSTUDIO_MCP_NATIVE_TESTS") != "1",
    reason="Set FLSTUDIO_MCP_NATIVE_TESTS=1 on a Windows FL Studio 2025 machine",
)
def test_native_fl(tmp_path, monkeypatch):
    from pedalboard.io import AudioFile

    monkeypatch.setenv("FLSTUDIO_MCP_OUTPUT", str(tmp_path))

    def render(path, duration):
        if audio.fl_pids():
            pytest.fail("Another FL session is active")
        result = audio.render(str(path), 60, duration - 0.03)
        assert result["ok"], result
        with AudioFile(result["wav"]) as f:
            assert abs(f.frames / f.samplerate - duration) < 0.1
            samples = f.read(f.frames)
            sr = int(f.samplerate)
        # Align by beat, not by dividing the entire bounce (block padding at end).
        return np.stack(
            [
                np.abs(samples[:, n * sr : n * sr + int(0.85 * sr)]).max(axis=1)
                for n in range(duration)
            ]
        )

    cue = fp.Cue(
        title="Control",
        template="basic",
        bpm=120,
        parts=[fp.Part(pattern=1, channel=i, notes=[(60, i * 2, 0.25, 110)]) for i in range(2)],
        clips=[fp.Placement(pattern=1, track=1, start=0, length=4, repeat=2)],
    )
    src = fp.build(cue, tmp_path)["project"]
    rev = ed.page(src, "notes")["revision"]
    stems = ed.stem_projects(
        src, rev, [ed.Stem(name="Kick", channels=[0]), ed.Stem(name="Clap", channels=[1])], tmp_path
    )
    for i, path in enumerate(stems):
        peaks = render(path, 4)
        assert peaks[i::2].max() > 0.01 and peaks[1 - i :: 2].max() < 0.002
    mix = ed.Edit(
        template=src,
        revision=rev,
        mixer=[ed.MixerChange(insert=1, pan=-1, volume=0.65), ed.MixerChange(insert=2, pan=1)],
        effects=[ed.EffectChange(insert=2, slot=1, bank="metal", bank_insert=2, bank_slot=1)],
        automation=[
            ed.Lane(
                target="channel_volume",
                index=1,
                track=6,
                points=[(0, 0), (3, 0), (4, 0.8), (8, 0.8)],
            )
        ],
    )
    peak = render(ed.edit(mix, fp.new_folder("mix"))["project"], 4)
    assert peak[1].max() < 0.01 and peak[3, 1] > 0.05 and peak[0, 1] < 0.005 and peak[3, 0] < 0.01
    shortened = ed.Edit(
        template=src,
        revision=rev,
        clips=[ed.ClipChange(index=1, length=2)],
        channels=[
            ed.ChannelChange(
                channel=0, replace_with=fp.Instrument(bank="metal", channel=1), mixer=1
            )
        ],
        effects=[ed.EffectChange(insert=1, slot=1, bank="metal", bank_insert=0, bank_slot=8)],
        automation=[
            ed.Lane(
                target="effect_param",
                index=1,
                slot=1,
                track=4,
                plugin="Fruity PanOMatic",
                parameter=0,
                points=[(0, 0.02), (1, 0.02), (3, 0.98), (6, 0.98)],
            )
        ],
    )
    out = ed.edit(shortened, fp.new_folder("new"))
    peaks = render(out["project"], 3)
    assert peaks[0, 0] > peaks[0, 1] * 3 and peaks[2, 1] > peaks[2, 0] * 3


@pytest.mark.skipif(
    sys.platform != "win32"
    or os.getenv("FLSTUDIO_MCP_NATIVE_TESTS") != "1"
    or not shutil.which("ffmpeg"),
    reason="Requires Windows FL Studio, FFmpeg and FLSTUDIO_MCP_NATIVE_TESTS=1",
)
def test_mix_through_loop(tmp_path, monkeypatch):
    monkeypatch.setenv("FLSTUDIO_MCP_OUTPUT", str(tmp_path))
    if audio.fl_pids():
        pytest.fail("Another FL session is active")
    cue = fp.Cue(
        title="Balance",
        bpm=120,
        parts=[fp.Part(pattern=1, channel=i, notes=[(60, i * 2, 0.25, 110)]) for i in range(2)],
        clips=[fp.Placement(pattern=1, track=1, start=0, length=4, repeat=2)],
    )
    src = fp.build(cue, tmp_path)["project"]
    rev = ed.page(src, "notes")["revision"]
    plan = mix_job.Mix(
        template=src,
        revision=rev,
        target_lufs=-30,
        timeout=60,
        groups=[dict(name="Kick", channels=[0]), dict(name="Clap", channels=[1])],
        master=dict(
            target_lufs=-18, ratio=1.2, width=0.95, limit_db=3, eq=[dict(frequency=225, gain_db=-1)]
        ),
        loop=dict(bpm=120, beats=4, mode="crossfade", post_ms=50),
    )
    reports = []
    mix_job.run(plan, fp.new_folder("production"), threading.Event(), reports.append)
    result = reports[-1]
    assert result["ok"] and result["target_met"], result
    assert result["balance"]["accepted"] and result["balance_met"]
    assert result["master"]["target_met"]
    assert result["loop"]["loop_frames"] == 2 * result["loop"]["sample_rate"]
    assert Path(result["final_wav"]).is_file()
    assert ed.page(src, "notes")["revision"] == rev
