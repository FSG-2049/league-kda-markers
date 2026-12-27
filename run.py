"""One command: VOD -> events (fast two-pass scan) -> Premiere XML + CSV.
python run.py "path/to/VOD.mp4" [--no-kills --no-deaths --no-assists --pre S --post S --merge S]"""
import os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
video, extra = sys.argv[1], sys.argv[2:]
name = os.path.splitext(os.path.basename(video))[0]
os.makedirs(os.path.join(here, "out"), exist_ok=True)
out = subprocess.run([sys.executable, "-u", os.path.join(here, "scan.py"), video], cwd=here,
                     capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
res = [l[7:] for l in out.splitlines() if l.startswith("RESULT ")]
if not res:
    sys.exit("scan failed:\n" + out)
subprocess.check_call([sys.executable, os.path.join(here, "export_premiere.py"), res[0], video,
                       os.path.join(here, "out", name + "_KDA.xml")] + (extra or ["--merge", "4"]), cwd=here)
