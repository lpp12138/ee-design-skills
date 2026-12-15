"""Convert the ngspice CPU and ADC basis sweeps into a synthetic 50 ohm S2P."""
from pathlib import Path
import subprocess
import tempfile


def generate(directory):
    deck = Path(__file__).resolve().parents[1]/"assets/transfer.cir"
    subprocess.run(["ngspice","-n","-b",deck],cwd=directory,stdout=subprocess.DEVNULL,check=True)
    print("! Synthetic ngspice transfer.cir, 1 CPU, 2 ADC. Local return pairs.")
    print("# Hz S RI R 50")
    columns = [(directory/(name+".dat")).read_text().splitlines() for name in ("cpu","adc")]
    for left,right in zip(*columns,strict=True):
        hz,a,b,c,d = map(float,left.split())
        other,e,f,g,h = map(float,right.split())
        if hz!=other:
            raise ValueError("Mismatched frequency samples")
        u,v,w,x = complex(a,b)+50,complex(c,d),complex(e,f),complex(g,h)+50
        # S = I - 2 Z0 (Z + Z0 I)^-1, in Touchstone column order.
        k = 100/(u*x-v*w)
        print(f"{hz:.15g}",*(f"{s.real:.16g} {s.imag:.16g}" for s in (1-k*x,k*v,k*w,1-k*u)))


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        generate(Path(tmp))
