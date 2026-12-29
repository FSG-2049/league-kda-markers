"""Rebuilds abilities.npz: every champion's Q W E R icons and portrait, from Riot's Data Dragon.
Run it when a new champion is out:  python tools/make_abilities.py [folder to keep the downloads in]
The two shapes used to find the ability bar on screen (coin, bar) and the digits (dig, dlab) are carried over from the file that is there."""
import json, os, sys, tempfile, urllib.request
import cv2, numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
import abilities  # noqa: E402

DD = "https://ddragon.leagueoflegends.com"
keep = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
os.makedirs(keep, exist_ok=True)


def get(url, name):
    p = os.path.join(keep, name)
    if not os.path.exists(p):
        with urllib.request.urlopen(url, timeout=60) as r, open(p, "wb") as f:
            f.write(r.read())
    return p


ver = json.load(urllib.request.urlopen(DD + "/api/versions.json", timeout=60))[0]
data = json.load(open(get(f"{DD}/cdn/{ver}/data/en_US/championFull.json", f"full-{ver}.json"), encoding="utf8"))["data"]
sheets = {}


def icon(im):
    if im["sprite"] not in sheets:
        sheets[im["sprite"]] = cv2.imread(get(f"{DD}/cdn/{ver}/img/sprite/{im['sprite']}", f"{ver}-{im['sprite']}"))
    return sheets[im["sprite"]][im["y"]:im["y"] + 48, im["x"]:im["x"] + 48]


def jpg(a):
    return cv2.imencode(".jpg", a, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()


ids = sorted(data)
blobs = [jpg(icon(data[c]["image"])) for c in ids] + [jpg(icon(s["image"])) for c in ids for s in data[c]["spells"][:4]]
vec = np.array([[abilities.icon_vec(cv2.resize(icon(s["image"]), (40, 40), interpolation=cv2.INTER_AREA)) for s in data[c]["spells"][:4]] for c in ids])
path = os.path.join(REPO, "abilities.npz")
old = np.load(path)
np.savez_compressed(path, coin=old["coin"], bar=old["bar"], dig=old["dig"], dlab=old["dlab"], ids=np.array(ids), names=np.array([data[c]["name"] for c in ids]),
                    vec=vec.astype(np.float16), jpg=np.frombuffer(b"".join(blobs), np.uint8), ends=np.cumsum([len(b) for b in blobs]), version=np.array(ver))
print(ver, len(ids), "champions", os.path.getsize(path), "bytes")
