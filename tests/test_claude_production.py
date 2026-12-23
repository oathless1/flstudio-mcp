"""Focused checks for the Claude production profile. No real FL or MIDI ports."""

from pathlib import Path

import numpy as np
import pytest
from fastmcp import Client

from fl_studio_mcp.music import ost_bars as bars
from fl_studio_mcp.music import ost_project as fp
from fl_studio_mcp.music import ost_review as charts
from fl_studio_mcp.music import ost_versions as versions
from fl_studio_mcp.music import studio_edit as ed
from fl_studio_mcp.server import build_server
from fl_studio_mcp.tools.ost_claude import COMPACT


def waltz(song):
    h, rows = fp.events(Path(song))
    rows[1:1] = [(17, bytes([3])), (18, bytes([4]))]
    fp.save(Path(song), h, rows)
    cue = fp.Cue(
        title="Preview",
        template=song,
        meter="3/4",
        bpm=96,
        replace_playlist=True,
        parts=[
            fp.Part(
                pattern=2, channel=0, notes=[(60, 0, 0.5, 70), (72, 3, 1, 80), (73, 3.25, 0.5, 90)]
            )
        ],
        clips=[fp.Placement(pattern=2, track=1, start=0, length=6)],
    )
    return fp.build(cue, fp.new_folder("waltz"))["project"]


def test_window_report_and_native_slice(song, tmp_path):
    src = waltz(song)
    w = charts.Review(template=src, bar=2, bars=1)
    result = charts.review(w, tmp_path)
    assert result["duration_seconds"] == 1.875 and result["note_count"] == 2
    assert result["intervals"][0]["bar"] == 2 and result["intervals"][0]["beat"] == 1.25
    assert result["intervals"][0]["notes"] == ["C5", "C#5"]
    assert result["rests"][0]["beat"] == 2
    assert Path(result["image"]).read_bytes().startswith(b"\x89PNG")
    p = bars.Preview(template=src, revision=result["revision"], bar=2, bars=1, engine="native")
    path, _ = bars._native_slice(bars.Timeline(p), tmp_path)
    assert bars.Timeline(bars.Window(template=str(path), bars=1)).notes == bars.Timeline(w).notes


def test_versions_compare_restore_tamper(song):
    src = waltz(song)
    original = Path(src).read_bytes()
    revision = ed.revision(original)

    def version(**kw):
        return versions.versions(versions.Version(**kw))

    uid = version(action="save", song="Song", title="First take", template=src, revision=revision)[
        "checkpoint"
    ]
    assert version(action="list", song="Song")["items"][0]["checkpoint"] == uid
    edit = ed.edit(
        ed.Edit(template=src, revision=revision, meter="6/8", notes=[dict(index=0, pitch=62)]),
        fp.new_folder("edited"),
    )
    delta = version(
        action="compare", checkpoint=uid, template=edit["project"], revision=edit["revision"]
    )
    assert delta["meter"] == ["3/4", "6/8"] and delta["notes"] == {"removed": 1, "added": 1}
    recovered = version(action="restore", checkpoint=uid)
    assert recovered["project"] != src and Path(recovered["project"]).read_bytes() == original
    (versions.root() / uid / "snapshot.flp").write_bytes(b"invalid")
    with pytest.raises(ValueError, match="modified"):
        version(action="restore", checkpoint=uid)
    assert Path(src).read_bytes() == original


def test_reject_mixed_meter_and_stale_preview(song):
    src = waltz(song)
    with pytest.raises(ValueError, match="Stale"):
        bars.Timeline(bars.Preview(template=src, engine="native", revision="0" * 64))
    h, rows = fp.events(Path(src))
    rows.extend([(148, (0x8000000 + 96).to_bytes(4, "little")), (33, bytes([3])), (34, bytes([4]))])
    fp.save(Path(src), h, rows)
    with pytest.raises(ValueError, match="markers"):
        bars.Timeline(bars.Window(template=src))


def test_reference_and_frame_rounding(tmp_path):
    stream = pytest.importorskip("pedalboard.io").AudioFile
    path = str(tmp_path / "mix.wav")
    sr = 44100
    x = np.sin(np.arange(3 * sr) * np.pi * 2 * 440 / sr).astype(np.float32) * 0.5
    x[sr : 2 * sr] = 0
    with stream(path, "w", sr, 1, bit_depth=24) as f:
        f.write(x[None, :])
    w = charts.Review(wav=path, reference=path, bpm=120, meter="3/4", bars=2)
    report = charts.review(w, tmp_path)
    assert report["audio"]["quiet"] == [dict(bar=1, beat=3, seconds=1)]
    assert report["audio"]["mix_minus_reference"]["rms_dbfs"] == 0
    t = bars.Timeline(bars.Window(wav=path, meter="3/4", bpm=96, bars=1))
    t2 = bars.Timeline(bars.Window(wav=path, meter="3/4", bpm=96, bar=2, bars=1))
    assert t.frames(sr) + t2.frames(sr) == round(3.75 * sr)
    with pytest.raises(ValueError, match="cover"):
        t2.samples()


@pytest.mark.asyncio
async def test_compact_profile(monkeypatch):
    monkeypatch.setenv("FLSTUDIO_MCP_PROFILE", "compact")
    async with Client(build_server()) as c:
        assert {t.name for t in await c.list_tools()} == COMPACT and len(COMPACT) == 15
        assert "fl_ost_loop" in COMPACT and "fl_ost_bounce" not in COMPACT
        assert (await c.call_tool("fl_ost_status", {})).data["profile"] == "compact"
        data = (
            await c.call_tool("fl_ost_instruments", dict(source="catalog", query="guitar"))
        ).data
        assert data["total"] == 2 and all(i["evidence"] == "catalog only" for i in data["items"])
