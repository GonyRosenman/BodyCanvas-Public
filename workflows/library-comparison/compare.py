#!/usr/bin/env python3
"""Rank local audio using coarse, order-independent descriptors."""

import argparse
import json
import math
import statistics
import subprocess
import sys
from array import array
from pathlib import Path

RATE = 8000
FRAME = RATE // 20
EXTENSIONS = {".wav", ".flac", ".mp3", ".m4a", ".ogg", ".opus", ".aiff"}
FEATURES = ("dynamic_range_db", "median_energy_change_db", "low_energy_fraction",
            "zero_crossing_rate", "active_fraction")
SCALE_FLOORS = (3.0, 1.0, 0.04, 0.01, 0.05)


def describe(path, start, seconds):
    command = [
        "ffmpeg", "-nostdin", "-v", "error", "-threads", "1", "-ss", str(start),
        "-i", str(path.resolve()), "-t", str(seconds), "-vn", "-ac", "1",
        "-ar", str(RATE), "-f", "f32le", "-",
    ]
    result = subprocess.run(command, capture_output=True, check=True, timeout=45)
    samples = array("f")
    samples.frombytes(result.stdout)
    if sys.byteorder != "little":
        samples.byteswap()
    count = len(samples) // FRAME
    if count < 20:
        raise ValueError("need at least one second of audio")
    low = 0.0
    levels, fractions, crossings = [], [], []
    for index in range(count):
        block = samples[index * FRAME:(index + 1) * FRAME]
        total = filtered = 0.0
        changes = 0
        previous = block[0]
        for sample in block:
            low += 0.16 * (sample - low)
            filtered += low * low
            total += sample * sample
            changes += (sample >= 0) != (previous >= 0)
            previous = sample
        levels.append(10 * math.log10(max(total / FRAME, 1e-12)))
        fractions.append(filtered / max(total, 1e-12))
        crossings.append(changes / FRAME)
    peak = max(levels)
    active = [index for index, level in enumerate(levels) if level >= peak - 35]
    if peak < -75 or len(active) < 10:
        raise ValueError("need at least half a second of audible audio")
    ordered = sorted(levels)
    return (
        ordered[min(count - 1, int(count * 0.9))] - ordered[int(count * 0.2)],
        statistics.median(abs(a - b) for a, b in zip(levels, levels[1:])),
        statistics.median(fractions[index] for index in active),
        statistics.median(crossings[index] for index in active),
        len(active) / count,
    )


def metric(reference):
    columns = list(zip(*reference))
    center = [statistics.median(column) for column in columns]
    scale = [
        max(floor, statistics.median(abs(value - middle) for value in column))
        for column, middle, floor in zip(columns, center, SCALE_FLOORS)
    ]
    return center, scale


def distance(left, right, scale):
    return math.sqrt(statistics.mean(((a - b) / s) ** 2 for a, b, s in zip(left, right, scale)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", type=Path)
    parser.add_argument("library", type=Path)
    parser.add_argument("--candidate", type=Path, action="append", default=[])
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--seconds", type=float, default=24)
    parser.add_argument("--top", type=int, default=5)
    args = parser.parse_args()
    if not 0 <= args.start < math.inf or not 1 <= args.seconds <= 120 or args.top < 1:
        parser.error("use a nonnegative start, 1–120 seconds, and a positive gallery size")
    if not args.library.is_dir():
        parser.error("library must be a local directory")
    excluded = {path.resolve() for path in [args.query, *args.candidate]}
    tracks = {}
    errors = []
    for path in sorted(args.library.iterdir()):
        if not path.is_file() or path.suffix.lower() not in EXTENSIONS or path.resolve() in excluded:
            continue
        try:
            tracks[path] = describe(path, args.start, args.seconds)
        except (OSError, ValueError, subprocess.SubprocessError):
            errors.append(path.name)
    if not tracks:
        parser.error("no usable reference clips")
    _, scale = metric(list(tracks.values()))
    query = describe(args.query, args.start, args.seconds)
    ranked = sorted(tracks, key=lambda p: (distance(query, tracks[p], scale), p.name))
    gallery = ranked[:args.top]
    center, _ = metric([tracks[path] for path in gallery])
    output = {
        "window": {"start": args.start, "seconds": args.seconds},
        "features": FEATURES,
        "reference_count": len(tracks),
        "skipped": errors,
        "gallery": [{"file": path.name, "query_distance": distance(query, tracks[path], scale)}
                    for path in gallery],
        "baseline_gallery_distance": distance(query, center, scale),
        "candidates": [
            {"file": path.name, "gallery_distance": distance(describe(path, args.start, args.seconds), center, scale)}
            for path in args.candidate
        ],
    }
    print(json.dumps(output, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
