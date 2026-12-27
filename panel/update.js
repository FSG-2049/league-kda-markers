/* Updates, the same way Work Timer does it: look at this project's GitHub releases when the panel opens, every 6 hours and on
   "Check for updates"; download a newer version quietly; swap it in on "Restart to update", or the next time the panel opens.
   Loaded before main.js, which sets it going with startUpdates(). Only the installed copy updates itself: a git checkout never does. */
var https = require("https"), crypto = require("crypto");
var HOME = "https://github.com/FSG-2049/league-kda-markers", FEED = "https://api.github.com/repos/FSG-2049/league-kda-markers/releases/latest";
var UPD = { state: "idle" };                               // idle | checking | none | downloading | ready | error | source
var VERSION = "", updRoot = "", updDir = "", updTell = function () {}, updBusy = function () { return false; };

function setUpdate(s) { UPD = s; updTell(); }
function newer(a, b) {                                     // "1.10.0" is newer than "1.9.2"
  a = a.split(".").map(Number); b = b.split(".").map(Number);
  for (var i = 0; i < 3; i++) if ((a[i] || 0) !== (b[i] || 0)) return (a[i] || 0) > (b[i] || 0);
  return false;
}
function manifestVersion(root) {
  var m = /ExtensionBundleVersion="(\d+\.\d+\.\d+)"/.exec(fs.readFileSync(path.join(root, "panel", "CSXS", "manifest.xml"), "utf8"));
  return m ? m[1] : "0.0.0";
}
function tree(dir, base) {                                 // every file below dir, as relative paths
  return fs.readdirSync(dir).reduce(function (l, f) {
    var p = path.join(dir, f), r = base ? path.join(base, f) : f;
    return l.concat(fs.lstatSync(p).isDirectory() ? tree(p, r) : [r]);
  }, []);
}
function wipe(dir) {                                       // only ever called on our own _update folder; never follows a link
  if (!fs.existsSync(dir)) return;
  fs.readdirSync(dir).forEach(function (f) { var p = path.join(dir, f), s = fs.lstatSync(p); if (s.isDirectory()) wipe(p); else fs.unlinkSync(p); });
  fs.rmdirSync(dir);
}
function mkdirs(d) { if (!fs.existsSync(d)) { mkdirs(path.dirname(d)); fs.mkdirSync(d); } }
function put(from, to) { mkdirs(path.dirname(to)); fs.writeFileSync(to, fs.readFileSync(from)); }

function fetchUrl(url, onPart, hops) {                     // -> Promise of a Buffer; https only, follows GitHub's redirects
  return new Promise(function (ok, no) {
    if (!/^https:\/\//.test(url)) return no(new Error("not https"));
    var q = https.get(Object.assign(require("url").parse(url), { headers: { "User-Agent": "League-Prep", Accept: "application/vnd.github+json, */*" } }), function (r) {
      if (r.statusCode >= 300 && r.statusCode < 400 && r.headers.location) { r.resume(); return hops > 4 ? no(new Error("too many redirects")) : ok(fetchUrl(r.headers.location, onPart, (hops || 0) + 1)); }
      if (r.statusCode !== 200) { r.resume(); return no(new Error("answer " + r.statusCode)); }
      var parts = [], got = 0, all = +r.headers["content-length"] || 0;
      r.on("data", function (d) { parts.push(d); got += d.length; if (got > 1e8) return q.destroy(new Error("too big")); if (onPart && all) onPart(Math.round(got / all * 100)); });
      r.on("aborted", function () { no(new Error("connection lost")); });
      r.on("end", function () { ok(Buffer.concat(parts)); });
    });
    q.setTimeout(30000, function () { q.destroy(new Error("timed out")); });
    q.on("error", no);
  });
}
function checkUpdates() {
  if (["checking", "downloading", "ready", "source"].indexOf(UPD.state) >= 0) return Promise.resolve();
  setUpdate({ state: "checking" });
  return fetchUrl(FEED).then(function (b) {
    var rel = JSON.parse(b.toString("utf8")), v = String(rel.tag_name || "").replace(/^v/, "");
    if (!/^\d+\.\d+\.\d+$/.test(v)) throw new Error("odd version " + rel.tag_name);
    if (!newer(v, VERSION)) return setUpdate({ state: "none" });
    var a = (rel.assets || []).filter(function (x) { return x.name === "League-Prep-" + v + ".zip"; })[0], sum = a && /^sha256:([0-9a-f]{64})$/.exec(a.digest || "");
    if (!sum) throw new Error("release " + v + " has no checked download");
    setUpdate({ state: "downloading", version: v, percent: 0 });
    return fetchUrl(a.browser_download_url, function (p) { if (p !== UPD.percent) setUpdate({ state: "downloading", version: v, percent: p }); }).then(function (zip) {
      if (crypto.createHash("sha256").update(zip).digest("hex") !== sum[1]) throw new Error("the download doesn't match its checksum");
      return unpack(zip, v);
    }).then(function () { log("update " + v + " is ready"); setUpdate({ state: "ready", version: v }); });
  }).catch(function (e) { log("update: " + e.message); setUpdate({ state: "error" }); });
}
function unpack(zip, v) {
  wipe(updDir); mkdirs(updDir);
  var file = path.join(updDir, "new.zip"); fs.writeFileSync(file, zip);
  return new Promise(function (ok, no) {                   // Windows 10 and 11 come with a tar that reads zips
    cp.execFile(path.join(process.env.SystemRoot || "C:\\Windows", "System32", "tar.exe"), ["-xf", file, "-C", updDir], { windowsHide: true }, function (e) {
      try {
        if (e) throw e;
        var app = path.join(updDir, "app");
        if (manifestVersion(app) !== v || !fs.existsSync(path.join(app, "panel", "main.js")) || !fs.existsSync(path.join(app, "scriptcut.py"))) throw new Error("the download isn't complete");
        fs.writeFileSync(path.join(updDir, "ready.txt"), v); ok();   // written last: no ready.txt, no update
      } catch (x) { no(x); }
    });
  });
}
function swapIn() {                                        // copies the new files over the old ones; if anything fails, puts the old ones back
  var app = path.join(updDir, "app"), old = path.join(updDir, "old"), done = [];
  fs.unlinkSync(path.join(updDir, "ready.txt"));           // one try only, so a bad update can't loop
  try {
    tree(app).forEach(function (f) {
      var to = path.join(updRoot, f), had = fs.existsSync(to);
      if (had) put(to, path.join(old, f));
      done.push([f, had]); put(path.join(app, f), to);
    });
  } catch (e) {
    done.forEach(function (d) { try { if (d[1]) put(path.join(old, d[0]), path.join(updRoot, d[0])); else fs.unlinkSync(path.join(updRoot, d[0])); } catch (x) { log("update, putting back " + d[0] + ": " + x.message); } });
    throw e;
  }
}
function installUpdate() {                                 // true when the panel is about to reload
  if (updBusy()) return false;
  try { swapIn(); } catch (e) { log("update not installed: " + e.message); setUpdate({ state: "error" }); return false; }
  log("updated from " + VERSION);
  var once = false, again = function () { if (!once) { once = true; location.reload(); } };
  window.__adobe_cep__.evalScript("$.evalFile(" + JSON.stringify(path.join(updRoot, "panel", "host.jsx").replace(/\\/g, "/")) + ")", again);   // the Premiere half too
  setTimeout(again, 3000);
  return true;
}
function startUpdates(root, tell, busy) {                  // true when a waiting update is being swapped in: don't draw, the panel reloads
  updRoot = root; updDir = path.join(root, "_update"); updTell = tell; updBusy = busy;
  try { VERSION = manifestVersion(root); } catch (e) { VERSION = "0.0.0"; }
  if (fs.existsSync(path.join(root, ".git"))) { UPD = { state: "source" }; return false; }
  try {
    var r = path.join(updDir, "ready.txt");
    if (fs.existsSync(r)) { if (newer(fs.readFileSync(r, "utf8"), VERSION)) { if (installUpdate()) return true; } }
    else wipe(updDir);
  } catch (e) { log("update folder: " + e.message); }
  setTimeout(checkUpdates, 10 * 1000);
  setInterval(checkUpdates, 6 * 60 * 60 * 1000);
  return false;
}
