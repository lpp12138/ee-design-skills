"""Quantize the synthetic three-tone voltage example as a SigMF ci16_le pair."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import struct


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="New output directory")
    args = parser.parse_args()
    with (Path(__file__).resolve().parents[1]/"assets/iq.csv").open() as stream:
        payload = b"".join(struct.pack("<hh", round(float(row["i_v"])*100000),
                                       round(float(row["q_v"])*100000))
                           for row in csv.DictReader(stream))
    metadata = {"global": {"core:datatype": "ci16_le", "core:sample_rate": 6000000,
                           "core:version": "1.2.0", "core:sha512": hashlib.sha512(payload).hexdigest()},
                "captures": [{"core:sample_start": 0, "core:frequency": 2400000000}],
                "annotations": []}
    try:
        args.folder.mkdir(parents=True, exist_ok=False)
        (args.folder/"tx.sigmf-data").write_bytes(payload)
        (args.folder/"tx.sigmf-meta").write_text(json.dumps(metadata, indent=2)+"\n", encoding="utf-8")
    except OSError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
