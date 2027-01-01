"""External I2C tHD;DAT at the receiver, UM10204 Rev. 7 Table 11 and Fig. 38."""
import math


class Hold:
    def __init__(self, limit):
        if not math.isfinite(limit) or limit < 0:
            raise ValueError("--data-hold-ns requires a finite nonnegative minimum")
        self.row = dict(limit_ns=limit, count=0, minimum_ns=None, worst=None,
                        stable_intervals=0, interruptions=0, status="unconfirmed")
        self.reset()

    def reset(self):
        self.fall = self.early = None
        self.measured = False

    def interrupt(self):
        self.row["interruptions"] += 1
        self.reset()

    def measure(self, edge):
        rising, start, end = edge
        if start < self.fall[0]:
            # SDA was already changing on the high plateau, possibly START/STOP.
            self.interrupt()
            return
        if self.measured:
            self.interrupt()
            return
        self.measured = True
        self.row["count"] += 1
        ns = (start-self.fall[1])*1e9
        limit = self.row["limit_ns"]
        if math.isclose(ns, limit, rel_tol=1e-12, abs_tol=1e-9):
            ns = limit
        if self.row["minimum_ns"] is None or ns < self.row["minimum_ns"]:
            self.row.update(minimum_ns=ns, worst=dict(scl_low_s=self.fall[1],
                            sda_start_s=start, sda_valid_s=end,
                            sda_edge="rise" if rising else "fall", margin_ns=ns-limit))

    def sample(self, t, scl, sda):
        if scl.invalid or sda.invalid:
            self.interrupt()
            return
        if scl.event and not scl.event[0]:
            self.fall = scl.event[1:]
            self.measured = False
            if self.early:
                self.measure(self.early)
                self.early = None

        if sda.event:
            if self.fall:
                self.measure(sda.event)
            elif scl.side == "high" and scl.start is not None:
                # A fast SDA edge can finish before SCL reaches 30%.
                if self.early is None:
                    self.early = sda.event
                else:
                    self.row["interruptions"] += 1

        if scl.event and scl.event[0]:
            if self.fall and not self.measured:
                duration = (scl.event[1]-self.fall[1])*1e9
                if sda.start is not None or duration < self.row["limit_ns"]*(1-1e-12):
                    self.interrupt()
                else:
                    self.row["stable_intervals"] += 1
            self.reset()

    def finish(self):
        if self.early or (self.fall and not self.measured):
            self.interrupt()
        if self.row["count"]:
            if self.row["minimum_ns"] < self.row["limit_ns"]:
                self.row["status"] = "over"
            elif not self.row["interruptions"]:
                self.row["status"] = "within"
        return self.row
