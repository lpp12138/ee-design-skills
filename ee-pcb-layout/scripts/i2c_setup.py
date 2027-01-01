"""Streaming tSU;DAT screening for complete SCL pulses, UM10204 Fig. 38."""


class Setup:
    def __init__(self, mode):
        self.limit = {"standard": 250, "fast": 100, "fast-plus": 50}[mode]
        self.row = dict(limit_ns=self.limit, count=0, stable_pulses=0, stable_min_ns=None,
                        control_candidates=0,
                        interruptions=0, minimum_ns=None, worst=None, status="unconfirmed")
        self.reset()

    def reset(self):
        self.low = self.change = self.rise = None
        self.control = False

    def interrupt(self):
        self.row["interruptions"] += 1
        self.reset()

    def sample(self, t, scl, sda):
        # Edges are reported upon completion, potentially in the same CSV row.
        if scl.invalid or sda.invalid:
            self.interrupt()
            return
        if self.low is None and scl.side == "low" and scl.start is None and sda.side:
            self.low = t
        if scl.event and scl.event[0]:
            self.rise = scl.event[1:]
        if sda.event:
            rising, start, end = sda.event
            if self.rise and start >= self.rise[1]:
                if self.control:
                    self.interrupt()
                    return
                self.control = True
            elif self.low is not None and start >= self.low - 1e-18:
                self.change = (rising, start, end)
            elif self.rise or (self.low is not None and end > self.low):
                self.interrupt()
                return
        if scl.event and not scl.event[0]:
            _, fall_start, fall_end = scl.event
            # A new data edge can begin after SCL reaches 30% in the same
            # sample interval. Compare interpolated crossings, not row indices.
            overlaps = sda.start is not None and sda.start < fall_end - 1e-18
            if self.rise:
                if overlaps or (sda.event and sda.event[2] > fall_start):
                    self.interrupt()
                elif self.control:
                    self.row["control_candidates"] += 1
                elif self.low is None:
                    self.interrupt()
                elif self.change:
                    self.measure()
                elif (self.rise[0] - self.low)*1e9 >= self.limit*(1-1e-12):
                    self.row["stable_pulses"] += 1
                    duration = (self.rise[0] - self.low)*1e9
                    self.row["stable_min_ns"] = min(self.row["stable_min_ns"] or duration, duration)
                else:
                    self.interrupt()
            self.reset()
            if sda.side and not overlaps:
                self.low = fall_end

    def measure(self):
        rising, start, end = self.change
        ns = (self.rise[0] - end)*1e9
        if abs(ns - self.limit) <= self.limit*1e-12:
            ns = float(self.limit)
        self.row["count"] += 1
        if self.row["minimum_ns"] is None or ns < self.row["minimum_ns"]:
            self.row.update(minimum_ns=ns, worst=dict(sda_edge="rise" if rising else "fall",
                            sda_start_s=start, valid_s=end, scl_start_s=self.rise[0],
                            margin_ns=ns-self.limit))

    def finish(self):
        if self.rise:
            if self.control:
                self.row["control_candidates"] += 1
            else:
                self.interrupt()
        if self.row["count"]:
            if self.row["minimum_ns"] < self.limit*(1-1e-12):
                self.row["status"] = "over"
            elif not self.row["interruptions"]:
                self.row["status"] = "within"
        return self.row
