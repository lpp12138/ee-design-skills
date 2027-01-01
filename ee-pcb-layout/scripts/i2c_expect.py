"""Compare an ordered capture prefix with an explicit 7-bit I2C test plan."""
import json


def byte(value):
    if type(value) is not int or not 0 <= value <= 255:
        raise ValueError("Expected an integer byte in [0, 255]")
    return value


def segment(item):
    if not isinstance(item, dict) or set(item) - {"address", "write", "read", "masks",
                                                   "address_ack", "last_ack"}:
        raise ValueError("Unexpected I2C segment or field")
    if ("write" in item) == ("read" in item):
        raise ValueError("Specify exactly one of write or read")
    address = byte(item["address"])
    if not 8 <= address <= 119:
        raise ValueError("Require ordinary 7-bit addresses from 8 to 119")
    direction = "read" if "read" in item else "write"
    data = item[direction]
    if not isinstance(data, list):
        raise ValueError("Expected a list of data bytes")
    address_ack = item.get("address_ack", True)
    last_ack = item.get("last_ack", direction == "write")
    if type(address_ack) is not bool or type(last_ack) is not bool:
        raise ValueError("ACK expectations must be boolean")
    if (data and not address_ack) or (not data and "last_ack" in item):
        raise ValueError("ACK expectation conflicts with data length")
    masks = item.get("masks", [255]*len(data))
    if not isinstance(masks, list) or len(masks) != len(data):
        raise ValueError("Supply one mask per data byte")
    if direction == "write" and "masks" in item:
        raise ValueError("Only read data may be masked")
    return dict(address=address, direction=direction, address_ack=address_ack,
                data=[dict(value=byte(value) & byte(mask), mask=mask,
                           ack=last_ack if i == len(data)-1 else True)
                      for i, (value, mask) in enumerate(zip(data, masks))])


def load_plan(path):
    def unique(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("Duplicate I2C expectation field")
        return fields

    raw = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(raw, list) or not raw or any(not isinstance(x, list) or not x for x in raw):
        raise ValueError("Expected a nonempty list of nonempty transactions")
    return [[segment(x) for x in transfer] for transfer in raw]


def compare(plan, decoded):
    transfers = decoded["transactions"]
    aligned = decoded["aligned_count"]
    count = min(len(plan), aligned)
    incomplete = bool(decoded["interruptions"] or count < len(plan))
    result = dict(criteria=plan, expected_count=len(plan), compared_count=count,
                  incomplete=incomplete, mismatches=0, issues=[])

    def check(field, expected, actual, when, **location):
        if expected == actual:
            return
        result["mismatches"] += 1
        if len(result["issues"]) < 32:
            result["issues"].append(dict(field=field, expected=expected, actual=actual,
                                         at_s=when, **location))

    for i in range(count):
        expected, actual = plan[i], transfers[i]["segments"]
        check("segments", len(expected), len(actual), transfers[i]["stop_s"], transaction=i+1)
        for j, (want, got) in enumerate(zip(expected, actual), 1):
            loc = dict(transaction=i+1, segment=j)
            for key in ("address", "direction", "address_ack"):
                check(key, want[key], got[key], got["address_ack_s"] if key == "address_ack"
                      else got["start_s"], **loc)
            check("length", len(want["data"]), len(got["data"]), got["end_s"], **loc)
            for k, (ref, obs) in enumerate(zip(want["data"], got["data"]), 1):
                check("value", ref["value"], obs["value"] & ref["mask"], obs["at_s"],
                      byte=k, mask=ref["mask"], raw=obs["value"], **loc)
                check("ack", ref["ack"], obs["ack"], obs["ack_s"], byte=k, **loc)
    if len(transfers) > len(plan):
        check("transactions", len(plan), len(transfers), transfers[len(plan)]["start_s"],
              transaction=len(plan)+1)
    result["status"] = "over" if result["mismatches"] else "unconfirmed" if incomplete else "within"
    return result
