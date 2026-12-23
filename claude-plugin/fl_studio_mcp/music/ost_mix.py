"""Bounded, measured FL Studio mix passes. Only trusted projects, always on copies."""

from __future__ import annotations

import json
import math
import shutil

from pydantic import Field, model_validator

from . import ost_audio as audio
from . import ost_finish as finish
from . import ost_project as fp
from . import studio_edit as ed
from .ost_project import Spec


class Group(ed.Stem):
    relative_db: float = Field(
        0, ge=-24, le=24, description="Target isolated RMS relative to the other groups, in dB"
    )


class Mix(Spec):
    template: str
    revision: str = Field(pattern="^[0-9a-f]{64}$")
    groups: list[Group] = Field(default_factory=list, max_length=8)
    target_lufs: float | None = Field(None, ge=-36, le=-6)
    reference: str | None = Field(
        None, description="Optional local audio file to match integrated loudness"
    )
    ceiling_dbtp: float = Field(-1.5, ge=-12, le=-0.3)
    passes: int = Field(
        3, ge=1, le=5, description="Maximum master fader corrections after group balancing"
    )
    minimum_seconds: float | None = Field(None, gt=0, le=1800)
    timeout: int = Field(180, ge=10, le=1800)
    master: finish.MasterSettings | None = Field(
        None, description="Optionally master the selected WAV after native mixing."
    )
    loop: finish.LoopSettings | None = Field(
        None,
        description="Optionally cut a loop from the selected or mastered WAV. Use the project BPM.",
    )

    @model_validator(mode="after")
    def check(self):
        if self.reference is not None and self.target_lufs is not None:
            raise ValueError("Choose either target_lufs or reference.")
        channels = [i for g in self.groups for i in g.channels]
        if len(self.groups) == 1 or len(channels) != len(set(channels)) or len(channels) > 64:
            raise ValueError(
                "Use 2–8 disjoint groups with at most 64 channels total, or omit groups."
            )
        return self


class Halt(Exception):
    pass


def _rank(m, goal, ceiling):
    # A loud but unsafe mix can never outrank a safe one.
    excess = max(0.0, m["true_peak_dbtp"] - ceiling)
    return (float(excess), float(abs(goal - m["integrated_lufs"])))


def _step(m, goal, ceiling):
    return min(goal - m["integrated_lufs"], ceiling - m["true_peak_dbtp"] - 0.15)


def run(plan, folder, stop, publish):
    """Retain every render. Publish a fresh immutable report between calls to FL."""
    import copy

    report = {
        "job": folder.name,
        "state": "running",
        "folder": str(folder),
        "manifest": str(folder / "results.json"),
        "renders": [],
        "completed": 0,
        "max_renders": 1 + plan.passes + (1 + 2 * len(plan.groups) if plan.groups else 0),
        "settings": plan.model_dump(),
        "ok": False,
    }

    def save(state="running", **details):
        report.update(state=state, **details)
        tmp = folder / "results.tmp"
        tmp.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
        tmp.replace(folder / "results.json")
        publish(copy.deepcopy(report))

    def render(path, label):
        if stop.is_set():
            raise Halt("cancelled")
        save(current=label)
        r = audio.render(str(path), plan.timeout, plan.minimum_seconds)
        report["renders"].append(dict(stage=label, project=str(path), **r))
        report["completed"] += 1
        if not r["ok"]:
            report["error"] = r.get("error", "FL export failed")
            raise Halt("blocked_by_fl" if r.get("pid") else "failed")
        m = r["metrics"]
        if any(m.get(k) is None for k in ("integrated_lufs", "true_peak_dbtp", "rms_dbfs")):
            raise ValueError("Unmeasurable mix or stem. Check signal, duration and FFmpeg.")
        if report.get("baseline"):
            base = report["baseline"]["metrics"]
            if any(m[k] != base[k] for k in ("sample_rate", "frames", "channels")):
                raise ValueError(
                    "Render format or length changed. Check tails and project settings."
                )
        if stop.is_set():
            raise Halt("cancelled")
        return dict(project=str(path), wav=r["wav"], metrics=m)

    def stage(name):
        dest = folder / name
        dest.mkdir()
        return dest

    def balance(path, rev, label):
        stems = ed.stem_projects(str(path), rev, plan.groups, stage(label))
        offsets = {}
        for group, stem in zip(plan.groups, stems, strict=True):
            m = render(stem, label + " " + group.name)["metrics"]
            offsets[group.name] = m["rms_dbfs"] - group.relative_db
        return offsets, round(max(offsets.values()) - min(offsets.values()), 3)

    try:
        save()
        if not shutil.which("ffmpeg"):
            raise ValueError("FFmpeg is required for LUFS and true peak.")
        goal = plan.target_lufs if plan.target_lufs is not None else -18.0
        if plan.reference:
            reference = audio.meters(
                fp.source(plan.reference, (".wav", ".flac", ".ogg", ".mp3", ".aiff", ".aif"))
            )
            goal = reference.get("integrated_lufs")
            if goal is None or not -36 <= goal <= -6:
                raise ValueError("Reference must measure between -36 and -6 LUFS.")
            report["reference_metrics"] = reference
        report["target_lufs"] = goal
        src = fp.source(plan.template)
        if src.stat().st_size > 256 * 1024 * 1024:
            raise ValueError("Project exceeds 256 MiB.")
        path = folder / "Original.flp"
        shutil.copyfile(src, path)
        project, rev, _, rows = ed._snapshot(path)
        if rev != plan.revision:
            raise ValueError("Stale project revision. Read the FLP again.")
        if plan.loop and (not project.tempo or abs(project.tempo - plan.loop.bpm) > 0.001):
            raise ValueError("Use the project BPM for loop export.")
        if not project.playlist or dict(rows).get(9) != bytes([1]):
            raise ValueError("Use a saved song-mode Playlist.")
        links = {target for _, target in ed._links(rows)}
        volume = dict(ed._mixer(rows)).get((ed._mixer_prefix(rows) or 0) << 16 | 0x1FC0)
        if (
            volume is None
            or not 0 < volume <= 12800
            or links.intersection({0x70001FC0, 0x20001FC0})
        ):
            raise ValueError("Need an unautomated master fader above zero and at or below unity.")
        channels = {c.index: c.volume / 12800 for c in project.channels if c.kind in (0, 2)}
        for g in plan.groups:
            for i in g.channels:
                if not 0 < channels.get(i, 0) <= 1 or i << 16 in links:
                    raise ValueError(
                        "Choose playable channels with positive, unautomated rack levels."
                    )
        best = render(path, "original")
        best.update(revision=rev, master_raw=volume)
        report.update(baseline=best, selected=best)
        if plan.groups:
            offsets, gap = balance(path, rev, "initial")
            report["balance"] = {"before_gap_db": gap, "accepted": False, "offsets_db": offsets}
            if gap > 1:
                # Use attenuation only. FL gain curves are nonlinear, so verify by re-rendering.
                changes = []
                for g in plan.groups:
                    drop = min(12.0, offsets[g.name] - min(offsets.values()))
                    if drop > 0.1:
                        for i in g.channels:
                            changes.append(
                                ed.ChannelChange(
                                    channel=i,
                                    volume=max(1 / 12800, channels[i] * 10 ** (-drop / 40)),
                                )
                            )
                adjusted = ed.edit(
                    ed.Edit(template=str(path), revision=rev, channels=changes), stage("balance")
                )
                _, new_gap = balance(adjusted["project"], adjusted["revision"], "checked")
                report["balance"].update(
                    after_gap_db=new_gap,
                    proposed=[x.model_dump(exclude_none=True) for x in changes],
                )
                if new_gap < gap - 0.1:
                    candidate = render(adjusted["project"], "balanced")
                    candidate.update(revision=adjusted["revision"], master_raw=volume)
                    if (
                        _rank(candidate["metrics"], goal, plan.ceiling_dbtp)[0]
                        <= _rank(best["metrics"], goal, plan.ceiling_dbtp)[0]
                    ):
                        best = candidate
                        report["balance"]["accepted"] = True
                        report["selected"] = best
        current = best
        used = {volume}
        slope = 50.0
        reason = "pass_limit"
        for n in range(plan.passes):
            m = current["metrics"]
            delta = _step(m, goal, plan.ceiling_dbtp)
            if abs(goal - m["integrated_lufs"]) <= 0.5 and m["true_peak_dbtp"] <= plan.ceiling_dbtp:
                reason = "within_tolerance"
                break
            if abs(delta) < 0.1 and m["true_peak_dbtp"] <= plan.ceiling_dbtp:
                reason = "peak_limit"
                break
            old = current["master_raw"]
            new = max(1, min(12800, round(old * 10 ** (max(-12, min(6, delta)) / slope))))
            if new in used:
                reason = "unity_limit" if new == 12800 else "no_further_progress"
                break
            used.add(new)
            change = ed.MixerChange(insert=0, volume=new / 12800)
            edited = ed.edit(
                ed.Edit(template=current["project"], revision=current["revision"], mixer=[change]),
                stage(f"pass-{n + 1}"),
            )
            step = render(edited["project"], f"master {n + 1}")
            step.update(revision=edited["revision"], master_raw=new)
            measured = (step["metrics"]["integrated_lufs"] - m["integrated_lufs"]) / math.log10(
                new / old
            )
            if 10 <= measured <= 120:
                slope = measured
            current = step
            if _rank(step["metrics"], goal, plan.ceiling_dbtp) < _rank(
                best["metrics"], goal, plan.ceiling_dbtp
            ):
                best = step
                report["selected"] = best
        excess, error = _rank(best["metrics"], goal, plan.ceiling_dbtp)
        hit = not excess and error <= 0.5
        final = best["wav"]
        limit = plan.ceiling_dbtp
        report.update(
            target_met=hit,
            peak_excess_db=round(excess, 2),
            loudness_error_lu=round(error, 2),
            reason="within_tolerance" if hit else reason,
        )
        if not excess and plan.master:
            if stop.is_set():
                raise Halt("cancelled")
            save(current="mastering")
            master = finish.Master(path=final, **plan.master.model_dump())
            report["master"] = finish.master(master, stage("master"))
            if not report["master"]["ok"]:
                raise ValueError("No verified master. Check the selected native WAV.")
            final = report["master"]["wav"]
            limit = master.ceiling_dbtp
        if not excess and plan.loop:
            if stop.is_set():
                raise Halt("cancelled")
            save(current="loop")
            loop = finish.Loop(paths=[final], **plan.loop.model_dump())
            report["loop"] = finish.loop(loop, stage("loop"))
            if not report["loop"]["ok"]:
                raise ValueError("Loop rendered silence.")
            for result in report["loop"]["outputs"]:
                m = result["metrics"]
                if not m["silent"] and (
                    m.get("true_peak_dbtp") is None or m["true_peak_dbtp"] > limit
                ):
                    raise ValueError(
                        "Loop or intro peak unverified or above ceiling. Lower peak_dbfs."
                    )
                if result["kind"] == "loop":
                    final = result["wav"]
        if stop.is_set():
            raise Halt("cancelled")
        save(
            "done" if not excess else "done_with_errors",
            current=None,
            ok=not excess,
            final_wav=final if not excess else None,
            balance_met=(
                report["balance"].get("after_gap_db")
                if report["balance"]["accepted"]
                else report["balance"]["before_gap_db"]
            )
            <= 1
            if plan.groups
            else None,
        )
    except Halt as exc:
        save(str(exc), ok=False)
    except Exception as exc:
        save("failed", error=str(exc), ok=False)
