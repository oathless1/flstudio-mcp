"""Aligned note, waveform and spectrum views. Observations only, never auto-correct notes."""

from __future__ import annotations

import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np
from pydantic import Field

from . import ost_audio as audio
from .ost_bars import Timeline, Window

NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
COLORS = ("#5ce2c8", "#f4ae69", "#c099ff", "#81b6ff", "#f993bf", "#d7e66f")


class Review(Window):
    reference: str | None = Field(
        None,
        description="Compare an equal duration starting at reference_seconds.",
    )
    reference_seconds: float = Field(0, ge=0, le=7200)
    channels: list[int] | None = Field(
        None,
        min_length=1,
        max_length=64,
        description="Optional rack IDs to include in note analysis only",
    )
    min_gap_ms: int = Field(300, ge=50, le=5000)
    silence_db: float = Field(-60, ge=-100, le=-25)
    limit: int = Field(6, ge=1, le=32)
    inline: bool = Field(
        False, description="Include a PNG in the MCP response only when requested."
    )


def pitch(k):
    return NAMES[k % 12] + str(k // 12 - 1)


def key_estimate(weights):
    from ..tools.audio import estimate_key

    if np.count_nonzero(weights) < 3 or np.std(weights) < 1e-8:
        return None
    return estimate_key(weights)


def span(t, a, b):
    return {**t.location(a), "seconds": round((b - a) * 60 / t.bpm, 3)}


def note_report(t):
    w = t.w
    weights = np.zeros(12)
    bars = np.zeros((w.bars, 12))
    active = defaultdict(list)
    flags = []
    count = 0
    until = 0
    gaps = []
    for a, b, key, vel, ch in t.notes:
        if (a - until) * 60000 / t.bpm >= w.min_gap_ms:
            gaps.append(span(t, until, a))
        until = max(b, until)
        for i in range(max(0, int(a / t.width)), min(w.bars, int(b / t.width) + 1)):
            dur = min((i + 1) * t.width, b) - max(i * t.width, a)
            if dur > 0:
                bars[i, key % 12] += dur * vel
        weights[key % 12] += (b - a) * vel
        # Retain the longest sounding instance per key. Bound work on dense unisons.
        for other in (key - 13, key - 1, key, key + 1, key + 13):
            if other not in active:
                continue
            end, who = active[other]
            stop = min(end, b)
            if (stop - a) * 60 / t.bpm < 0.05 or (other == key and who != ch):
                continue
            count += 1
            if len(flags) < w.limit:
                flags.append(
                    {
                        **span(t, a, stop),
                        "notes": [pitch(other), pitch(key)],
                        "channels": [who, ch],
                        "interval": {
                            0: "repeated pitch overlap",
                            1: "minor second",
                            13: "minor ninth",
                        }[abs(key - other)],
                    }
                )
        if key not in active or active[key][0] < b:
            active[key] = (b, ch)
    if (t.length - until) * 60000 / t.bpm >= w.min_gap_ms:
        gaps.append(span(t, until, t.length))
    harmony = []
    for row in bars:
        fits = []
        for root in range(12):
            for suffix, third, fifth in (("", 4, 7), ("m", 3, 7), ("dim", 3, 6)):
                tones = row[[root, (root + third) % 12, (root + fifth) % 12]]
                if min(tones) > 0 and tones.sum() >= 0.55 * row.sum():
                    fits.append((tones.sum(), NAMES[root] + suffix))
        harmony.append(max(fits)[1] if fits else "?")
    return dict(
        note_count=len(t.notes),
        key_estimate=key_estimate(weights),
        estimated_triads_by_bar=harmony,
        interval_count=count,
        intervals=flags,
        rest_count=len(gaps),
        rests=gaps[: w.limit],
        note="Bar triads and key are estimates. Overlaps and rests can be intentional.",
    )


def analyze(data, sr, t):
    """Scan for quiet runs in 10 ms blocks. Sample stereo spectral power along the time axis."""
    hop = round(sr * 0.01)
    quiet = []
    peaks = []
    width = 1000
    for i in range(0, data.shape[1], hop * 500):
        chunk = data[:, i : i + hop * 500]
        block = np.pad(chunk, ((0, 0), (0, -chunk.shape[1] % hop))).reshape(len(data), -1, hop)
        quiet.extend(np.sqrt(np.mean(block**2, axis=(0, 2))) <= 10 ** (t.w.silence_db / 20))
    boundaries = np.flatnonzero(np.diff(np.array([False, *quiet, False], dtype=int)))
    gaps = []
    for lo, hi in boundaries.reshape(-1, 2):
        a, b = float(lo * hop / sr), min(t.seconds, float(hi * hop / sr))
        if (b - a) * 1000 + 1e-6 >= t.w.min_gap_ms:
            gaps.append(span(t, a * t.bpm / 60, b * t.bpm / 60))
    size = 4096
    pad = np.pad(data, ((0, 0), (size // 2, size // 2)))
    window = np.hanning(size)
    freq = np.fft.rfftfreq(size, 1 / sr)
    bins = np.clip(np.searchsorted(np.geomspace(32, min(16000, sr / 2), 144), freq), 0, 143)
    spectrum = np.zeros((144, width))
    chroma = np.zeros(12)
    valid = (freq > 50) & (freq < 2400)
    pitch_bins = np.rint(69 + 12 * np.log2(freq[valid] / 440)).astype(int) % 12
    for i in range(width):
        lo = i * data.shape[1] // width
        hi = max(lo + 1, (i + 1) * data.shape[1] // width)
        peaks.append(float(np.max(np.abs(data[:, lo:hi]))))
        mid = (lo + hi) // 2
        power = np.sum(abs(np.fft.rfft(pad[:, mid : mid + size] * window)) ** 2, axis=0)
        np.maximum.at(spectrum[:, i], bins, power)
        chroma += np.bincount(pitch_bins, weights=power[valid], minlength=12)
    db = 10 * np.log10(spectrum / max(1e-12, spectrum.max()) + 1e-12)
    return (
        dict(
            quiet_count=len(gaps),
            quiet=gaps[: t.w.limit],
            threshold_dbfs=t.w.silence_db,
            audio_key_estimate=key_estimate(chroma),
        ),
        peaks,
        np.clip((db + 75) / 75, 0, 1)[::-1],
    )


def metrics(data, rate, folder, label):
    from pedalboard.io import AudioFile

    src = folder / (label + ".wav")
    with AudioFile(str(src), "w", rate, data.shape[0], bit_depth=32) as f:
        f.write(np.ascontiguousarray(data))
    return audio.meters(src)


def review(w, folder):
    from pedalboard.io import AudioFile

    t = Timeline(w)
    report = t.info()
    if w.channels and not w.template:
        raise ValueError("Channel filters apply to saved notes. Provide a template.")
    if w.channels:
        wanted = set(w.channels)
        if not wanted.issubset(c.index for c in t.p.channels):
            raise ValueError("Unknown rack channel.")
        t.notes = [x for x in t.notes if x[4] in wanted]
        t.warnings.append(
            "Channel filter affects notes only. Audio remains the whole supplied mix."
        )
    if w.template:
        report.update(note_report(t))
    peaks = spectrum = None
    if w.reference and not w.wav:
        raise ValueError("A reference comparison needs the actual mix WAV.")
    if w.wav:
        data, sr = t.samples()
        stats, peaks, spectrum = analyze(data, sr, t)
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            now = metrics(data, sr, Path(temp), "mix")
            stats["sample_rate"] = sr
            stats.update(
                {
                    k: now[k]
                    for k in (
                        "integrated_lufs",
                        "true_peak_dbtp",
                        "samples_at_full_scale",
                        "stereo_correlation",
                        "sample_peak_dbfs",
                        "silent",
                    )
                    if k in now
                }
            )
            if w.reference:
                ref = audio.source(w.reference, (".wav", ".flac", ".ogg", ".mp3", ".aif", ".aiff"))
                with AudioFile(str(ref)) as f:
                    start = round(w.reference_seconds * f.samplerate)
                    size = round(t.seconds * f.samplerate)
                    if f.num_channels > 2 or f.samplerate > 96000 or f.frames < start + size:
                        raise ValueError("Need a matching reference duration at up to 96 kHz.")
                    f.seek(start)
                    other = metrics(f.read(size), int(f.samplerate), Path(temp), "reference")
                compare = {
                    "band_difference_points": {
                        k: round(v - other["band_energy_percent"][k], 2)
                        for k, v in now["band_energy_percent"].items()
                    }
                }
                for k in ("integrated_lufs", "true_peak_dbtp", "rms_dbfs"):
                    if now.get(k) is not None and other.get(k) is not None:
                        compare[k] = round(now[k] - other[k], 2)
                stats["mix_minus_reference"] = compare
        report["audio"] = stats
    path = folder / "Review.png"
    draw_view(t, report, peaks, spectrum, path)
    return dict(ok=True, image=str(path), **report)


def draw_view(t, report, peaks, spectrum, dest):
    from PIL import Image, ImageDraw, ImageFont

    has_score = t.w.template is not None
    height = 125 + (330 if has_score else 0) + (360 if peaks else 0)
    img = Image.new("RGB", (1180, height), "#101520")
    d = ImageDraw.Draw(img)
    fonts = {}

    def text(x, y, s, size=14, fill="#dee9fc", anchor="la"):
        if size not in fonts:
            try:
                fonts[size] = ImageFont.truetype("segoeui.ttf", size)
            except OSError:
                fonts[size] = ImageFont.load_default(size)
        d.text((x, y), str(s), font=fonts[size], fill=fill, anchor=anchor)

    x0, x1 = 86, 1142
    width = x1 - x0
    title = "Piano roll" if has_score else "Audio"
    text(32, 16, title + "   /   Bars " + str(t.w.bar) + "–" + str(report["last_bar"]), 26)
    text(
        1140,
        21,
        f"{t.bpm:g} BPM     •     {t.meter}     •     {t.seconds:.2f} s",
        18,
        "#8addd1",
        "ra",
    )

    def xpos(q):
        return x0 + round(q / t.length * width)

    def grid(y, h, labels):
        for i in range(t.w.bars):
            x = xpos(i * t.width)
            d.line((x, y, x, y + h), fill="#364658")
            if labels and i % max(1, (t.w.bars + 23) // 24) == 0:
                text(x + 3, y - 24, t.w.bar + i, 14, "#b7c7df")
            if t.w.bars * t.num <= 64:
                for j in range(1, t.num):
                    xx = xpos(i * t.width + 4 * j / t.den)
                    d.line((xx, y, xx, y + h), fill="#202c3d")

    y = 96
    if has_score:
        low = max(0, min((n[2] for n in t.notes), default=48) - 3)
        high = min(127, max((n[2] for n in t.notes), default=72) + 3)
        step = 255 / (high - low + 1)

        def ypos(key):
            return round(y + (high - key + 0.5) * step)

        d.rectangle((x0, y, x1, y + 255), fill="#141c2b")
        for k in range(low, high + 1):
            if k % 12 == 0:
                pos = ypos(k)
                d.line((x0, pos, x1, pos), fill="#293649")
                text(67, pos, pitch(k), 13, "#96a8c4", "rm")
        grid(y, 255, True)
        channels = sorted({n[4] for n in t.notes})
        colors = {ch: COLORS[i % len(COLORS)] for i, ch in enumerate(channels)}
        for a, b, k, _, ch in t.notes:
            half = max(1, int(min(step, 14) * 0.38))
            top = ypos(k)
            d.rounded_rectangle(
                (xpos(a), top - half, max(xpos(a) + 1, xpos(b) - 1), top + half),
                radius=1,
                fill=colors[ch],
            )
        for flag in report["intervals"]:
            q = (flag["bar"] - t.w.bar) * t.width + (flag["beat"] - 1) * 4 / t.den
            x = xpos(q)
            d.polygon([(x - 4, y + 2), (x + 4, y + 2), (x, y + 9)], fill="#ff7e87")
        for i, ch in enumerate(channels[:6]):
            text(x0 + 95 * i, y + 265, "●  Ch " + str(ch), 14, colors[ch])
        estimate = report.get("key_estimate") or {}
        text(
            x1,
            y + 265,
            f"{len(t.notes)} notes    /    Estimated key  {estimate.get('key', '—')}",
            14,
            "#bed2ea",
            "ra",
        )
        if report["interval_count"]:
            text(
                x0,
                y + 289,
                "Red markers show close intervals or overlapping pitches",
                13,
                "#ff9fa6",
            )
        y += 330
    if peaks:
        text(31, y - 27, "WAVE", 12, "#a2b7d3")
        d.rectangle((x0, y, x1, y + 104), fill="#141c2b")
        grid(y, 104, True)
        for gap in report["audio"]["quiet"]:
            q = (gap["bar"] - t.w.bar) * t.width + (gap["beat"] - 1) * 4 / t.den
            d.rectangle(
                (xpos(q), y, xpos(q + gap["seconds"] * t.bpm / 60), y + 104), fill="#433044"
            )
        maximum = max(1e-8, max(peaks))
        for i in range(width):
            amp = round(peaks[i * len(peaks) // width] / maximum * 48)
            d.line((x0 + i, y + 52 - amp, x0 + i, y + 52 + amp), fill="#73cfed")
        y += 157
        text(32, y - 29, "FREQUENCY    /    Relative energy", 14, "#bed2ea")
        text(x1, y - 29, "Waveform scaled to window peak", 13, "#96a8c4", "ra")
        palette = np.array(
            [
                [14, 18, 32],
                [32, 34, 67],
                [70, 61, 130],
                [164, 87, 153],
                [249, 151, 100],
                [255, 241, 169],
            ]
        )
        rgb = np.stack(
            [np.interp(spectrum, np.linspace(0, 1, len(palette)), v) for v in palette.T], axis=-1
        ).astype(np.uint8)
        img.paste(Image.fromarray(rgb).resize((width, 176)), (x0, y))
        upper = min(16000, report["audio"]["sample_rate"] / 2)
        for f in (50, 200, 1000, 4000, 12000):
            if f <= upper:
                text(
                    72,
                    y + 176 * (1 - np.log(f / 32) / np.log(upper / 32)),
                    f"{f} Hz",
                    12,
                    "#aac0dc",
                    "rm",
                )
    img.save(dest, compress_level=5)
