"""Emit a symmetric single-node shunt S2P from the included 50 ohm ngspice bench."""
from pathlib import Path
import subprocess
import tempfile


if __name__ == "__main__":
    deck = Path(__file__).resolve().parents[1]/"assets/shunt.cir"
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["ngspice","-n","-b",deck],cwd=tmp,stdout=subprocess.DEVNULL,check=True)
        lines = (Path(tmp)/"shunt.dat").read_text().splitlines()
    print("! Synthetic 50 ohm symmetric shunt from shunt.cir, 25 pH series lead")
    print("# Hz S RI R 50")
    for line in lines:
        hz,real,imag = map(float,line.split())
        reflection = f"{real-1:.15g} {imag:.15g}"
        transmission = f"{real:.15g} {imag:.15g}"
        print(f"{hz:.15g}",reflection,transmission,transmission,reflection)
