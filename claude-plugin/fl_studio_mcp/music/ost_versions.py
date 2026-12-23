"""Named FLP checkpoints. Content IDs verify file integrity, names never form paths."""

from __future__ import annotations

import json
import os
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from . import ost_project as fp
from . import studio_edit as ed
from .ost_project import Spec


class Version(Spec):
    action: Literal["save", "list", "restore", "compare"]
    title: str | None = Field(
        None, pattern=r"^[^\x00-\x1f]{1,72}$", description="Checkpoint title for save"
    )
    song: str | None = Field(
        None, pattern=r"^[^\x00-\x1f]{1,72}$", description="Stable song label for save or list"
    )
    template: str | None = None
    revision: str | None = Field(None, pattern="^[0-9a-f]{64}$")
    checkpoint: str | None = Field(None, pattern="^[0-9a-f]{32}$")
    other: str | None = Field(
        None,
        pattern="^[0-9a-f]{32}$",
        description="Second checkpoint for compare. Use instead of template + revision.",
    )
    offset: int = Field(0, ge=0)
    limit: int = Field(10, ge=1, le=50)

    @model_validator(mode="after")
    def check(self):
        supplied = {
            k
            for k, v in self.model_dump().items()
            if v is not None and k not in ("action", "offset", "limit")
        }
        expected = {
            "save": {"song", "title", "template", "revision"},
            "list": {"song"} if self.song else set(),
            "restore": {"checkpoint"},
            "compare": {"checkpoint", "other"}
            if self.other
            else {"checkpoint", "template", "revision"},
        }[self.action]
        if supplied != expected:
            raise ValueError(f"{self.action} needs exactly {sorted(expected)}")
        return self


def root():
    return (
        Path(os.environ.get("FLSTUDIO_MCP_OUTPUT", Path.home() / ".flstudio-mcp" / "ost")).resolve()
        / "checkpoints"
    )


def _load(uid):
    directory = root() / uid
    if directory.resolve() != directory:
        raise ValueError("Invalid checkpoint location.")
    metadata = json.loads((directory / "info.json").read_text(encoding="utf-8"))
    if metadata["checkpoint"] != uid:
        raise ValueError("Checkpoint ID mismatch.")
    return directory / "snapshot.flp", metadata


def _verified(path, revision):
    if path.stat().st_size > 256 * 1024 * 1024:
        raise ValueError("Project exceeds 256 MiB.")
    data = path.read_bytes()
    if ed.revision(data) != revision:
        raise ValueError("Stale revision or modified checkpoint.")
    return data


def _diff(left, right):
    a, b = left[0], right[0]

    def changes(x, y):
        removed = Counter(x) - Counter(y)
        added = Counter(y) - Counter(x)
        return {"removed": sum(removed.values()), "added": sum(added.values())}

    def records(items):
        return [tuple(vars(i).items()) for i in items]

    def blocks(snapshot, tags):
        return [b for tag, b in snapshot[3] if tag in tags]

    def ids(snapshot):
        return {
            i: ed.revision(b"".join(fp.engine().codec.frame_event(*x) for x in snapshot[3][lo:hi]))
            for i, (lo, hi) in ed._rack(snapshot[3]).items()
        }

    ca, cb = ids(left), ids(right)
    changed = [i for i in sorted(ca.keys() | cb.keys()) if ca.get(i) != cb.get(i)]
    return dict(
        identical=left[1] == right[1],
        bpm=[a.tempo, b.tempo],
        meter=[fp.signature(s[3])["meter"] for s in (left, right)],
        notes=changes(blocks_notes(left), blocks_notes(right)),
        clips=changes(records(a.playlist), records(b.playlist)),
        changed_channel_count=len(changed),
        changed_channels=changed[:24],
        mixer_changed=blocks(left, {225}) != blocks(right, {225}),
        effects=changes(
            [(x.insert, x.slot, ed._fx_name(x)) for x in a.mixer],
            [(x.insert, x.slot, ed._fx_name(x)) for x in b.mixer],
        ),
        scope="Selected fields. Replacements count as removals and additions. No external assets.",
    )


def blocks_notes(snapshot):
    rows = snapshot[3]
    pattern = None
    out = []
    for tag, data in rows:
        if tag == 65:
            pattern = data
        elif tag == 224:
            out.extend((pattern, data[i : i + 24]) for i in range(0, len(data), 24))
    return out


def versions(plan):
    if plan.action == "list":
        result = []
        errors = 0
        for path in root().glob("*/info.json"):
            try:
                _, meta = _load(path.parent.name)
                if plan.song is None or meta["song"] == plan.song:
                    result.append(meta)
            except (OSError, ValueError, KeyError, TypeError):
                errors += 1
        result.sort(key=lambda m: m["created"], reverse=True)
        end = plan.offset + plan.limit
        return dict(
            ok=True,
            total=len(result),
            unreadable=errors,
            items=result[plan.offset : end],
            next_offset=end if end < len(result) else None,
        )
    if plan.action == "save":
        src = fp.source(plan.template)
        data = _verified(src, plan.revision)
        uid = uuid.uuid4().hex
        dest = root() / uid
        dest.mkdir(parents=True)
        path = dest / "snapshot.flp"
        path.write_bytes(data)
        score = fp.read(path)
        _verified(path, plan.revision)
        meta = dict(
            checkpoint=uid,
            song=plan.song,
            title=plan.title,
            revision=plan.revision,
            created=datetime.now(timezone.utc).isoformat(),
            notes=len(score.notes),
            clips=len(score.playlist),
        )
        tmp = dest / "info.tmp"
        tmp.write_text(json.dumps(meta), encoding="utf-8")
        tmp.rename(dest / "info.json")
        return dict(
            ok=True, **meta, scope="FLP only. External samples and plugins remain dependencies."
        )
    path, meta = _load(plan.checkpoint)
    data = _verified(path, meta["revision"])
    if plan.action == "restore":
        dest = fp.new_folder("restored") / "Restored.flp"
        with dest.open("xb") as out:
            out.write(data)
        _verified(dest, meta["revision"])
        fp.read(dest)
        return dict(ok=True, project=str(dest), **meta)
    if plan.other:
        second, metadata = _load(plan.other)
        rev = metadata["revision"]
    else:
        second, rev = fp.source(plan.template), plan.revision
    left, right = ed._snapshot(path), ed._snapshot(second)
    if left[1] != meta["revision"] or right[1] != rev:
        raise ValueError("Stale revision or modified checkpoint.")
    return dict(ok=True, **_diff(left, right))
