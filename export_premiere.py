"""Turn events JSON into a Premiere-importable FCP7 XML sequence with markers (+ CSV).

Toggles:
  --no-kills / --no-deaths / --no-assists   leave that type out
  --pre S --post S        marker spans S seconds before/after the event (default 3 / 1)
  --merge S               events closer than S seconds share one marker (default 0 = off)
"""
import argparse, json, os, subprocess, urllib.parse
from xml.sax.saxutils import escape

def probe(path):
    o = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=r_frame_rate,width,height:format=duration", "-of", "json", path])
    j = json.loads(o); s = j["streams"][0]; n, d = map(int, s["r_frame_rate"].split("/"))
    return n / d, float(j["format"]["duration"]), s["width"], s["height"]

def label(group):
    from collections import Counter
    c = Counter(e["type"] for e in group)
    parts = []
    k = c.get("kill", 0)
    if k: parts.append({1: "Kill", 2: "Double kill", 3: "Triple kill"}.get(k, f"{k}x Kill"))
    for t, word in (("assist", "Assist"), ("death", "Death")):
        if c.get(t): parts.append(word if c[t] == 1 else f"{c[t]}x {word}")
    return " + ".join(parts)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("events"); ap.add_argument("video"); ap.add_argument("out_xml")
    ap.add_argument("--no-kills", action="store_true"); ap.add_argument("--no-deaths", action="store_true")
    ap.add_argument("--no-assists", action="store_true")
    ap.add_argument("--pre", type=float, default=3); ap.add_argument("--post", type=float, default=1)
    ap.add_argument("--merge", type=float, default=0)
    a = ap.parse_args()
    keep = {"kill": not a.no_kills, "death": not a.no_deaths, "assist": not a.no_assists}
    ev = [e for e in json.load(open(a.events))["events"] if keep[e["type"]]]
    groups = []
    for e in ev:
        if groups and a.merge and e["t"] - groups[-1][-1]["t"] <= a.merge and e["game"] == groups[-1][-1]["game"]:
            groups[-1].append(e)
        else:
            groups.append([e])
    fps, dur, w, h = probe(a.video)
    tb = round(fps); ntsc = "TRUE" if abs(fps - tb) > 0.01 else "FALSE"
    total = int(dur * fps)
    name = os.path.splitext(os.path.basename(a.video))[0]
    url = "file://localhost/" + urllib.parse.quote(os.path.abspath(a.video).replace("\\", "/"))
    rate = f"<rate><timebase>{tb}</timebase><ntsc>{ntsc}</ntsc></rate>"
    markers, rows = [], ["time_s,timecode,game,game_clock,label,kda"]
    for g in groups:
        t0, t1 = g[0]["t"], g[-1]["t"]
        fin = max(0, int((t0 - a.pre) * fps)); fout = min(total, int((t1 + a.post) * fps))
        lab = label(g); kda = "/".join(map(str, g[-1]["kda"]))
        clk = g[0].get("clock"); clks = f"{clk // 60:02d}:{clk % 60:02d}" if clk is not None else "?"
        cmt = f"Game {g[0]['game']} | game clock {clks} | KDA {kda}"
        markers.append(f"<marker><name>{escape(lab)}</name><comment>{escape(cmt)}</comment>"
                       f"<in>{fin}</in><out>{fout}</out></marker>")
        hh, mm, ss = int(t0 // 3600), int(t0 % 3600 // 60), t0 % 60
        rows.append(f"{t0},{hh:02d}:{mm:02d}:{ss:05.2f},{g[0]['game']},{clks},{lab},{kda}")
    fileel = (f'<file id="file-1"><name>{escape(name)}</name><pathurl>{url}</pathurl>{rate}'
              f"<duration>{total}</duration><media><video><samplecharacteristics><width>{w}</width>"
              f"<height>{h}</height></samplecharacteristics></video><audio><channelcount>2</channelcount></audio></media></file>")
    def clip(cid, kind, f):
        return (f'<clipitem id="{cid}"><name>{escape(name)}</name><enabled>TRUE</enabled><duration>{total}</duration>'
                f"{rate}<start>0</start><end>{total}</end><in>0</in><out>{total}</out>{f}"
                + (f"<sourcetrack><mediatype>audio</mediatype><trackindex>1</trackindex></sourcetrack>" if kind == "a" else "")
                + "</clipitem>")
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4"><sequence id="seq-1">'
           f"<name>{escape(name)} - League Prep markers</name><duration>{total}</duration>{rate}"
           f"{''.join(markers)}<media><video><format><samplecharacteristics><width>{w}</width><height>{h}</height>"
           f"{rate}</samplecharacteristics></format><track>{clip('v1', 'v', fileel)}</track></video>"
           f"<audio><track>{clip('a1', 'a', '<file id=\"file-1\"/>')}</track></audio></media></sequence></xmeml>\n")
    open(a.out_xml, "w", encoding="utf-8").write(xml)
    open(os.path.splitext(a.out_xml)[0] + ".csv", "w", encoding="utf-8").write("\n".join(rows) + "\n")
    print(f"{len(groups)} markers ({len(ev)} events) -> {a.out_xml}")

if __name__ == "__main__":
    main()
