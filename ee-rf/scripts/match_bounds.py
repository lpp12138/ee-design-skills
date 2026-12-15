"""Map complex load-reflection disks to input return loss and accepted power intervals."""
import math


def modulus(a,b,c,d,center,radius):
    """Extrema of |(c+d*g)/(a+b*g)| on a closed disk without a pole."""
    n,t = c+d*center, a+b*center
    u,v = radius*d, radius*b
    scale = (abs(t)-abs(v))*(abs(t)+abs(v))
    if scale <= 0:
        raise ValueError("Transmission denominator vanishes inside disk")
    offset = abs(n*t.conjugate()-u*v.conjugate())/scale
    size = abs(u*t-n*v)/scale
    return max(0,offset-size),offset+size


def bounds(a,b,c,d,center,radius):
    # For passive loads, h=(conj(b)+conj(a)*g)/(a+b*g) maps the unit disk onto itself.
    # Delivery = (1-|h|^2)/K. If uncertainty reaches the passive boundary, delivery may be 0.
    k = (abs(a)-abs(b))*(abs(a)+abs(b))
    if k<=0:
        raise ValueError("Ill-conditioned power transfer")
    clipped = abs(center)+radius>1
    if abs(a+b*center)<=abs(b)*radius:
        # The pole is outside the passive unit disk. Bound the entire passive disk.
        center,radius = 0j,1.
    lo,hi = modulus(a,b,c,d,center,radius)
    hmin,hmax = modulus(a,b,b.conjugate(),a.conjugate(),center,radius)

    def delivery(x):
        return max(0., min(100.,100*(1-x)*(1+x)/k))

    def loss(x):
        return -20*math.log10(max(1e-15,min(1.,x)))

    return dict(min_rl_db=loss(hi),max_rl_db=loss(lo),
                min_delivered_pct=delivery(hmax),max_delivered_pct=delivery(hmin),
                conservative=clipped)


def samples(report):
    z0 = float(report["z0_ohm"])
    if not math.isfinite(z0) or z0<=0 or not report["points"]:
        raise ValueError("Expected positive reference impedance and feed samples")

    def read(item):
        return complex(item["real"],item["imag"])

    result = []
    for row in report["points"]:
        if not {"gamma","center","radius"} <= row.keys():
            raise ValueError("Incomplete feed inversion at "+str(row["hz"])+" Hz")
        f,g,c,r = float(row["hz"]),read(row["gamma"]),read(row["center"]),float(row["radius"])
        if (not all(map(math.isfinite,(f,abs(g),abs(c),r))) or r<0 or abs(g-c)>r+1e-12
                or (result and f<=result[-1][0])):
            raise ValueError("Expected ordered feed sweep with nominal values inside each disk")
        result.append((f,g,c,r))
    return result,z0
