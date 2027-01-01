"""Passive 7-bit I2C capture decoding, NXP UM10204 sections 3.1.4–6 and 3.1.10."""


class Decoder:
    def __init__(self):
        self.report = dict(transactions=[], aligned_count=0, interruptions=0, address_nacks=0,
                           write_nacks=0, read_nacks=0, reads_without_final_nack=0, issues=[])
        self.reset()

    def reset(self):
        self.parts = []
        self.words = []
        self.bits = []
        self.pending = None
        self.start = self.high = None

    def interrupt(self, reason="sampling_gap", t=None):
        self.report["interruptions"] += 1
        if len(self.report["issues"]) < 32:
            self.report["issues"].append(dict(reason=reason, at_s=t, start_s=self.start,
                                              words=len(self.words), bits=len(self.bits)))
        self.reset()

    def close(self, t, stop):
        if self.bits or not self.words:
            self.interrupt("partial_byte" if self.bits else "missing_address", t)
            return
        header, *data = self.words
        address, read = divmod(header["value"], 2)
        if not 8 <= address <= 0x77:
            self.interrupt("reserved_or_extended_address", t)
            return
        part = dict(start_s=self.start, end_s=t, address=address, direction="read" if read else "write",
                    address_ack=header["ack"], address_ack_s=header["ack_s"], data=data)
        if (not header["ack"] and data) or any(not x["ack"] for x in data[:-1]):
            self.interrupt("data_after_nack", t)
            return
        self.parts.append(part)
        self.words = []
        if stop:
            self.report["transactions"].append(dict(start_s=self.parts[0]["start_s"], stop_s=t,
                                                     segments=self.parts))
            if not self.report["interruptions"]:
                self.report["aligned_count"] += 1
            for segment in self.parts:
                if segment["direction"] == "read" and segment["address_ack"]:
                    if not segment["data"] or segment["data"][-1]["ack"]:
                        self.report["reads_without_final_nack"] += 1
                self.report["address_nacks"] += int(not segment["address_ack"])
                self.report[segment["direction"]+"_nacks"] += sum(not x["ack"] for x in segment["data"])
            self.parts = []
        self.start = None

    def bit(self):
        value, t = self.pending
        self.pending = None
        if len(self.bits) == 8:
            self.words.append(dict(value=sum(b << (7-i) for i, (b, _) in enumerate(self.bits)),
                                   at_s=self.bits[0][1], ack=not value, ack_s=t))
            self.bits = []
        else:
            self.bits.append((value, t))

    def sample(self, t, scl, sda):
        if scl.invalid or sda.invalid:
            self.interrupt("unresolved_edge", t)
            return
        if scl.event and scl.event[0]:
            self.high = scl.event[2]
            if self.start is not None:
                if sda.start is not None or not sda.side or (sda.event and sda.event[2] > self.high):
                    self.interrupt("ambiguous_data", t)
                    return
                self.pending = (int(sda.side == "high"), self.high)
        elif self.high is None and scl.side == "high" and scl.start is None:
            self.high = t

        # Hold a provisional bit until the falling clock. A control condition
        # instead of that fall must not introduce a phantom first data bit.
        if sda.event and self.high is not None:
            rising, start, end = sda.event
            fall = scl.event[1] if scl.event and not scl.event[0] else scl.start
            if start >= self.high and (fall is None or end <= fall):
                self.pending = None
                if self.start is not None:
                    self.close(end, rising)
                elif rising:
                    self.interrupt("stop_without_start", t)
                if not rising:
                    self.start = end
            elif start < self.high < end or (fall is not None and start < fall < end):
                self.interrupt("ambiguous_control", t)
                return

        if scl.event and not scl.event[0]:
            if sda.start is not None and sda.start < scl.event[1]:
                self.interrupt("ambiguous_control", t)
                return
            if self.pending is not None:
                self.bit()
            elif self.start is None:
                self.interrupt("unframed_clock", t)
            self.high = None

    def finish(self):
        if self.start is not None:
            self.interrupt("missing_stop")
        self.report["transaction_count"] = len(self.report["transactions"])
        self.report["status"] = ("within" if self.report["transactions"] and
                                 not self.report["interruptions"] else "unconfirmed")
        return self.report
