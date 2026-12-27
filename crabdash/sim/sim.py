"""Draws the CrabDash screen on the PC, with the same C code as the display.

    pip install ziglang==0.13.0
    python crabdash/sim/sim.py          -> .sim-output/crabdash/*.png, "PASS" or the faults
    python crabdash/sim/sim.py "CD1|...|END"    also draws this line, as line.png

Compiles ClawPal's vendored LVGL 8.4, firmware/src/dash_ui.c and sim_main.c with zig cc.
"""
import concurrent.futures
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "simulator"))
from contact_sheet import read_ppm, write_png  # noqa: E402

DASH = REPO / "crabdash" / "firmware"
LVGL = REPO / "vendor" / "components" / "lvgl__lvgl"
OUT = REPO / ".sim-output" / "crabdash"
CC = [sys.executable, "-m", "ziglang", "cc", "-target", "x86_64-windows-gnu", "-O2"]
FLAGS = ["-std=gnu17", "-w", "-DLV_CONF_INCLUDE_SIMPLE", f"-I{DASH / 'include'}", f"-I{DASH / 'src'}", f"-I{LVGL}"]
OURS = [REPO / "firmware" / "main" / "assets" / "buddy_mascot.c", DASH / "src" / "dash_ui.c", Path(__file__).with_name("sim_main.c")]
HEADERS = [DASH / "include" / "lv_conf.h", DASH / "src" / "dash.h"]


def compile_one(src):
    obj = OUT / "obj" / (str(src.relative_to(REPO)).replace("\\", "_").replace("/", "_") + ".o")
    if not obj.exists() or obj.stat().st_mtime < max(f.stat().st_mtime for f in [src, *HEADERS]):
        subprocess.run([*CC, *FLAGS, "-c", str(src), "-o", str(obj)], check=True)
    return obj


def main():
    (OUT / "obj").mkdir(parents=True, exist_ok=True)
    sources = [*sorted((LVGL / "src").rglob("*.c")), *OURS]
    with concurrent.futures.ThreadPoolExecutor(3) as pool:  # three compilers: they need about 200 MB each
        objects = list(pool.map(compile_one, sources))
    rsp = OUT / "link.rsp"
    rsp.write_text("\n".join(f'"{o.as_posix()}"' for o in objects), encoding="utf-8")
    exe = OUT / "crabdash_sim.exe"
    subprocess.run([*CC, "-o", str(exe), f"@{rsp}"], check=True)
    code = subprocess.run([str(exe), str(OUT), *sys.argv[1:]]).returncode
    for ppm in OUT.glob("*.ppm"):
        write_png(ppm.with_suffix(".png"), *read_ppm(ppm))
        ppm.unlink()
    return code


if __name__ == "__main__":
    sys.exit(main())
