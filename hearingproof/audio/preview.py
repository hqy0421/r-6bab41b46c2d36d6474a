"""Calculate visible waveform envelopes and level summaries from source PCM."""

from math import sqrt
import wave

from ..storage.ledger import RuleError


def sample_value(interleaved, offset, width):
    if width == 1:
        return interleaved[offset] - 128
    return int.from_bytes(interleaved[offset:offset + width], "little", signed=True)


def query_window(recording, query):
    if set(query).difference(("start_ms", "end_ms", "channel", "bins")):
        raise RuleError("Unexpected waveform filter")
    try:
        start = int(query.get("start_ms", "0"))
        end = int(query.get("end_ms", recording.duration))
        bins = int(query.get("bins", "240"))
    except (TypeError, ValueError) as error:
        raise RuleError("Enter integer milliseconds and a whole bin count") from error
    selected = query.get("channel")
    channels = (selected,) if selected else recording.channels
    if not 10 <= bins <= 2000:
        raise RuleError("Choose between 10 and 2000 waveform bins")
    if end - start > 120_000:
        raise RuleError("Limit each waveform view to two minutes")
    for channel in channels:
        recording.span(start, end, channel)
    return channels, start, end, bins


def inspect_window(recording, query):
    channels, start, end, bins = query_window(recording, query)
    width, rate = recording.width, recording.rate
    per_ms = rate // 1000
    first = start * per_ms
    frames = (end - start) * per_ms
    output = {name: [] for name in channels}
    step = width * len(recording.channels)
    scale = 1 << (8 * width - 1)
    selected = {name: width * recording.channels.index(name) for name in channels}
    edges = [i * frames // min(bins, frames) for i in range(min(bins, frames) + 1)]
    with wave.open(str(recording.path), "rb") as stream:
        stream.setpos(first)
        for left, right in zip(edges, edges[1:]):
            data = stream.readframes(right - left)
            count = len(data) // step
            if count != right - left:
                raise RuleError("Recording ended before the requested waveform", 409)
            for name, offset in selected.items():
                values = [sample_value(data, pos, width) for pos in range(offset, len(data), step)]
                clipped = sum(value <= -scale or value >= scale - 1 for value in values)
                output[name].append({
                    "min": round(min(values) / scale, 5),
                    "max": round(max(values) / scale, 5),
                    "rms": round(sqrt(sum(value * value for value in values) / count) / scale, 5),
                    "clipped_frames": clipped,
                })
    return {"start_ms": start, "end_ms": end, "frame_edges": [first + offset for offset in edges],
            "sample_rate": rate, "channels": output}


def channel_levels(recording, query):
    window = inspect_window(recording, {**query, "bins": "100"})
    levels = []
    for channel, rows in window["channels"].items():
        weights = [right - left for left, right in zip(window["frame_edges"], window["frame_edges"][1:])]
        max_amp = max(max(abs(row["min"]), abs(row["max"])) for row in rows)
        rms = sqrt(sum(row["rms"] ** 2 * size for row, size in zip(rows, weights, strict=True)) / sum(weights))
        levels.append({
            "channel": channel,
            "peak": round(max_amp, 5),
            "rms": round(rms, 5),
            "clipped_frames": sum(row["clipped_frames"] for row in rows),
            "quiet_buckets": sum(row["rms"] < 0.01 for row in rows),
            "total_buckets": len(rows),
        })
    return {"start_ms": window["start_ms"], "end_ms": window["end_ms"], "levels": levels}
