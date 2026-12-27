/* League Prep panel (CEP, Node enabled).
   Python does the work (scan.py, scriptcut.py, thumbs.py), host.jsx talks to Premiere, this file is the screen.
   Screens: Cuts (every cut, click = playhead goes there), Build (new build, saved builds, a built project), Log. */
var fs = require("fs"), path = require("path"), cp = require("child_process");

var extPath = decodeURI(window.__adobe_cep__.getSystemPath("extension").replace(/^file:\/{2,3}/, ""));
var REPO = path.dirname(fs.realpathSync(extPath));        // panel/ is a junction into the repo
var LOG = path.join(REPO, "panel_log.txt");
var BUILDS = path.join(REPO, "builds");                    // one folder per build: build.json, plan.json, import.xml, t/*.jpg

function log(msg) { try { fs.appendFileSync(LOG, new Date().toISOString() + "  " + msg + "\n"); } catch (e) {} }

// ---------- small helpers ----------
function load(id, def) { try { var v = localStorage.getItem("kda." + id); return v == null || v === "" ? def : v; } catch (e) { return def; } }
function save(id, v) { try { localStorage.setItem("kda." + id, v); } catch (e) {} }
function host(fn, args) {
  var call = fn + "(" + (args || []).map(function (a) { return JSON.stringify(String(a)); }).join(",") + ")";
  return new Promise(function (res) {
    window.__adobe_cep__.evalScript(call, function (r) { log(fn + " -> " + String(r).slice(0, 300)); res(String(r)); });
  });
}
// h("div.a.b", {onclick:…}, child, [children], "text")
function h(sel, props) {
  var p = sel.split("."), el = document.createElement(p[0] || "div");
  if (p.length > 1) el.className = p.slice(1).join(" ");
  Object.keys(props || {}).forEach(function (k) {
    var v = props[k];
    if (v == null) return;
    if (k === "style") Object.assign(el.style, v);
    else if (k.slice(0, 2) === "on") el[k] = v;
    else if (k in el && k !== "list") el[k] = v;
    else el.setAttribute(k, v);
  });
  (function add(list) {
    list.forEach(function (c) {
      if (c == null || c === false) return;
      if (Array.isArray(c)) add(c); else el.appendChild(c.nodeType ? c : document.createTextNode(String(c)));
    });
  })(Array.prototype.slice.call(arguments, 2));
  return el;
}
function icon(d) {
  var s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("width", 16); s.setAttribute("height", 16); s.setAttribute("viewBox", "0 0 16 16"); s.setAttribute("aria-hidden", "true");
  s.innerHTML = '<path d="' + d + '" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>';
  return s;
}
var LEFT = "m10 3-5 5 5 5", RIGHT = "m6 3 5 5-5 5", MINUS = "M3 8h10", PLUS = "M3 8h10M8 3v10", CHECK = "m3 8.5 3.2 3.2L13 4.5", GEAR = "M1.5 5h7M12.5 5h2M1.5 11h2M7.5 11h7M10.5 3v4M5.5 9v4";
function btn(text, fn, cls) { return h("button.btn" + (cls || ""), { onclick: fn }, text); }
function plural(n, w) { return n + " " + w + (n === 1 ? "" : "s"); }
function clock(s) { s = Math.max(0, Math.floor(s)); var hh = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = ("0" + s % 60).slice(-2);
  return hh ? hh + ":" + ("0" + m).slice(-2) + ":" + x : m + ":" + x; }
function long(s) { return s >= 5400 ? (s / 3600).toFixed(1) + " hours" : Math.round(s / 60) + " min"; }
function day(ms) { var d = new Date(ms); return ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][d.getMonth()] + " " + d.getDate(); }
function when(ms) { var d = new Date(ms); return (d.toDateString() === new Date().toDateString() ? "today" : day(ms)) + " at " + d.getHours() + ":" + ("0" + d.getMinutes()).slice(-2); }
function fileUrl(p) { return "file:///" + p.replace(/\\/g, "/").split("/").map(encodeURIComponent).join("/").replace("%3A", ":"); }
function docId(s) { var m = /document\/d\/([\w-]+)/.exec(s || ""); return m ? m[1] : (s || "").toLowerCase(); }

// ---------- kinds and Premiere label colors ----------
// [kind, name, default label]; must match DEFAULT_LABELS in scriptcut.py (tests check it)
var SC_KINDS = [["kill", "Kill", "Green"], ["death", "Death", "Magenta"], ["assist", "Assist", "Cerulean"],
                ["mixed", "Mixed fight", "Mango"], ["other", "No K/D/A", "Yellow"], ["red", "Red marker", "Rose"],
                ["x_kill", "Extra kill", "Lavender"], ["x_death", "Extra death", "Forest"], ["x_assist", "Extra assist", "Blue"],
                ["x_mixed", "Extra fight", "Tan"], ["gap", "Between cuts", ""]];
var KIND_NAME = {}; SC_KINDS.forEach(function (k) { KIND_NAME[k[0]] = k[1]; });
// Premiere's label names in tones that stay readable on this dark panel
var TONE = { Violet: "#a48bff", Iris: "#8fa0ff", Caribbean: "#3fd0a6", Lavender: "#dba0f0", Cerulean: "#45bccb", Forest: "#93b545", Rose: "#ff6b88",
             Mango: "#f29a55", Purple: "#c07be0", Blue: "#7d9df5", Teal: "#3fb3a5", Magenta: "#f078c8", Tan: "#cbb096", Green: "#4cc27d", Brown: "#c08a5e", Yellow: "#dccb55" };
// nearest Premiere MARKER color (a different, shorter list than labels)
var MARKER = { Violet: 2, Iris: 6, Caribbean: 0, Lavender: 2, Cerulean: 7, Forest: 0, Rose: 1, Mango: 3, Purple: 2, Blue: 6, Teal: 7, Magenta: 1, Tan: 3, Green: 0, Brown: 3, Yellow: 4 };

var LABELS = (function () {                                // the user's own label names, from Premiere's prefs
  var names = [];
  try {
    var ver = String(JSON.parse(window.__adobe_cep__.getHostEnvironment()).appVersion).split(".")[0] + ".0";
    var base = path.join(process.env.USERPROFILE, "Documents", "Adobe", "Premiere Pro", ver);
    var prof = fs.readdirSync(base).filter(function (d) { return d.indexOf("Profile-") === 0; })[0];
    var re = /<BE\.Prefs\.LabelNames\.(\d+)>([^<]*)</g, txt = fs.readFileSync(path.join(base, prof, "Adobe Premiere Pro Prefs"), "utf8"), m;
    while ((m = re.exec(txt))) names[+m[1]] = m[2];
  } catch (e) { log("label prefs not read: " + e.message); }
  names = names.filter(Boolean);
  return names.length ? names : Object.keys(TONE);
})();
function labelOf(kind) {
  var def = SC_KINDS.filter(function (k) { return k[0] === kind; })[0][2], v = load("sc-lab-" + kind, def);
  if (kind === "gap") return LABELS.indexOf(v) >= 0 ? v : "";
  return LABELS.indexOf(v) >= 0 ? v : LABELS.indexOf(def) >= 0 ? def : LABELS[0];   // never blank: an unlabelled cut looks uncut
}
function tone(label) { return TONE[label] || "#c8c8ce"; }
function colorOf(b, c) { return tone((b && b.labels || {})[(c.x ? "x_" : "") + c.kind] || labelOf((c.x ? "x_" : "") + c.kind)); }
function nameOf(c) { return KIND_NAME[(c.x ? "x_" : "") + c.kind]; }

// ---------- timing settings ----------
var TIMES = { pre: ["sc-pre", 5, 0], reach: ["sc-reach", 15, 1], fallback: ["sc-fallback", 10, 1], tail: ["sc-tail", 1, 0], gap: ["sc-gap", 30, 0],
              xpre: ["pre", 3, 0], xpost: ["post", 1, 0], xjoin: ["merge", 4, 0] };
function time(k) { var v = parseFloat(load(TIMES[k][0], TIMES[k][1])); return isNaN(v) ? TIMES[k][1] : v; }

// ---------- saved builds ----------
var builds = [], openId = load("open", "");
function readBuilds() {
  var dirs = [];
  try { dirs = fs.readdirSync(BUILDS); } catch (e) {}
  builds = dirs.map(function (d) {
    try { var b = JSON.parse(fs.readFileSync(path.join(BUILDS, d, "build.json"), "utf8")); b.dir = path.join(BUILDS, d); return b.done ? b : null; } catch (e) { return null; }
  }).filter(Boolean).sort(function (a, b) { return b.created - a.created; });
}
function current() { return builds.filter(function (b) { return b.id === openId; })[0] || builds[0] || null; }
function saveBuild(b) { var c = Object.assign({}, b); delete c.dir; fs.writeFileSync(path.join(b.dir, "build.json"), JSON.stringify(c), "utf8"); }
function openBuild(b) { openId = b.id; save("open", b.id); S.sel = 0; S.game = "all"; S.kind = "all"; S.src = "both"; S.tiles = { kill: true, death: true, assist: true }; S.more = ""; S.jump = ""; jumpNo++; clearTimeout(jumpTimer); }
function footageGone(b) { return !(b.files || []).some(function (f) { return fs.existsSync(f); }); }
function heroOf(b) { var p = path.join(b.dir, "hero.jpg"); return fs.existsSync(p) ? fileUrl(p) : ""; }
function mainCuts(b) { return b.cuts.filter(function (c) { return !c.x; }); }

// ---------- state ----------
var S = { view: load("view", "build"), page: 0, sel: 0, game: "all", kind: "all", src: "both", tiles: { kill: true, death: true, assist: true },
          more: "", jump: "", fail: "", failAt: null, msg: "", colorsFrom: "build" };
// what the "New build" card is about to build
var N = { folder: "", files: [], peek: null, script: "", extras: load("extras", "1") === "1", mode: "cut", kinds: { kill: true, death: true, assist: true },
          edits: null, busy: false, error: "" };
var run = null;                                            // the build that is running

function go(view) { S.view = view; if (["cuts", "build", "log", "built"].indexOf(view) >= 0) save("view", view); draw(); }
function typing() { return /INPUT|SELECT|TEXTAREA/.test((document.activeElement || {}).tagName); }
function keepFocus(fn) {                                   // a redraw replaces every button: put the keyboard back on the same one (same data-k)
  var a = document.activeElement, k = a && a.getAttribute("data-k"); fn();
  if (k && document.activeElement !== a) { var e = document.querySelector('[data-k="' + k + '"]'); if (e) e.focus({ preventScroll: true }); }
}
var listening = false;
function listen(on) {                                      // Premiere keeps the arrow keys for itself unless the panel asks for them
  if (on === listening) return; listening = on;
  try { var c = window.__adobe_cep__; if (c.registerKeyEventsInterest) c.registerKeyEventsInterest(on ? JSON.stringify([{ keyCode: 38 }, { keyCode: 40 }]) : ""); } catch (e) { log("arrow keys: " + e.message); }
}
var drawn = "";
function draw() { if (drawn === S.view) keepFocus(redraw); else redraw(); drawn = S.view; listen(!!document.querySelector(".cuts")); }
function redraw() {
  var v = document.getElementById("view"), old = v.querySelector("[data-scroll]"), at = old && old.getAttribute("data-scroll") === S.view ? old.scrollTop : 0;
  var on = { cuts: "cuts", log: "log", settings: "settings", colors: S.colorsFrom }[S.view] || "build", nav = document.getElementById("nav");
  var b = current(), nIssues = S.fail ? 1 : b ? (b.issues || []).length : 0;
  nav.innerHTML = "";
  [["cuts", "Cuts"], ["build", "Build"], ["log", "Log"]].forEach(function (t) {
    nav.appendChild(h("button" + (on === t[0] ? ".on" : ""), { onclick: function () { go(t[0] === "build" && run ? "progress" : t[0]); }, "aria-current": on === t[0] ? "page" : null },
      t[1], t[0] === "log" && nIssues ? h("span.badge", { title: plural(nIssues, "thing") + " to check" }, nIssues) : null));
  });
  nav.appendChild(h("button.gear" + (on === "settings" ? ".on" : ""), { onclick: function () { go("settings"); }, "aria-label": UPD.state === "ready" ? "Settings, an update is ready" : "Settings", title: UPD.state === "ready" ? "An update is ready" : "Settings" }, icon(GEAR), UPD.state === "ready" ? h("i") : null));
  v.innerHTML = "";
  (({ cuts: drawCuts, build: drawBuild, built: drawBuilt, progress: drawProgress, games: drawGames, colors: drawColors, log: drawLog, settings: drawSettings })[S.view] || drawBuild)(v);
  var now = v.querySelector("[data-scroll]"); if (now) now.scrollTop = at;
}
function page(v) {                                         // scrolling column; the rest of the arguments are its children
  var col = h("div.col", null, Array.prototype.slice.call(arguments, 1));
  v.appendChild(h("div.page", { "data-scroll": S.view }, col)); return col;
}
function back(text, view) { return h("button.back", { onclick: function () { go(view); }, style: { alignSelf: "flex-start" } }, icon(LEFT), text); }
function settingsRow() {
  return h("button.row", { "data-k": "colors", onclick: function () { S.colorsFrom = S.view === "settings" ? "settings" : "build"; go("colors"); }, style: { width: "100%", textAlign: "left" } },
    h("span.grow", null, h("strong", { style: { display: "block" } }, "Colors and timing"), h("span.dim", null, "Same for every build")),
    h("span", { style: { display: "flex", borderRadius: "3px", overflow: "hidden" } }, ["kill", "death", "assist", "mixed", "other", "red"].map(function (k) {
      return h("span", { style: { width: "14px", height: "22px", background: tone(labelOf(k)) } }); })), icon(RIGHT));
}
function toggle(on, label, fn) { var b = h("button.switch", { "data-k": label, onclick: fn }, h("span")); b.setAttribute("role", "switch"); b.setAttribute("aria-checked", String(on)); b.setAttribute("aria-label", label); return b; }
function kindTiles(state, counts, colors, fn) {
  return h("div.tiles" + (counts ? "" : ".flat"), null, [["kill", "Kills"], ["death", "Deaths"], ["assist", "Assists"]].map(function (k) {
    var on = state[k[0]];
    return h("button" + (on ? ".on" : ""), { "data-k": "tile-" + k[0], "aria-pressed": String(on), style: on ? { background: colors(k[0]), borderColor: colors(k[0]) } : {}, onclick: function () { state[k[0]] = !on; fn(); } },
      counts ? h("b", null, counts[k[0]] || 0) : null, k[1]);
  }));
}

// ---------- Python ----------
// setup.ps1 puts a private Python and ffmpeg in runtime/. Used unless Settings names others.
function own(f, others) { var p = path.join(REPO, "runtime", f); return fs.existsSync(p) ? p : others; }
function ownPython() { return own("python\\python.exe", fs.existsSync("C:\\Python313\\python.exe") ? "C:\\Python313\\python.exe" : "python"); }
function ownFfmpeg() { return path.dirname(own("ffmpeg\\ffmpeg.exe", "C:\\ffmpeg\\ffmpeg.exe")); }
function unready() { return !load("py", "") && ownPython() === "python" || !fs.existsSync(path.join(load("ffdir", ownFfmpeg()), "ffmpeg.exe")); }
var SETUP = { busy: false, line: "" };
function runSetup() {
  if (SETUP.busy || run || N.busy) return;
  var last = "", buf = "", done = false, tell = function (busy, line) { SETUP = { busy: busy, line: line }; setupMoved(); };
  tell(true, "Starting\u2026"); log("setup started");
  var p = cp.spawn(path.join(process.env.SystemRoot || "C:\\Windows", "System32", "WindowsPowerShell", "v1.0", "powershell.exe"),
    ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path.join(REPO, "setup.ps1"), "-Quiet"], { cwd: REPO, windowsHide: true });
  var end = function (bad) { if (done) return; done = true; log("setup: " + (bad || "ready"));
    if (!bad) { save("py", ""); save("ffdir", ""); }       // use the new ones
    tell(false, bad ? "That didn't work: " + bad + "." : "Python and ffmpeg are ready."); if (S.view === "settings" || S.view === "build" && !typing()) draw(); };
  p.stdout.setEncoding("utf8");
  p.stdout.on("data", function (d) { buf += d; var l = buf.split(/\r?\n/); buf = l.pop(); l.filter(Boolean).forEach(function (x) { last = x; if (x.indexOf("ERROR ")) tell(true, x + "\u2026"); }); });
  p.stderr.on("data", function (d) { log("setup: " + d); });
  p.on("error", function (e) { end(e.message); });
  p.on("close", function (code) { end(code ? last.replace(/^ERROR /, "").replace(/\.$/, "") || "the technical log has the details" : ""); });
}
function setupBox() {
  return h("div", { id: "setup" }, h("div.row", { style: { flexWrap: "wrap" } }, h("button.btn", { "data-k": "setup", disabled: SETUP.busy || !!run || N.busy, onclick: runSetup }, "Install Python and ffmpeg"), h("span.dim", null, SETUP.busy || SETUP.line ? "" : "About 190 MB, just for this panel")),
    SETUP.line ? h("p.soft", { role: "status", style: { marginTop: "6px" } }, SETUP.line) : null);
}
function setupMoved() { var a = document.getElementById("setup"); if (a) keepFocus(function () { a.replaceWith(setupBox()); }); }
function pyEnv() {
  var env = Object.assign({}, process.env), ff = load("ffdir", ownFfmpeg()).trim();
  if (ff) { env.KDA_FFMPEG = path.join(ff, "ffmpeg.exe"); env.KDA_FFPROBE = path.join(ff, "ffprobe.exe"); }
  env.PYTHONIOENCODING = "utf-8";
  return env;
}
function py(args, onLine, cb) {                            // cb(error text or null)
  var exe = load("py", ownPython());
  log("spawn " + exe + " " + JSON.stringify(args));
  var p = cp.spawn(exe, ["-u"].concat(args), { cwd: REPO, env: pyEnv(), windowsHide: true }), buf = "", err = null, se = "", ended = false;
  var end = function (e) { if (!ended) { ended = true; cb(e); } };
  p.stdout.setEncoding("utf8");
  p.stdout.on("data", function (d) {
    buf += d; var lines = buf.split(/\r?\n/); buf = lines.pop();
    lines.forEach(function (l) { if (l.indexOf("ERROR ") === 0) err = l.slice(6); else if (l) onLine(l); });
  });
  p.stderr.on("data", function (d) { se += d.toString(); });
  p.on("error", function (e) { end("Python didn't start (" + e.message + "). Check its path in Settings."); });
  p.on("close", function (code) { if (se) log("stderr: " + se.slice(-2000)); end(err || (code ? "The scan stopped unexpectedly (" + code + "). The technical log has the details." : null)); });
  return p;
}

// ---------- Build: new build + saved builds ----------
var peekNo = 0;
function sourceArgs() {
  var a = N.files.length ? ["--files"].concat(N.files) : [N.folder];
  var vids = N.peek && !N.files.length && !N.peek.drt ? N.peek.videos.filter(function (v) { return v.use; }) : null;
  if (vids && vids.length) a = ["--files"].concat(vids.map(function (v) { return v.path; }));
  return a.concat(["--name", N.peek ? N.peek.name : path.basename(N.folder || N.files[0])]);
}
function peek(first) {
  if (!N.folder && !N.files.length) return;
  if (first) S.fail = "";                                  // other footage: the failed build is history
  var no = ++peekNo, hero = path.join(BUILDS, "_new.jpg"), res = null;
  try { fs.mkdirSync(BUILDS, { recursive: true }); } catch (e) {}
  N.busy = true; N.error = ""; draw();
  var a = ["scriptcut.py"].concat(N.files.length ? ["--files"].concat(N.files) : [N.folder], ["--peek"]);
  if (first) a.push("--hero", hero);
  if (N.script) a.push("--script", N.script); else if (!first) a.push("--no-script");
  py(a, function (l) { if (l.indexOf("RESULT ") === 0) res = JSON.parse(l.slice(7)); }, function (err) {
    if (no !== peekNo) return;
    N.busy = false;
    if (err || !res) { N.error = err || "Nothing came back. The technical log has the details."; return draw(); }
    if (!first && N.peek) { res.hero = N.peek.hero; res.videos = N.peek.videos; }
    if (first && res.hero) res.hero = fileUrl(res.hero) + "?" + Date.now();
    if (first && res.script && !N.script) N.script = res.script;        // a *Script*.txt in the folder
    if (first && N.uses) res.videos.forEach(function (v) { v.use = N.uses.indexOf(path.basename(v.path).toLowerCase()) >= 0; });   // building again: the same videos as last time
    N.uses = null; N.peek = res; draw();
  });
}
function pickFolder() {
  var r = window.cep.fs.showOpenDialog(false, true, "Project folder (the game videos, and the .drt if there is one)", N.folder || "");
  if (!r || !r.data || !r.data[0]) return;
  Object.assign(N, { uses: null, folder: path.normalize(r.data[0]), files: [], peek: null, script: "", edits: null, mode: "cut" }); peek(true);
}
function pickSelected() {
  host("kda_selected").then(function (r) {
    var files = r.indexOf("ERR") === 0 ? [] : r.split("\n").filter(Boolean).map(function (l) { return l.split("\t")[1]; });
    files = files.filter(function (f, i) { return /\.(mp4|mov|mkv|webm|avi)$/i.test(f) && files.indexOf(f) === i; });
    if (!files.length) { N.error = "Select one or more videos in Premiere first, in the Project panel or on the timeline."; return draw(); }
    Object.assign(N, { uses: null, folder: "", files: files, peek: null, script: "", edits: null }); peek(true);
  });
}
function newCard() {
  var p = N.peek, scripted = !!N.script.trim();
  if (!p) return h("section.card", null, h("div.empty", null,
    h("p", null, N.busy ? "Looking at the footage…" : "Pick a project folder, or select videos in Premiere."),
    N.busy ? null : h("div.row", null, btn("Choose folder", pickFolder, ".main"), btn("Use selected clips", pickSelected))));
  var other = scripted && builds.filter(function (b) { return b.script && docId(b.script) === docId(N.script) && b.name !== p.name; })[0];
  var wrong = scripted && p.missing > 2, secs = p.videos.reduce(function (a, v) { return a + (v.use ? v.dur : 0); }, 0), nv = p.videos.filter(function (v) { return v.use; }).length;
  var input = h("input", { type: "text", id: "script", value: N.script, placeholder: "Google Doc link, or leave empty", spellcheck: false });
  input.onchange = function () { N.script = input.value.trim(); N.edits = null; peek(false); };
  var problem = p.lost && p.lost.length ? "The DaVinci file uses " + p.lost.slice(0, 3).join(", ") + (p.lost.length > 3 ? " and " + (p.lost.length - 3) + " more" : "") + ", but the footage isn't in this folder."
    : p.script_error ? "I couldn't open the script. " + (/sign-in|401|403/i.test(p.script_error) ? "Share the Google Doc as \"Anyone with the link\"." : p.script_error)
    : scripted && !p.drt ? "A script needs the DaVinci file (.drt), because its cut numbers count the DaVinci markers. Empty the link to cut every kill, death and assist." : "";
  var none = !scripted && !(N.kinds.kill || N.kinds.death || N.kinds.assist), blocked = N.busy || !!problem || none || (!p.drt && !nv);
  var label = scripted ? "Build " + p.name : N.mode === "cut" ? "Build without a script" : "Add markers to " + p.name;
  return h("section.card", null,
    p.hero ? h("img.pic", { src: p.hero, alt: "" }) : null,
    h("div.in", null,
      h("div.row", { style: { justifyContent: "space-between", alignItems: "baseline" } }, h("h2.cut1", null, p.name),
        h("span.dim", { style: { flex: "none" } }, p.drt ? plural(p.clips, "clip") + ", " + plural(p.markers, "marker") : plural(nv, "video") + ", " + long(secs))),
      h("div.field", null, h("label", { htmlFor: "script" }, "Script link"), input),
      !p.drt && p.videos.length > 1 ? h("details", null, h("summary", null, "Using " + nv + " of " + p.videos.length + " videos"), p.videos.map(function (v) {
        return h("label.row", { style: { minHeight: "28px" } }, h("input", { type: "checkbox", checked: v.use, onchange: function () { v.use = this.checked; N.edits = null; draw(); } }), h("span.grow.cut1", { title: v.name }, v.name), h("span.dim", null, long(v.dur))); })) : null,
      problem ? h("div.notice", null, h("p", null, problem)) : null,
      scripted && !problem && !wrong && !N.busy ? h("div.ok", null, icon(CHECK), h("span", null, h("strong", null, "Script matches. "),
        p.missing ? "All but " + plural(p.missing, "cut") + " it asks for " + (p.missing > 1 ? "are" : "is") + " in DaVinci." : plural(p.script_games, "game") + ", and every cut it asks for is in DaVinci.")) : null,
      wrong && !problem ? h("div.notice", null, h("strong", null, "Wrong script?"), h("p", null, "It asks for " + p.missing + " cuts " + p.name + " doesn't have." + (other ? " You last used it for " + other.name + "." : ""))) : null,
      scripted && !wrong ? h("div.row", null, h("span.grow", null, h("strong", { style: { display: "block" } }, "Cut the extra fights too"), h("span.dim", null, "Kills, deaths and assists the script skips")),
        toggle(N.extras, "Cut the extra fights too", function () { N.extras = !N.extras; save("extras", N.extras ? "1" : "0"); draw(); })) : null,
      scripted ? null : h("div", null, h("div", { style: { fontWeight: 600, marginBottom: "5px" } }, "No script, so this finds every"), kindTiles(N.kinds, null, function (k) { return tone(labelOf(k)); }, draw),
        p.drt && p.markers ? h("p.dim", { style: { marginTop: "6px" } }, "The " + p.markers + " DaVinci markers are cut too, and red stays red.") : null),
      scripted ? null : h("div.seg", null, [["cut", "Cut a new timeline"], ["markers", "Only add markers"]].map(function (m) {
        return h("button" + (N.mode === m[0] ? ".on" : ""), { "data-k": "mode-" + m[0], "aria-pressed": String(N.mode === m[0]), onclick: function () { N.mode = m[0]; draw(); } }, m[1]); })),
      wrong && !problem ? h("div.row.wrongdo", null,
          h("button.btn.main.big.grow", { onclick: function () { var i = document.getElementById("script"); i.focus(); i.select(); } }, "Paste another link"), h("button.btn.big", { disabled: blocked, onclick: startBuild }, "Build anyway"))
        : h("button.btn.main.big.cut1", { disabled: blocked || !!run, onclick: startBuild }, run ? "Another build is running" : N.busy ? "Checking…" : label)));
}
function savedCard(b) {
  var gone = footageGone(b), hero = heroOf(b), last = b.cuts.length ? b.cuts[b.cuts.length - 1] : null, end = last ? last.seq + last.dur + 30 : 1, word = b.mode === "markers" ? "marker" : "cut";
  return h("div.saved", null,
    h("button.open", { onclick: function () { openBuild(b); go("built"); } },
      h("span.thumb", { style: hero ? { backgroundImage: "url('" + hero + "')" } : {} }, hero ? "" : gone ? "Footage moved" : ""),
      h("span.txt", null, h("span.row", { style: { justifyContent: "space-between", alignItems: "baseline" } }, h("strong.cut1", { style: { fontSize: "18px" } }, b.name), h("span.dim", { style: { flex: "none" } }, day(b.created))),
        h("span.soft", { style: { display: "block" } }, plural(mainCuts(b).length, word) + " in " + plural(b.games.length, "game")))),
    h("div.strip", null, mainCuts(b).map(function (c) { return h("i", { style: { left: c.seq / end * 100 + "%", background: colorOf(b, c) } }); })),
    h("div.do", null, btn("See " + word + "s", function () { openBuild(b); go("cuts"); }),
      gone ? btn("Find footage", function () { findFootage(b); }) : b.mode === "markers" ? btn("Remove markers", function () { removeMarkers(b); }) : btn("Build again", function () { again(b); })));
}
function drawBuild(v) {
  var per = Math.max(2, Math.floor((window.innerHeight - 640) / 134)), last = Math.max(0, Math.ceil(builds.length / per) - 1);
  S.page = Math.min(S.page, last);
  var col = page(v, h("div.part.new", null, h("div.row.top32", null, h("h1.grow", null, "New build"), N.peek ? [btn("Folder", pickFolder, ".small"), btn("Selected clips", pickSelected, ".small")] : null),
      N.error ? h("div.notice", null, h("p", null, N.error)) : null, S.msg ? h("p.soft", null, S.msg) : null,
      unready() || SETUP.busy ? h("div.part", { style: { gap: "8px" } }, h("div.notice", null, h("strong", null, "One thing first"), h("p", null, "This panel needs Python and ffmpeg to read your videos.")), setupBox()) : null, newCard()),
    builds.length ? h("div.part.old", null, h("div.row.top32", null, h("h2.grow", { style: { fontSize: "20px" } }, "Saved builds"), last ? [
        h("button.btn.icon", { "data-k": "newer", disabled: !S.page, "aria-label": "Newer builds", onclick: function () { S.page--; draw(); } }, icon(LEFT)),
        h("span.dim", { style: { minWidth: "44px", textAlign: "center" } }, (S.page + 1) + " of " + (last + 1)),
        h("button.btn.icon", { "data-k": "older", disabled: S.page === last, "aria-label": "Older builds", onclick: function () { S.page++; draw(); } }, icon(RIGHT))] : null),
      builds.slice(S.page * per, S.page * per + per).map(savedCard)) : null, settingsRow());
  if (builds.length) col.classList.add("wide", "w-build");
  S.msg = "";
}
function again(b) {
  Object.assign(N, { folder: b.folder || "", files: b.folder ? [] : b.files.slice(), peek: null, script: b.script || "", edits: b.edits || null, mode: b.mode || "cut", extras: b.opts ? b.opts.extras : N.extras,
                     kinds: Object.assign({ kill: true, death: true, assist: true }, b.opts && b.opts.kinds) });
  N.uses = b.folder && !b.drt ? b.files.map(function (f) { return path.basename(f).toLowerCase(); }) : null;
  S.view = "build"; peek(true);
}
function findFootage(b, from) {
  var r = window.cep.fs.showOpenDialog(false, true, "Where is the footage for " + b.name + " now?", "");
  if (!r || !r.data || !r.data[0]) return;
  var dir = path.normalize(r.data[0]), map = {}, n = 0;
  var look = function (d, deep) { fs.readdirSync(d, { withFileTypes: true }).forEach(function (f) { if (f.isDirectory()) { if (deep) try { look(path.join(d, f.name), false); } catch (e) {} } else map[f.name.toLowerCase()] = map[f.name.toLowerCase()] || path.join(d, f.name); }); };
  try { look(dir, true); } catch (e) { log("find footage: " + e.message); }
  var to = function (f) { var hit = map[path.basename(f).toLowerCase()]; if (hit) n++; return hit || f; };
  b.files = b.files.map(to); var found = n;
  if (found) { b.cuts.forEach(function (c) { c.file = to(c.file); }); if (b.folder) b.folder = dir; saveBuild(b); pictures(b); }
  S.msg = found ? "Found " + found + " of " + plural(b.files.length, "video") + " for " + b.name + "." : "None of " + b.name + "'s videos are in that folder.";
  if (from === "cuts") { S.jump = S.msg; S.msg = ""; jumpNo++; }
  go(from || "build");
}
function removeMarkers(b) {
  Promise.all(b.files.map(function (f) { return host("kda_applyPath", [f, ""]); })).then(function (r) {
    var n = r.reduce(function (a, x) { var m = /removed=(\d+)/.exec(x); return a + (m ? +m[1] : 0); }, 0);
    S.msg = n ? "Removed " + plural(n, "marker") + " from " + b.name + "." : "There were no markers to remove. " + b.name + " has to be in the open project.";
    go("build");
  });
}

// ---------- running a build ----------
function startBuild() {
  if (run) return;
  var name = N.peek.name, scripted = !!N.script.trim(), mode = scripted ? "cut" : N.mode, d = new Date(), z = function (n) { return ("0" + n).slice(-2); };
  var id = d.getFullYear() + z(d.getMonth() + 1) + z(d.getDate()) + "-" + z(d.getHours()) + z(d.getMinutes()) + z(d.getSeconds()) + "-" + name.replace(/[^\w-]+/g, "_").slice(0, 40);
  var labels = {}; SC_KINDS.forEach(function (k) { labels[k[0]] = labelOf(k[0]); });
  run = { name: name, dir: path.join(BUILDS, id), games: [], clip: { i: 0, n: N.peek.clips || N.peek.videos.filter(function (v) { return v.use; }).length, name: "" }, pct: 0, step: 0, scripted: scripted, mode: mode, labels: labels };
  S.fail = ""; S.failAt = null; go("progress");
  var kinds = ["kill", "death", "assist"].filter(function (k) { return N.kinds[k]; }), me = run, opts = { extras: N.extras, kinds: Object.assign({}, N.kinds) }, folder = N.files.length ? null : N.folder;
  host("sc_project").then(function (r) {
    if (me.stopped) return;
    if (r.indexOf("OK ") !== 0) return failed("Premiere didn't answer: " + r);
    var pr = r.slice(3).split("\t"), seqs = pr.slice(1), suffix = "", k = 1, base = name + " - " + (scripted ? "Script Cut" : "KDA Cut");
    while (seqs.indexOf(base + suffix) >= 0 || seqs.indexOf(name + " - DaVinci" + suffix) >= 0) suffix = " " + (++k);     // building again never touches the old timeline
    me.project = pr[0]; me.suffix = suffix;
    var a = ["scriptcut.py"].concat(sourceArgs(), ["--build", me.dir].concat(N.edits ? [] : ["--ask"], ["--labels", JSON.stringify(labels), "--suffix=" + suffix, "--pre", time("pre"), "--reach", time("reach"), "--fallback", time("fallback"),
      "--tail", time("tail"), "--gap", time("gap"), "--x-pre", time("xpre"), "--x-post", time("xpost"), "--x-join", time("xjoin")]));
    if (scripted) a.push("--script", N.script); else a.push("--no-script", "--kinds", kinds.join(","));
    if (scripted && N.extras) a.push("--extras");
    if (N.edits) a.push("--games", JSON.stringify(N.edits));
    var result = null, check = null;
    me.step = 1;
    me.proc = py(a.map(String), function (l) {
      var m = /^PROGRESS (\d+)/.exec(l);
      if (m) { var x = (+m[1] - 5) / 85 * me.clip.n - (me.clip.i - 1); me.pct = Math.max(0, Math.min(100, Math.round(x / 0.9 * 100))); if (+m[1] >= 92) me.step = 2; }
      else if (l.indexOf("CLIP ") === 0) { me.clip = JSON.parse(l.slice(5)); me.pct = 0; }
      else if (l.indexOf("GAME ") === 0) me.games.push(JSON.parse(l.slice(5)));
      else if (l.indexOf("CHECK ") === 0) check = l.slice(6);
      else if (l.indexOf("RESULT ") === 0) result = l.slice(7);
      if (S.view === "progress") draw();
    }, function (err) {
      if (me.stopped) return;
      if (err) return failed(err);
      try {
        if (check) { G = JSON.parse(fs.readFileSync(check, "utf8")); G.edits = { skip: [], join: [], apart: [], split: [], back: [] }; run = null; return go("games"); }
        var b = JSON.parse(fs.readFileSync(result, "utf8")), plan = JSON.parse(fs.readFileSync(path.join(me.dir, "plan.json"), "utf8"));
        b.dir = me.dir; b.mode = mode; b.opts = opts; b.folder = folder; b.project = me.project;
        (mode === "cut" ? importCut(b, plan, suffix) : importMarkers(b, labels)).then(function () { finished(b); }, function (e) { failed(e.message || String(e)); });
      } catch (e) { failed(e.message); }
    });
  });
}
function failed(why) {
  log("build failed: " + why); S.failAt = run && { name: run.name, clip: run.clip, step: run.step, mode: run.mode, touched: run.touched }; run = null; S.fail = why.charAt(0).toUpperCase() + why.slice(1); go("log");
}
function stopBuild() {
  if (!run) return;
  run.stopped = true;
  if (run.proc) cp.exec("taskkill /pid " + run.proc.pid + " /T /F");      // Python and the ffmpeg it started
  run = null; S.msg = "Stopped. Nothing was added to Premiere."; go("build");
}
function finished(b) {
  b.done = true; saveBuild(b); run = null; readBuilds(); openBuild(b); pictures(b);
  log("built " + b.id + ": " + b.cuts.length + " cuts, " + b.warnings.length + " warnings");
  go("built");
}
function pictures(b) {
  py(["thumbs.py", b.dir], function (l) { if (/^PICS /.test(l) && S.view === "cuts" && current() && current().id === b.id) refreshThumbs(); }, function (e) {
    if (e) log("pictures: " + e);
    if (S.view === "cuts") refreshThumbs(); else if (S.view === "build" && !typing()) draw();
  });
}
function enc(rows) { return encodeURIComponent(rows.map(function (r) { return r.map(function (x) { return String(x == null ? "" : x).replace(/[\t\n\r]+/g, " "); }).join("\t"); }).join("\n")); }
function must(r) { if (r.indexOf("OK") !== 0) throw new Error(r.replace(/^ERR: /, "")); return r; }
function step(n) { if (run) { run.step = n; if (S.view === "progress") draw(); } }
function importCut(b, plan, suffix) {
  step(2);
  var problem = function (title, chip, detail) { b.issues.push({ title: title, chip: chip, detail: detail }); b.warnings.push(detail); };
  var bin = "Games" + (suffix ? " (build" + suffix + ")" : "");
  if (run) run.touched = true;                             // from here on something can be in the user's project
  return host("sc_import", [plan.xml, plan.sequences[0], plan.sequences[1] || "", bin]).then(function (r) {
    must(r); step(3);
    return plan.clip_markers.reduce(function (chain, g) {
      return chain.then(function () {
        return host("sc_clipmarkers", [g.path, enc(g.markers.map(function (m) { return [m.t, m.dur || 0, m.name, m.comment, m.color, m.tag]; })), plan.dv_tag + "|" + plan.note_tag, bin]);
      }).then(function (r2) { if (r2.indexOf("OK") !== 0) problem("Markers are missing", g.name, "Premiere didn't take the markers for " + g.name + "."); });
    }, Promise.resolve());
  }).then(function () { return plan.vo_files.length ? host("sc_vo", [enc(plan.vo_files.map(function (f) { return [f]; }))]) : "OK"; }).then(function (r) {
    if (r.indexOf("OK") !== 0) problem("Voiceover", "Not imported", "Premiere didn't import the voiceover files.");
    step(4); return host("sc_pieces", [plan.sequences[0]]);
  }).then(function (r) {
    var have = {}; must(r).slice(3).split("\t").forEach(function (n) { have[n] = 1; });
    var lost = b.cuts.filter(function (c) { return !have[c.clip]; });
    lost.forEach(function (c) { problem("Cuts missing in Premiere", "G" + c.g + " cut " + c.ref, "This cut didn't arrive on the timeline."); });
    b.arrived = b.cuts.length - lost.length;
  });
}
function importMarkers(b, labels) {
  step(3); if (run) run.touched = true;
  return b.files.reduce(function (chain, f) {
    return chain.then(function () {
      var rows = b.cuts.filter(function (c) { return c.file === f; }).map(function (c) {
        return [c.src.toFixed(3), (c.src + c.dur).toFixed(3), c.words || nameOf(c), "Game " + c.g + " | score after it " + c.kda, MARKER[labels[c.kind]] == null ? 5 : MARKER[labels[c.kind]]]; });
      return rows.length ? host("kda_applyPath", [f, enc(rows)]).then(must) : null;
    });
  }, Promise.resolve());
}
function drawProgress(v) {
  if (!run) return drawBuild(v);
  var r = run, waiting = [], rows = r.games.map(function (g, i) {
    return h("div.gamebar", null, h("span.n", null, i + 1), h("span.lane.grow", null, g.cuts.map(function (c) { return h("i", { style: { left: c[0] + "%", background: tone(r.labels[c[1]]) } }); })), h("span.c", null, plural(g.cuts.length, "cut"))); });
  if (r.step < 2) {
    var left = r.clip.n - Math.max(1, r.clip.i), n = r.games.length + 1;
    rows.push(h("div.gamebar", null, h("span.n", null, n), h("span.lane.grow", null, h("span.fill", { style: { width: r.pct + "%" } })), h("span.c", null, r.pct + "%")));
    for (var i = 1; i <= left; i++) waiting.push(h("div.gamebar.dim", null, h("span.n", null, n + i), h("span.lane.grow", { style: { background: "var(--pan)" } }), h("span.c", null, "Waiting")));
  }
  var steps = r.mode === "cut" ? [r.scripted ? "read the DaVinci timeline and the script" : "look at the footage", "find kills, deaths and assists", "import the cut timeline into Premiere", r.scripted ? "add markers, notes and voiceover" : "tidy up the project", "check that every cut arrived"]
                               : ["look at the footage", "find kills, deaths and assists", null, "add the markers to your clips", null];
  page(v, h("div", null, h("h1", null, "Building " + r.name), h("p.dim", { style: { marginTop: "4px" } }, r.step < 2 ? "Reading the kill counter in video " + Math.max(1, r.clip.i) + " of " + r.clip.n + ". Videos that were scanned before are instant." : "Putting it into Premiere. Leave Premiere alone for a moment.")),
    h("div", null, rows, waiting),
    h("ol.steps", null, steps.map(function (t, i) { return t && h("li" + (i > r.step ? ".dim" : ""), null, i <= r.step ? h("strong", null, i < r.step ? "Done " : "Now ") : "Next, ", i <= r.step ? t.charAt(0).toUpperCase() + t.slice(1) : t); })));
  v.appendChild(h("div.foot", null, h("button.btn.grow", { disabled: r.step >= 2, onclick: stopBuild }, "Stop")));
}

// ---------- game list (only when something looks off, or from a built project) ----------
var G = null;
function numberGames(rows, e) {                            // marks each row off / joined / split and gives it its game number; returns how many games that makes
  var n = 0;
  rows.forEach(function (r, i) {
    r.off = r.gone ? e.back.indexOf(r.key) < 0 : e.skip.indexOf(r.key) >= 0;
    r.joined = !r.off && i > 0 && (r.more ? e.apart.indexOf(r.key) < 0 : e.join.indexOf(r.key) >= 0);
    r.split = e.split.filter(function (s) { return s[0] === r.p.clip && s[1] > r.p.s && s[1] < r.p.e; })[0];
    if (!r.off && !r.joined) n++;
    r.no = n; if (r.split && !r.off) n++;
  });
  return n;
}
function gameMap(rows) {                                   // for a file with several games: where each one sits in it
  var files = {}; rows.forEach(function (r) { (files[r.p.clip] = files[r.p.clip] || []).push(r); });
  var many = Object.keys(files).filter(function (k) { return files[k].length > 1 || files[k][0].split; });
  return many.length ? h("div.gmap", null, many.map(function (k) {
    var l = files[k], v = (N.peek && N.peek.videos || []).filter(function (x) { return x.name === l[0].p.file; })[0], end = Math.max.apply(0, l.map(function (r) { return r.p.e; }).concat(v ? v.dur : 0));
    var bar = function (r, s, e, no) { return h("span" + (r.off ? ".off" : ""), { title: r.off ? "Left out" : "Game " + no, style: { left: s / end * 100 + "%", width: (e - s) / end * 100 + "%" } }, r.off ? "?" : no); };
    return h("div", null, h("div.row", { style: { justifyContent: "space-between" } }, h("strong.cut1", { title: l[0].p.file }, l[0].p.file), h("span.dim.num", null, clock(end))),
      h("div.gbar", null, l.map(function (r) { return r.split && !r.off ? [bar(r, r.p.s, r.split[1], r.no), bar(r, r.split[1], r.p.e, r.no + 1)] : bar(r, r.p.s, r.p.e, r.no); })));
  })) : null;
}
function drawGames(v) {
  if (!G) return drawBuild(v);
  var e = G.edits, has = function (k, key) { return e[k].indexOf(key) >= 0; };
  var flip = function (k, key) { var i = e[k].indexOf(key); if (i >= 0) e[k].splice(i, 1); else e[k].push(key); draw(); };
  var rows = [].concat.apply([], G.games.map(function (g) { return g.parts.map(function (p, i) { return { key: g.keys[i], p: p, more: i > 0, mid: g.midway }; }); }))
    .concat((G.skipped || []).map(function (s) { return { key: s.key, p: s, gone: true }; }))
    .sort(function (a, b) { return a.p.clip - b.p.clip || a.p.s - b.p.s; });
  var n = numberGames(rows, e), short = G.script_games > n;   // the script wants more games than are switched on
  page(v, back("Build", "build"), h("div", null, h("h1", null, "Check the games"), (G.asks || []).map(function (a) { return h("p.soft", { style: { marginTop: "4px" } }, a); })), gameMap(rows),
    h("div", null, rows.map(function (r, i) {
      var off = r.off, joined = r.joined, split = r.split, hint = r.gone && off && short;
      var at = h("input", { type: "text", placeholder: "12:30", style: { width: "90px", height: "32px" }, value: split ? clock(split[1]) : "" });
      at.setAttribute("aria-label", "Split this game at");
      at.onchange = function () {
        var t = at.value.split(":").reduce(function (a, x) { return a * 60 + (parseFloat(x) || 0); }, 0);
        e.split = e.split.filter(function (s) { return s !== split; });
        if (t > r.p.s && t < r.p.e) e.split.push([r.p.clip, t]);
        draw();
      };
      var gbtn = function (t, k, fn, cls) { return h("button.btn.small" + (cls || ""), { "data-k": k + "-" + i, onclick: fn }, t); };
      var open = !off && (split || S.split === r.key);
      return h("div.gm" + (off ? ".off" : ""), null, h("strong", { style: { width: "56px" } }, off ? "Left out" : joined ? "Joined" : "Game " + r.no),
        h("span.grow", null, h("span.cut1", { style: { display: "block" }, title: r.p.file }, hint ? "Is this the missing one?" : r.p.file), h("span.dim.num", { style: { whiteSpace: "nowrap" } }, clock(r.p.s) + " to " + clock(r.p.e))),
        off || open ? null : gbtn("Split", "split", function () { S.split = r.key; draw(); }), i && !off ? gbtn(joined ? "Separate" : "Join up", "join", function () { flip(r.more ? "apart" : "join", r.key); }) : null,
        gbtn(off ? (r.gone ? "Use this game" : "Put back") : "Skip", "skip", function () { flip(r.gone ? "back" : "skip", r.key); }, hint ? ".main" : ""),
        open ? h("div.row", { style: { flexBasis: "100%", gap: "8px" } }, h("span.grow.soft", null, "A new game starts in this video at"), at) : null);
    })), h("p.dim", null, "Join up adds a video to the game above it. Games you leave out stay on the timeline, uncut."));
  v.appendChild(h("div.foot", null, h("button.btn.main.grow", { disabled: N.busy || !N.peek || !n, onclick: function () {
    var keep = (G.skipped || []).map(function (s) { return s.key; }).filter(function (k) { return !has("back", k); });
    var old = [].concat.apply([], G.games.map(function (g) { return g.keys.slice(1); })).filter(function (k) { return !has("apart", k); });
    N.edits = { skip: e.skip.concat(keep), join: e.join.concat(old), apart: e.apart, split: e.split }; startBuild();
  } }, "Build " + plural(n, "game"))));
}

// ---------- a built project ----------
function drawBuilt(v) {
  var b = current(); if (!b) return drawBuild(v);
  var xs = b.cuts.some(function (c) { return c.x; }), word = b.mode === "markers" ? "marker" : "cut";
  var lit = function (c) { return c.kind === "red" || c.kind === "other" || c.has.some(function (k) { return S.tiles[k]; }); };
  var lane = function (g, list, cls) { return h("span.lane" + cls, null, list.map(function (c) { return h("i", { style: { left: Math.min(98.5, c.t / g.len * 100) + "%", background: colorOf(b, c) } }); })); };
  var files = {}; (b.rows || []).forEach(function (r) { r.parts.forEach(function (p) { files[p.file] = 1; }); }); var nf = Object.keys(files).length || b.files.length;
  var col = page(v, h("div.head", null, back("All builds", "build"), h("h1.big", { style: { marginTop: "2px" } }, b.name),
      h("span.dim", null, "Built " + when(b.created) + ". " + (xs ? mainCuts(b).length + " script cuts, " + (b.cuts.length - mainCuts(b).length) + " extra." : plural(b.cuts.length, word) + " in " + plural(b.games.length, "game") + "."))),
    h("div", null, b.games.map(function (g) {
      var l = b.cuts.filter(function (c) { return c.g === g.n && lit(c); }), m = l.filter(function (c) { return !c.x; }), x = l.filter(function (c) { return c.x; });
      return h("button.gamebar", { title: g.file, onclick: function () { S.game = g.n; S.kind = "all"; S.src = "both"; S.sel = Math.max(0, b.cuts.findIndex(function (c) { return c.g === g.n; })); go("cuts"); } },
        h("span.n", null, g.n), h("span.grow", null, lane(g, m, ""), xs ? lane(g, x, ".thin") : null), h("span.c", { style: b.mode === "markers" ? { width: "76px" } : {} }, plural(m.length, word)), xs ? h("span.p", null, "+" + x.length) : null);
    })),
    h("div.part.side", null, h("div", null, b.totals ? h("p", { style: { marginBottom: "8px" } }, h("strong", null, "Found in the footage. "), h("span.dim", null, "Click one to hide it in the bars.")) : null, kindTiles(S.tiles, b.totals, function (k) { return colorOf(b, { kind: k }); }, draw),
      h("div.legend", { style: { marginTop: "9px" } }, ["mixed", "other", "red"].filter(function (k) { return b.cuts.some(function (c) { return c.kind === k && !c.x; }); }).map(function (k) {
        return h("span", null, h("i", { style: { background: colorOf(b, { kind: k }) } }), KIND_NAME[k]); }), xs ? h("span", null, "Thin rows are the extras") : null)),
    h("div.rule"),
    h("div.row", null, h("span.grow", null, h("strong", { style: { display: "block" } }, b.script || b.script_note ? "Script" : "No script"), h("span.dim", null, b.script ? scriptLine(b) : b.script_note || "Cut from kills, deaths and assists")),
      b.script ? btn("Open", function () { if (/^https?:/.test(b.script)) window.cep.util.openURLInDefaultBrowser(b.script); else cp.exec('start "" "' + b.script.replace(/"/g, "") + '"'); }, ".small") : footageGone(b) || !b.drt ? null : btn("Add script", function () { again(b); }, ".small")),
    b.rows ? h("div.row", null, h("span.grow", null, h("strong", { style: { display: "block" } }, "Games"), h("span.dim", null, plural(b.games.length, "game") + " in " + plural(nf, "file"))),
      footageGone(b) ? null : btn("Change", function () { G = { games: b.rows, skipped: b.skipped || [], asks: [], edits: { skip: [], join: [], apart: [], split: (b.edits && b.edits.split || []).slice(), back: [] } }; again(b); S.view = "games"; draw(); }, ".small")) : null));
  col.classList.add("wide", "w-built");
  v.appendChild(h("div.foot", null, btn("See " + word + "s", function () { go("cuts"); }, ".main.grow"), footageGone(b) ? btn("Find footage", function () { findFootage(b); }) : btn("Build again", function () { again(b); })));
}
function scriptLine(b) {
  var n = b.issues.filter(function (i) { return /don't exist/.test(i.title); }).length;
  return n ? "Asks for missing cuts in " + plural(n, "game") : "Matches all " + plural(b.games.length, "game");
}

// ---------- Cuts ----------
var SHORT = { all: "All", kill: "Kill", death: "Death", assist: "Assist", mixed: "Mixed", other: "No KDA", red: "Red" };
function shown(b) {
  return b.cuts.map(function (c, i) { return i; }).filter(function (i) {
    var c = b.cuts[i]; return (S.game === "all" || c.g === S.game) && (S.src === "both" || c.x === (S.src === "extra")) && (S.kind === "all" || c.kind === S.kind); });
}
function short(c) { return c.ref.replace(" End", "").replace("Red ", "R"); }
function thumb(b, i) { return fileUrl(path.join(b.dir, "t", i + ".jpg")); }
function pick(o) {                                         // change a filter, keep the selection valid
  Object.assign(S, o); var b = current(), l = shown(b);
  if (l.length && l.indexOf(S.sel) < 0) S.sel = l[0];
  draw();
}
var jumpNo = 0;
var jumpTimer = 0;
function select(i, wait) {                                 // wait: ms before Premiere is asked, so a held arrow key asks once
  S.sel = i; S.jump = "";
  var b = current(), v = document.getElementById("view");
  if (!v.querySelector(".cuts")) return draw();
  v.querySelectorAll(".item").forEach(function (e) { var on = +e.dataset.i === i; e.classList.toggle("on", on); if (on) e.scrollIntoView({ block: "nearest" }); });
  drawTop(b); drawShot(b); count(b);
  var no = ++jumpNo; clearTimeout(jumpTimer);
  if (wait) jumpTimer = setTimeout(function () { jump(b, i, no); }, wait); else jump(b, i, no);
}
function jump(b, i, no) {
  if (no !== jumpNo || S.view !== "cuts") return;
  var c = b.cuts[i];
  (b.mode === "markers" ? host("sc_gotoMedia", [c.file, c.src]) : host("sc_goto", [b.sequence, c.clip, "G" + c.g + " " + c.ref + " "])).then(function (r) {
    if (no !== jumpNo || S.view !== "cuts") return;
    S.jump = r.indexOf("OK") === 0 ? "" : /nosequence/.test(r) ? (b.mode === "markers" ? "Open a timeline with " + b.name + " on it to jump there." : "Open " + (b.project ? path.basename(b.project) : b.name + "'s project") + " in Premiere to jump to this cut.")
      : /nocut/.test(r) ? (b.mode === "markers" ? "Open a timeline with " + path.basename(c.file) + " on it to jump there." : "This cut isn't on the timeline anymore.") : "Premiere couldn't jump there.";
    drawShot(b);
  });
}
function count(b) { var l = shown(b), n = document.getElementById("count"); if (n) n.textContent = (l.indexOf(S.sel) + 1) + " of " + l.length; }
function move(d, wait) { var l = shown(current()); if (l.length) select(l[(l.indexOf(S.sel) + d + l.length) % l.length], wait); }
function drawTop(b) { keepFocus(function () { fillTop(b); }); }
function fillTop(b) {
  var box = document.querySelector(".top"); box.innerHTML = "";
  var cur = b.cuts[S.sel], gn = S.game === "all" ? cur.g : S.game, g = b.games.filter(function (x) { return x.n === gn; })[0], xs = b.cuts.some(function (c) { return c.x; });
  if (b.games.length > 1) box.appendChild(h("div.games", null, ["all"].concat(b.games.map(function (x) { return x.n; })).map(function (n) {
    return h("button" + (S.game === n ? ".on" : ""), { "data-k": "game-" + n, "aria-pressed": String(S.game === n), onclick: function () { pick({ game: n }); } }, n === "all" ? "All" : n); })));
  box.appendChild(h("div.ribbon" + (xs ? "" : ".one"), { style: b.games.length > 1 ? {} : { paddingTop: "8px" } },
    h("div.row", { style: { justifyContent: "space-between", fontSize: "14px", marginBottom: "6px" } }, h("strong.cut1", null, b.name + ", game " + gn), h("span.dim.num", null, clock(g.len))),
    h("div.track", null, h("div.bg", { style: { top: "5px", height: "22px" } }), xs ? h("div.bg", { style: { top: "34px", height: "10px" } }) : null,
      b.cuts.map(function (c, i) {
        if (c.g !== gn) return null;
        var ok = (S.src === "both" || c.x === (S.src === "extra")) && (S.kind === "all" || c.kind === S.kind);
        return h("button" + (c.x ? ".x" : "") + (i === S.sel ? ".on" : ""), { "data-k": "bar-" + i, title: nameOf(c) + " " + short(c) + ", " + clock(c.t), "aria-label": nameOf(c) + " " + short(c) + ", " + clock(c.t), onclick: function () { if (!ok) { S.src = "both"; S.kind = "all"; S.sel = i; draw(); } select(i); },
          style: { left: Math.min(98.5, c.t / g.len * 100) + "%", width: c.dur / g.len * 100 + "%", background: colorOf(b, c), opacity: ok ? 1 : 0.22 } });
      }))));
}
function hasPics(b) { return b.cuts.some(function (c, i) { return fs.existsSync(path.join(b.dir, "t", i + ".jpg")); }); }
function drawShot(b) {
  var box = document.querySelector(".shot"), c = b.cuts[S.sel], img = path.join(b.dir, "t", S.sel + ".jpg"); box.innerHTML = "";
  var pic = fs.existsSync(img), moved = !pic && footageGone(b);
  if (moved) box.appendChild(h("div.moved", null, h("span.grow", null, h("strong", { style: { display: "block" } }, "The footage was moved"), h("span", null, "Point to its folder and the pictures come back.")), h("button.btn.small", { onclick: function () { findFootage(b, "cuts"); } }, "Find footage")));
  else box.appendChild(h("div.hero", { style: pic ? { backgroundImage: "url('" + fileUrl(img) + "')" } : {} }, h("span.tag", { style: { background: colorOf(b, c) } }, nameOf(c))));
  var line = c.x || !b.script ? (c.x ? "Not in the script. " : "") + (c.words ? c.words + ". Score after it: " + c.kda + "." : "") : c.text || "No script line points at this cut.";
  box.appendChild(h("div.info", null, h("div.row", { style: { alignItems: "baseline" } }, moved ? h("span.kind", { style: { background: colorOf(b, c) } }, nameOf(c)) : null,
      h("h1.grow", null, "Game " + c.g + (c.x ? ", extra " : b.mode === "markers" ? ", marker " : ", cut ") + short(c).replace("+", "").replace(/^R(\d)/, "Red $1")), h("span.dim.num", null, clock(c.t) + " to " + clock(c.t + c.dur))),
    h("p", null, line), c.note ? h("div.note", null, c.note) : null, S.jump ? h("p.warn", null, S.jump) : null));
}
function refreshThumbs() {
  var b = current();
  document.querySelectorAll(".item").forEach(function (e) { var im = e.querySelector("img"); if (im && !im.naturalWidth) im.src = thumb(b, e.dataset.i) + "?" + Date.now(); });
  if (document.querySelector(".shot")) drawShot(b);
}
function drawCuts(v) {
  var b = current();
  if (!b || !b.cuts.length) { page(v, h("div.empty", null, h("p", null, b ? "No cuts were found in " + b.name + "." : "Every cut shows up here once you build a project."), btn("New build", function () { go("build"); }, ".main"))); return; }
  if (S.sel >= b.cuts.length) S.sel = 0;
  var list = shown(b), xs = b.cuts.some(function (c) { return c.x; }), pool = b.cuts.filter(function (c) { return S.game === "all" || c.g === S.game; });
  var inSrc = pool.filter(function (c) { return S.src === "both" || c.x === (S.src === "extra"); });
  var kinds = ["all", "kill", "death", "assist", "mixed", "other", "red"].filter(function (k) { return k === "all" || b.cuts.some(function (c) { return c.kind === k && (S.src === "both" || c.x === (S.src === "extra")); }); });
  v.appendChild(h("div.cuts" + (footageGone(b) && !hasPics(b) ? ".nopics" : ""), null,
    h("div.left", null, h("div.shot"), h("div.foot", null, h("button.btn", { onclick: function () { move(-1); } }, icon(LEFT), "Previous"), h("span.num", { title: "The up and down arrow keys work too" }, h("span", { id: "count" }), h("span.keys", { "aria-hidden": "true" }, h("kbd", null, "\u2191"), h("kbd", null, "\u2193"))), h("button.btn.main", { onclick: function () { move(1); } }, "Next", icon(RIGHT)))),
    h("div.right", null, h("div.top"), h("div.rest", null,
      xs ? h("div.seg.pad8", null, [["script", "In script"], ["extra", "Extra"], ["both", "Both"]].map(function (s) {
        return h("button" + (S.src === s[0] ? ".on" : ""), { "data-k": "src-" + s[0], "aria-pressed": String(S.src === s[0]), onclick: function () { pick({ src: s[0], kind: "all" }); } }, s[1] + " " + pool.filter(function (c) { return s[0] === "both" || c.x === (s[0] === "extra"); }).length); })) : null,
      h("div.filters", null, kinds.map(function (k) {
        var n = k === "all" ? inSrc.length : inSrc.filter(function (c) { return c.kind === k; }).length;
        if (!n && S.kind !== k) return null;
        return h("button" + (S.kind === k ? ".on" : ""), { "data-k": "kind-" + k, title: k === "all" ? "Everything" : KIND_NAME[k], "aria-pressed": String(S.kind === k), onclick: function () { pick({ kind: k }); } },
          h("i", { style: { background: k === "all" ? "#f2f2f4" : colorOf(b, { kind: k, x: S.src === "extra" }) } }), h("b.num", null, n), h("span", null, SHORT[k])); })),
      h("div.list", { "data-scroll": "cuts" }, list.length ? list.map(function (i) {
        var c = b.cuts[i], col = colorOf(b, c);
        return h("button.item" + (i === S.sel ? ".on" : ""), { "data-i": i, "data-k": "cut-" + i, onclick: function () { select(i); } },
          h("span.ref", { style: { borderColor: col, background: c.x ? "transparent" : col, color: c.x ? col : "#19191b" } }, short(c)),
          h("img.th", { src: thumb(b, i), alt: "", loading: "lazy", onerror: function () { this.style.visibility = "hidden"; }, onload: function () { this.style.visibility = "visible"; } }),
          h("span.grow", null, h("span.cut1", { style: { display: "block" } }, h("strong", null, nameOf(c) + (/ End$/.test(c.ref) ? ", end of game" : "")), S.game === "all" ? h("span.dim", null, " Game " + c.g) : null),
            h("span.sub.cut1", { style: { display: "block" } }, c.note || (c.x || !b.script ? c.words + (c.kda ? ". Score after it: " + c.kda : "") : c.text))),
          h("span.r.num", null, h("strong", { style: { display: "block" } }, clock(c.t)), h("span.sub", null, Math.round(c.dur) + " s")));
      }) : h("p.dim", { style: { padding: "20px 8px", textAlign: "center" } }, "Nothing like that in this game."))))));
  drawTop(b); drawShot(b); count(b);
  var on = v.querySelector(".item.on"); if (on) setTimeout(function () { on.scrollIntoView({ block: "nearest" }); }, 0);
}

// ---------- Log ----------
var ORDER = ["Cuts missing in Premiere", "Script asks for cuts that don't exist", "Kill counter not found", "Game list", "Cut starts late"];
function groups(b) {
  var out = [], by = {};
  (b.issues || []).forEach(function (i) { if (!by[i.title]) out.push(by[i.title] = { title: i.title, items: [] }); by[i.title].items.push(i); });
  var rank = function (g) { var i = ORDER.indexOf(g.title); return i < 0 ? (g.title === "Something happened before the marker" ? 99 : 50) : i; };
  return out.sort(function (x, y) { return rank(x) - rank(y); });
}
function drawLog(v) {
  var b = current(), openLog = function () { cp.exec('start "" notepad "' + LOG + '"'); };
  if (S.fail) {
    var f = S.failAt || {}, retry = N.peek && N.peek.name === f.name && !run;
    var how = f.step === 1 && f.clip.i && /unexpectedly/.test(S.fail) ? "It stopped while reading video " + f.clip.i + " of " + f.clip.n + ", " + f.clip.name + "." : S.fail;
    page(v, h("div", null, h("h1", null, (f.name || "The build") + " didn't finish"), h("p.soft", { style: { marginTop: "6px", overflowWrap: "anywhere" } }, how)),
      f.touched ? h("div.notice", null, h("strong", null, "Part of it may already be in Premiere"), h("p", null, f.mode === "markers" ? "Some videos may have their markers. Trying again replaces them." : "Look in the Project panel before you try again. A new try never changes your older timelines."))
        : h("div.notice", null, h("strong", null, "Nothing was added to Premiere"), h("p", null, (retry ? "Your footage, script and choices are still filled in. " : "") + "Videos that were already read won't be read again.")),
      h("div.row", { style: { gap: "8px" } }, retry ? h("button.btn.main.big.grow", { onclick: startBuild }, "Try again") : null, h("button.btn.big" + (retry ? "" : ".main.grow"), { onclick: function () { S.fail = ""; go("build"); } }, retry ? "Change the build" : "Back to the build")),
      h("div.rule"), h("div.row", null, h("span.grow", null, h("strong", { style: { display: "block" } }, "Still stopping?"), h("span.dim", null, "Check that Python and ffmpeg work")), btn("Test the setup", function () { go("settings"); }, ".small")));
    v.appendChild(h("div.foot", null, btn("Technical log", openLog, ".grow"))); return;
  }
  if (!b) { page(v, h("div.empty", null, h("p", null, "Anything worth checking after a build shows up here."), btn("New build", function () { go("build"); }, ".main"))); return; }
  var gs = groups(b), bad = gs.some(function (g) { return g.title === ORDER[1] && g.items.length > 2; }), mine = mainCuts(b), xn = b.cuts.length - mine.length;
  var kinds = ["kill", "death", "assist", "mixed", "other", "red"].map(function (k) { return [k, mine.filter(function (c) { return c.kind === k; }).length]; }).filter(function (k) { return k[1]; });
  var words = { kill: "kill", death: "death", assist: "assist" };
  var col = page(v, h("div", null, h("h1", null, b.name + " is built" + (bad ? ", but the script looks wrong" : "")),
      h("p.soft", { style: { margin: "4px 0 12px" } }, b.mode === "markers" ? plural(mine.length, "marker") + " added." : (b.arrived == null ? plural(mine.length, "cut") : b.arrived === b.cuts.length ? "All " + mine.length + (b.script ? " script cuts" : " cuts") + " are on the timeline" : b.arrived + " of " + b.cuts.length + " cuts are on the timeline") + (xn ? ", plus " + xn + " extras." : ".")),
      h("div.kbar", null, kinds.map(function (k) { return h("span", { style: { flex: k[1], background: colorOf(b, { kind: k[0] }) } }); })),
      h("div.legend", { style: { marginTop: "9px" } }, kinds.map(function (k) { return h("span", null, h("i", { style: { background: colorOf(b, { kind: k[0] }) } }), words[k[0]] ? plural(k[1], words[k[0]]) : k[1] + { mixed: " mixed", other: " no K/D/A", red: " red" }[k[0]]); }))),
    gs.length ? h("div", null, gs.map(function (g) {
      var list = S.more === g.title || g.items.length <= 4 ? g.items : g.items.slice(0, 3), deaths = /^Death count/.test(g.title);
      return h("div.group", null, h("div.t", null, h("strong", null, g.title), h("span.dim", null, g.items.length)), list.map(function (o) {
        var at = o.ref ? b.cuts.findIndex(function (c) { return c.g === o.game && c.ref === o.ref && !c.x; }) : -1, there = o.game && b.cuts.some(function (c) { return c.g === o.game; });
        var open = at >= 0 ? function () { S.game = o.game; S.kind = "all"; S.src = "both"; S.sel = at; go("cuts"); select(at); }
          : there ? function () { S.src = "both"; S.sel = 0; S.view = "cuts"; pick({ game: o.game, kind: deaths ? "death" : "all" }); } : null;
        return h((open ? "button" : "div") + ".why", { onclick: open }, h("span.where", null, at >= 0 ? h("i", { style: { background: colorOf(b, b.cuts[at]) } }) : null, o.chip.replace(/^G(\d+) /, "Game $1, ")),
          h("span.what.soft", null, o.detail.replace(/^Game \d+ cut [^:]*: (.)/, function (m, x) { return x.toUpperCase(); })), open ? h("span.goto", null, at >= 0 ? "Go to cut" : deaths ? "Show deaths" : "Show game", icon(RIGHT)) : null);
      }), list.length < g.items.length ? btn("Show " + (g.items.length - list.length) + " more", function () { S.more = g.title; draw(); }, ".small") : null);
    })) : h("p.soft", null, "Nothing to check."));
  col.classList.add("wide", "w-log");
  v.appendChild(h("div.foot", null, btn("Copy report", function () { var t = this, a = h("textarea", { value: b.name + ", built " + when(b.created) + "\n" + (b.warnings.length ? "- " + b.warnings.join("\n- ") : "Nothing to check.") });
    document.body.appendChild(a); a.select(); document.execCommand("copy"); a.remove(); t.textContent = "Copied"; }, ".grow"), btn("Technical log", openLog, ".grow")));
}

// ---------- Colors and timing ----------
function stepper(k, label) {
  var set = function (d) { save(TIMES[k][0], Math.max(TIMES[k][2], Math.min(120, time(k) + d * (k === "gap" ? 5 : 1)))); draw(); };
  return h("div.stepper", null, h("span.grow", null, label), h("button.btn.icon", { "data-k": "less-" + k, "aria-label": "Less: " + label, onclick: function () { set(-1); } }, icon(MINUS)), h("span.v", null, time(k) + " s"), h("button.btn.icon", { "data-k": "more-" + k, "aria-label": "More: " + label, onclick: function () { set(1); } }, icon(PLUS)));
}
function drawColors(v) {
  var pickLab = function (k) {
    var lab = labelOf(k), s = h("select", { "data-k": "lab-" + k, "aria-label": KIND_NAME[k], onchange: function () { save("sc-lab-" + k, s.value); draw(); } }, k === "gap" ? new Option("Default", "") : null, LABELS.map(function (l) { return new Option(l, l); }));
    s.value = lab; s.style.background = lab ? tone(lab) : "#d4d4da"; return s;
  };
  var pre = time("pre"), mid = 6, tail = time("tail"), sum = pre + mid + tail, part = function (w, t, bg) { return h("span", { style: { width: w / sum * 100 + "%", background: bg, overflow: "hidden", textAlign: "center", borderLeft: "2px solid var(--bar)" } }, t); };
  var clash = SC_KINDS.filter(function (k) { return k[0] !== "red" && k[0] !== "gap" && labelOf(k[0]) === labelOf("red"); });
  page(v, S.colorsFrom === "settings" ? back("Settings", "settings") : back("Build", "build"), h("h1", null, "Colors and timing"),
    h("div", { style: { display: "flex", height: "34px", lineHeight: "34px", borderRadius: "5px", overflow: "hidden", color: "var(--dark)", fontWeight: 600, whiteSpace: "nowrap" } }, part(pre, pre ? pre + " s" : "", "#d4d4da"), part(mid, "Marker to kill", tone(labelOf("kill"))), part(tail, tail > 1 ? tail + " s" : "", "#d4d4da")),
    h("div", null, h("h2", null, "With a script"), stepper("pre", "Start before the marker"), stepper("reach", "Look for a kill for"), stepper("fallback", "Length if nothing is found"), stepper("tail", "Keep after the kill")), h("div.rule"),
    h("div", null, h("h2", null, "Without a script, and extras"), stepper("xpre", "Start before the kill"), stepper("xpost", "Keep after the kill"), stepper("xjoin", "Join fights closer than")), h("div.rule"),
    h("div", null, h("h2", null, "Label colors"), h("div.labs", { style: { marginTop: "6px" } }, h("span"), h("span.dim", null, "Main"), h("span.dim", null, "Extra"),
      ["kill", "death", "assist", "mixed", "other", "red", "gap"].map(function (k) { return [h("span", null, KIND_NAME[k]), pickLab(k), KIND_NAME["x_" + k] ? pickLab("x_" + k) : h("span")]; })),
      clash.length ? h("p.soft", { style: { marginTop: "8px" } }, "Red markers share their color with: " + clash.map(function (k) { return k[1].toLowerCase(); }).join(", ") + ".") : null), h("div.rule"),
    h("div", null, h("h2", null, "Timeline"), stepper("gap", "Empty space between videos")), h("p.dim", null, "Changes apply to the next build."));
}

// ---------- Settings ----------
function web(url) { return function () { window.cep.util.openURLInDefaultBrowser(url); }; }
function aboutBox() {
  var u = UPD, line = { source: "Runs from its git folder, so it doesn't update itself.", checking: "Checking\u2026", none: "You're up to date.", downloading: "Downloading " + u.version + "\u2026 " + u.percent + "%",
    ready: run || N.busy ? "Version " + u.version + " is ready. It waits for your build." : "Version " + u.version + " is ready.", error: "The update didn't work. Are you online?" }[u.state] || "";
  return h("div", { id: "about" }, h("div.row", null, h("span.grow", null, h("strong", { style: { display: "block" } }, "League Prep " + VERSION), h("span.dim", { role: "status" }, line)),
      u.state === "ready" ? h("button.btn.small.main", { "data-k": "update", disabled: !!run || N.busy, onclick: installUpdate }, "Restart to update")
        : u.state === "source" ? null : h("button.btn.small", { "data-k": "update", disabled: u.state === "checking" || u.state === "downloading", onclick: checkUpdates }, "Check for updates")),
    h("div.links", null, h("button", { onclick: web(HOME + "/releases") }, "What's new"), h("button", { onclick: web(HOME + "/issues") }, "Report a problem"), h("button", { onclick: web(HOME) }, "GitHub")));
}
function updateMoved() {                                   // only the parts that show it, so nothing you are typing is lost
  var a = document.getElementById("about"); if (a) keepFocus(function () { a.replaceWith(aboutBox()); });
  if (UPD.state === "ready" && !typing()) draw();
}
function drawSettings(v) {
  var out = h("p.soft", { style: { whiteSpace: "pre-wrap" } }), field = function (id, label, def) { return h("div.field", null, h("label", { htmlFor: id }, label), h("input", { type: "text", id: id, value: load(id, def), onchange: function () { save(id, this.value.trim()); } })); };
  page(v, h("h1", null, "Settings"), settingsRow(), h("div.rule"), h("div", null, h("h2", null, "Setup"), h("p.dim", null, "Only needed if a build won\u2019t start")), field("py", "Python", ownPython()), field("ffdir", "ffmpeg folder", ownFfmpeg()),
    h("div.row", null, btn("Test the setup", function () {
      out.textContent = "Testing…";
      cp.execFile(load("py", ownPython()), ["-c", "import cv2, numpy, zstandard; print('ok')"], { cwd: REPO }, function (e, so, se) {
        var ff = path.join(load("ffdir", ownFfmpeg()), "ffmpeg.exe");
        host("sc_project").then(function (r) { out.textContent = [e ? "Python: not working. " + String(se || e.message).split("\n").slice(-2).join(" ") : "Python: working", "ffmpeg: " + (fs.existsSync(ff) ? "found" : "not found at " + ff), "Premiere: " + (r.indexOf("OK") === 0 ? "connected" : r)].join("\n"); });
      });
    })), out, setupBox(), h("div.rule"), aboutBox());
}

window.addEventListener("keydown", function (e) {
  var d = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (!d || e.ctrlKey || e.altKey || e.shiftKey || e.metaKey || typing() || !document.querySelector(".cuts")) return;
  e.preventDefault(); move(d, 120);
  var on = document.querySelector(".item.on"); if (on) on.focus({ preventScroll: true });
});
window.addEventListener("resize", function () { if (S.view === "build" && !typing()) draw(); });
if (!startUpdates(REPO, updateMoved, function () { return !!run || N.busy || SETUP.busy; })) {
readBuilds();
if (["cuts", "build", "built", "log"].indexOf(S.view) < 0) S.view = "build";
draw();
log("panel " + VERSION + " loaded, repo=" + REPO);
}
