"""Curated studio profiles. Pure data and matching, independent of the PC and FL."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    name: str
    role: str
    hints: str  # search terms, never hardcoded parameter IDs or values
    instrument: bool = False
    aliases: tuple[str, ...] = ()
    mono: bool = False

    def describe(self):
        return {
            "name": self.name,
            "role": self.role,
            "kind": "instrument" if self.instrument else "effect",
            "mono_variant": self.mono,
            "search_terms": self.hints.split(),
        }


def fab(name, role, hints, *, synth=False, mono=False):
    return Profile("FabFilter " + name, role, hints, synth, (name,), mono)


PROFILES = (
    fab("Pro-Q 4", "equalizer", "frequency gain Q enabled"),
    fab("Pro-C 3", "compressor", "threshold ratio attack release", mono=True),
    fab("Pro-DS", "de-esser", "threshold range", mono=True),
    fab("Pro-G", "gate", "threshold range attack release", mono=True),
    fab("Pro-L 2", "limiter", "gain output ceiling"),
    fab("Pro-MB", "multiband", "threshold range attack", mono=True),
    fab("Pro-R 2", "reverb", "space decay brightness mix"),
    fab("Saturn 2", "saturation", "drive feedback mix"),
    fab("Timeless 3", "delay", "time feedback mix"),
    fab("Volcano 3", "filter", "frequency peak mix"),
    fab("Simplon", "filter", "frequency peak"),
    fab("Micro", "filter", "frequency peak", mono=True),
    fab("One", "synth", "cutoff resonance attack release", synth=True),
    fab("Twin 3", "synth", "osc filter cutoff attack release", synth=True),
    Profile("Ample Metal Hellrazer", "guitar", "volume tone mute", True, ("AMH",)),
    Profile("Ample Metal R", "guitar", "volume tone mute", True, ("AMR",)),
    Profile(
        "Archetype Gojira",
        "amp",
        "gain bass mid treble presence gate",
        aliases=("Neural DSP Archetype Gojira",),
    ),
    Profile(
        "Superior Drummer 3",
        "drums",
        "volume room overhead",
        True,
        ("Toontrack Superior Drummer 3", "SD3"),
    ),
    Profile(
        "SRX ORCHESTRA",
        "orchestra",
        "volume cutoff release reverb",
        True,
        ("Roland Cloud SRX ORCHESTRA",),
    ),
    Profile(
        "ValhallaVintageVerb",
        "reverb",
        "mix decay predelay color",
        aliases=("Valhalla DSP ValhallaVintageVerb",),
    ),
    Profile("Wave Traveller", "sampler", "volume pitch", True),
    Profile("ZGameEditor Visualizer", "visualizer", "opacity"),
    Profile("FL Studio VSTi", "host", "volume", True),
    Profile("FL Studio VSTi (multi)", "host", "volume", True),
)


def key(name):
    """Match whole labels only. Preserve version numbers and the multi-output suffix."""
    name = re.sub(r"(?i)\s*(?:\(vst3?\)|\[vst3?\]|\.vst3|\.dll|\s+vst3?)$", "", name.strip())
    return "".join(c for c in name.casefold() if c.isalnum())


def _index():
    result = {}
    for p in PROFILES:
        for label in (p.name, *p.aliases):
            for suffix in ("", " (Mono)") if p.mono else ("",):
                k = key(label + suffix)
                if result.setdefault(k, p) != p:
                    raise ValueError(f"Catalog alias collision: {label}")
    return result


_INDEX = _index()


def identify(name):
    return _INDEX.get(key(name or ""))


# Suggested signal order. Instruments and mixer effects use separate FL addresses.
CHAINS = {
    "metal_rhythm": ("AMH", "Pro-G", "Archetype Gojira", "Pro-Q 4", "Pro-MB"),
    "metal_lead": ("AMR", "Archetype Gojira", "Pro-Q 4", "Timeless 3", "ValhallaVintageVerb"),
    "drum_bus": ("SD3", "Pro-Q 4", "Pro-C 3", "Saturn 2"),
    "orchestral": ("SRX ORCHESTRA", "Pro-Q 4", "Pro-R 2"),
    "synth": ("Twin 3", "Volcano 3", "Timeless 3", "ValhallaVintageVerb"),
    "vocal": ("Pro-Q 4", "Pro-C 3", "Pro-DS", "Pro-R 2"),
    "bass": ("Pro-Q 4", "Pro-C 3", "Saturn 2"),
    "master": ("Pro-Q 4", "Pro-MB", "Pro-L 2"),
}


def plan(chain, *, track=None, channel=None, slots=(), generator=None):
    """Suggest without FL, or bind each step to exactly matching loaded instances."""
    if chain not in CHAINS:
        return {"ok": False, "available": sorted(CHAINS), "error": "Unknown chain"}
    steps = []
    for label in CHAINS[chain]:
        p = identify(label)
        index = channel if p.instrument else track
        if p.instrument:
            candidates = [{"slot": -1, "name": generator}] if generator else []
        else:
            candidates = slots
        matches = [
            {"track": index, "slot": item["slot"], "plugin": item["name"]}
            for item in candidates
            if identify(item.get("name")) == p
        ]
        if index is None:
            state = "unchecked"
        elif not matches:
            state = "missing"
        elif len(matches) == 1:
            state = "loaded"
        else:
            state = "choose_instance"
        steps.append({**p.describe(), "state": state, "matches": matches})
    effects = [s for s in steps if s["kind"] == "effect"]
    order = [s["matches"][0]["slot"] for s in effects if s["state"] == "loaded"]
    if order != sorted(order):
        order_check = "out_of_order"
    elif len(order) == len(effects):
        order_check = "matches"
    else:
        order_check = "incomplete"
    return {
        "ok": True,
        "chain_type": chain,
        "steps": steps,
        "effect_order": order_check,
        "observed_generator": generator,
        "note": "Suggested order only. Routing is unverified. Load missing plugins in FL. "
        "Inspect each chosen instance before changing it.",
    }
