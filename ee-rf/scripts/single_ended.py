"""Load single-ended Touchstone samples with fixed real references."""
import numpy as np
import skrf


def load_network(path):
    net = skrf.Network(str(path))
    if not len(net.f) or not all(np.isfinite(v).all() for v in (net.s, net.z0, net.f)):
        raise ValueError("Expected finite network data")
    if net.f[0] < 0 or np.any(np.diff(net.f) <= 0):
        raise ValueError("Expected increasing nonnegative frequencies")
    if np.any(net.z0.imag != 0) or np.any(net.z0.real <= 0) or np.any(net.z0 != net.z0[0]):
        raise ValueError("Use fixed positive real reference impedances per port")
    if np.any(net.port_modes != "S"):
        raise ValueError("Use the original single-ended port data")
    return net
