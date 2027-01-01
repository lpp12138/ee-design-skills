"""Read calibrated complex channels from conforming SigMF metadata/data pairs."""
import hashlib
import json
import math
import re

import numpy as np


def index(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(f"Expected nonnegative integer {name}")
    return value


def numeric(value, name):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"Expected finite numeric {name}")
    return value


def datatype(name):
    if name in ("ci8", "cu8"):
        return np.dtype(name[1]+"1")
    match = re.fullmatch(r"c([iu](?:16|32)|f(?:32|64))_(le|be)", name)
    if not match:
        raise ValueError(f"Unsupported complex datatype {name}")
    kind, order = match.groups()
    return np.dtype(("<" if order == "le" else ">")+kind[0]+str(int(kind[1:])//8))


def read(path, config):
    if path.suffix != ".sigmf-meta":
        raise ValueError("Expected a .sigmf-meta file")
    dataset = path.with_suffix(".sigmf-data")
    meta = json.loads(path.read_text(encoding="utf-8-sig"))
    g, segments = meta["global"], meta["captures"]
    if not re.fullmatch(r"1\.\d+\.\d+", g["core:version"]):
        raise ValueError("Expected SigMF 1.x metadata")
    if (g.get("core:metadata_only") or "core:dataset" in g or g.get("core:trailing_bytes", 0)
            or g.get("core:offset", 0) or any(not e.get("optional") for e in g.get("core:extensions", []))):
        raise ValueError("Require a conforming zero-offset pair without mandatory extensions")
    if not isinstance(segments, list) or not segments or any(s.get("core:header_bytes", 0) for s in segments):
        raise ValueError("Require explicit headerless capture segments")
    opts = config["sigmf"]
    fields = {"capture", "channel", "start", "count", "volts_per_unit", "zero_code"}
    if not isinstance(opts, dict) or set(opts)-fields:
        raise ValueError("Check SigMF selection and calibration fields")
    dtype = datatype(g["core:datatype"])
    channels = index(g.get("core:num_channels", 1), "core:num_channels")
    channel = index(opts.get("channel", 0 if channels == 1 else None), "channel")
    segment = index(opts.get("capture", 0 if len(segments) == 1 else None), "capture")
    if channel >= channels or segment >= len(segments):
        raise ValueError("Selected channel or capture does not exist")
    stride = channels*2*dtype.itemsize
    samples, remainder = divmod(dataset.stat().st_size, stride)
    starts = [index(s["core:sample_start"], "core:sample_start") for s in segments]+[samples]
    if remainder or starts[0] != 0 or any(a >= b for a,b in zip(starts, starts[1:])):
        raise ValueError("Check byte alignment, first capture and segment boundaries")
    start = starts[segment]+index(opts.get("start", 0), "start")
    count = index(opts.get("count", starts[segment+1]-start), "count")
    if not count or start+count > starts[segment+1]:
        raise ValueError("Selection is empty or crosses a capture boundary")
    center = numeric(segments[segment]["core:frequency"], "frequency")
    rate = numeric(g["core:sample_rate"], "sample_rate")
    for key, value in (("center_hz", center), ("sample_rate_hz", rate)):
        if key in config and numeric(config[key], key) != value:
            raise ValueError(f"{key} conflicts with SigMF")
    gain = numeric(opts["volts_per_unit"], "volts_per_unit")
    zero = numeric(opts.get("zero_code", None if dtype.kind == "u" else 0), "zero_code")
    if gain <= 0 or (dtype.kind in "iu" and not np.iinfo(dtype).min <= zero <= np.iinfo(dtype).max):
        raise ValueError("Check volts_per_unit and zero_code")
    if "core:sha512" in g:
        digest = hashlib.sha512()
        with dataset.open("rb") as stream:
            for block in iter(lambda: stream.read(1024*1024), b""):
                digest.update(block)
        if digest.hexdigest() != g["core:sha512"].lower():
            raise ValueError("SigMF dataset SHA-512 mismatch")
    raw = np.memmap(dataset, mode="r", dtype=dtype, offset=start*stride, shape=(count, channels, 2))[:,channel,:]
    rails = None
    if dtype.kind in "iu":
        bounds = np.iinfo(dtype)
        rails = int(np.count_nonzero(np.any((raw == bounds.min) | (raw == bounds.max), axis=1)))
    volts = (raw.astype(float)-zero)*gain
    if not np.isfinite(volts).all():
        raise ValueError("Expected finite calibrated I/Q")
    data = volts[:,0]+1j*volts[:,1]
    details = dict(dataset=str(dataset), datatype=g["core:datatype"], channels=channels,
                   channel=channel, capture=segment, segment_start=starts[segment],
                   segment_stop=starts[segment+1], sha512_verified="core:sha512" in g,
                   volts_per_unit=gain, zero_code=zero, rail_samples=rails)
    return data, start, dict(config, center_hz=center, sample_rate_hz=rate), details
