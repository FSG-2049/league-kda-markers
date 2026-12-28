"""Builds dist/League-Prep-<version>.zip, the download and update file for a GitHub release (tag v<version>).
The version is ExtensionBundleVersion in panel/CSXS/manifest.xml. Only files that are in git go in."""
import os, re, subprocess, sys, zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ver = re.search(r'ExtensionBundleVersion="([\d.]+)"', open(os.path.join(REPO, "panel/CSXS/manifest.xml"), encoding="utf-8").read()).group(1)
files = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split("\n")
app = [f for f in files if f.startswith("panel/") or ("/" not in f and (f == "LICENSE" or f.endswith((".py", ".npy", ".npz", ".md", ".ps1"))))]
for f in files:
    if f and re.search(rb"[A-Za-z]:[\\/]+Users[\\/]|@gmail\.", open(os.path.join(REPO, f), "rb").read()) and f != "tools/pack.py":
        sys.exit(f"{f} has a personal path or address in it")
INHOUSE = rb"(?i)davinci|\.drt\b|script_parse|voice-?over|google doc|red marker|with a script"      # belongs to a private add-on, not in here
for f in files:
    if f and f != "tools/pack.py" and re.search(INHOUSE, open(os.path.join(REPO, f), "rb").read()):
        sys.exit(f"{f} mentions something from the private add-on")
if any(f.startswith("addon/") for f in files):
    sys.exit("the add-on is in git")
os.makedirs(os.path.join(REPO, "dist"), exist_ok=True)
out = os.path.join(REPO, "dist", f"League-Prep-{ver}.zip")
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for f in app:
        z.write(os.path.join(REPO, f), "app/" + f)
    for f in ("Install.cmd", "Uninstall.cmd"):
        z.write(os.path.join(REPO, "installer", f), f)
print(out, len(app), "files", os.path.getsize(out), "bytes")
