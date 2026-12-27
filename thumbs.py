"""Pictures for a saved build: t/<cut index>.jpg and hero.jpg. Runs after the import, so building never waits for it.

python thumbs.py <build folder>"""
import json, os, sys
from concurrent.futures import ThreadPoolExecutor

from scriptcut import frame, say

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")     # the panel reads UTF-8, whatever Windows is set to
    d = sys.argv[1]
    b = json.load(open(os.path.join(d, "build.json"), encoding="utf-8"))
    os.makedirs(os.path.join(d, "t"), exist_ok=True)
    done = [0]

    def one(i):
        c, dst = b["cuts"][i], os.path.join(d, "t", f"{i}.jpg")
        if not os.path.exists(dst) and os.path.exists(c["file"]):
            frame(c["file"], c["pic"], dst)
        done[0] += 1
        if done[0] % 10 == 0:
            say(f"PICS {done[0]}")

    order = sorted(range(len(b["cuts"])), key=lambda i: b["cuts"][i]["x"])     # the script's own cuts first
    hero = next((c for c in b["cuts"] if not c["x"] and len(c["has"]) and os.path.exists(c["file"])), None)
    if hero and not os.path.exists(os.path.join(d, "hero.jpg")):
        frame(hero["file"], hero["pic"], os.path.join(d, "hero.jpg"), 704, 396)
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(one, order))
    say("RESULT " + d)
