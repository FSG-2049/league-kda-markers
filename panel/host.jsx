// Premiere-side (ExtendScript) half of the League Prep panel.
// Every function returns a plain string; errors come back as "ERR: ...".
// Markers this panel creates carry a tag at the start of their comment, and only those are ever removed.

var KDA_TAG = "[KDA]", ABILITY_TAG = "[ABILITY]";

function kda_findItem(root, nodeId) {
    for (var i = 0; i < root.children.numItems; i++) {
        var c = root.children[i];
        if (c.nodeId === nodeId) return c;
        if (c.type === ProjectItemType.BIN) {
            var r = kda_findItem(c, nodeId);
            if (r) return r;
        }
    }
    return null;
}

// Selected clips: Project panel selection first, else clips selected in the active sequence.
// Returns lines "nodeId\tmediaPath\tname".
function kda_selected() {
    try {
        var out = [], seen = {};
        var add = function (pi) {
            if (!pi || seen[pi.nodeId]) return;
            var p = pi.getMediaPath ? pi.getMediaPath() : "";
            if (!p) return;
            seen[pi.nodeId] = 1;
            out.push(pi.nodeId + "\t" + p + "\t" + pi.name);
        };
        var sel = app.getCurrentProjectViewSelection ? app.getCurrentProjectViewSelection() : null;
        if (sel) for (var i = 0; i < sel.length; i++) add(sel[i]);
        if (!out.length && app.project.activeSequence) {
            var ts = app.project.activeSequence.getSelection();
            for (var j = 0; j < ts.length; j++) if (ts[j].projectItem) add(ts[j].projectItem);
        }
        return out.join("\n");
    } catch (e) { return "ERR: " + e; }
}

function kda_removeTagged(markers, tag) {                  // tag: KDA_TAG when left out
    var n = 0, m = markers.getFirstMarker(), del = [];
    while (m) {
        if (m.comments && m.comments.indexOf(tag || KDA_TAG) === 0) del.push(m);
        m = markers.getNextMarker(m);
    }
    for (var i = 0; i < del.length; i++) { markers.deleteMarker(del[i]); n++; }
    return n;
}

// data: URI-encoded lines "start\tend\tname\tcomment\tcolorIndex"
function kda_apply(nodeId, data) {
    try {
        var pi = kda_findItem(app.project.rootItem, nodeId);
        if (!pi) return "ERR: clip not found in project";
        var markers = pi.getMarkers();
        var removed = kda_removeTagged(markers);
        var lines = decodeURIComponent(data).split("\n"), added = 0, colorFail = 0;
        for (var i = 0; i < lines.length; i++) {
            if (!lines[i]) continue;
            var f = lines[i].split("\t");
            var mk = markers.createMarker(parseFloat(f[0]));
            mk.name = f[2];
            mk.comments = KDA_TAG + " " + f[3];
            mk.end = parseFloat(f[1]);
            try { mk.setColorByIndex(parseInt(f[4], 10)); } catch (ce) { colorFail++; }
            added++;
        }
        return "OK removed=" + removed + " added=" + added + (colorFail ? " colorFail=" + colorFail : "");
    } catch (e) { return "ERR: " + e; }
}

function kda_clear(nodeId) {
    try {
        var pi = kda_findItem(app.project.rootItem, nodeId);
        if (!pi) return "ERR: clip not found in project";
        return "OK removed=" + (kda_removeTagged(pi.getMarkers()) + kda_removeTagged(pi.getMarkers(), ABILITY_TAG));
    } catch (e) { return "ERR: " + e; }
}

// Adds 3 tagged markers, reads them back, deletes them. Proves the marker API on this Premiere.
function kda_selftest(nodeId) {
    var log = [];
    try {
        var pi = kda_findItem(app.project.rootItem, nodeId);
        if (!pi) return "ERR: clip not found";
        log.push("item: " + pi.name);
        var markers = pi.getMarkers();
        log.push("markers before: " + markers.numMarkers);
        var spec = [[10, 13, "SelfTest Kill", 0], [20, 21.5, "SelfTest Death", 1], [30, 34, "SelfTest Assist", 6]];
        for (var i = 0; i < spec.length; i++) {
            var mk = markers.createMarker(spec[i][0]);
            mk.name = spec[i][2]; mk.comments = KDA_TAG + " selftest"; mk.end = spec[i][1];
            try { mk.setColorByIndex(spec[i][3]); } catch (ce) { log.push("setColorByIndex failed: " + ce); }
        }
        var m = markers.getFirstMarker();
        while (m) {
            if (m.comments && m.comments.indexOf(KDA_TAG) === 0) {
                var col = "?";
                try { col = m.getColorByIndex(); } catch (ge) { col = "getColor failed"; }
                log.push("read back: " + m.name + " start=" + m.start.seconds + " end=" + m.end.seconds + " color=" + col);
            }
            m = markers.getNextMarker(m);
        }
        log.push("removed: " + kda_removeTagged(markers));
        log.push("markers after: " + markers.numMarkers);
        return log.join("\n");
    } catch (e) { log.push("ERR: " + e); return log.join("\n"); }
}


// ---- Cutting (scriptcut.py builds the XML + plan; these functions put it into the project) ----
// Data comes in URI-encoded, one record per line, fields separated by tabs (ExtendScript has no reliable JSON).

function sc_norm(p) { return String(p).replace(/\\/g, "/").toLowerCase(); }

function sc_bin(parent, name) {
    for (var i = 0; i < parent.children.numItems; i++) {
        var c = parent.children[i];
        if (c.type === ProjectItemType.BIN && c.name === name) return c;
    }
    parent.createBin(name);
    for (var j = 0; j < parent.children.numItems; j++) {
        var d = parent.children[j];
        if (d.type === ProjectItemType.BIN && d.name === name) return d;
    }
    return null;
}

function sc_walk(root, fn) {
    for (var i = 0; i < root.children.numItems; i++) {
        var c = root.children[i];
        fn(c);
        if (c.type === ProjectItemType.BIN) sc_walk(c, fn);
    }
}

// Imports the XML into a temporary bin, then sorts what it created into Games / Sequences (a second sequence into otherBin).
// Returns "OK <cut sequence nodeId>\t<second sequence nodeId>\t<games moved>".
function sc_import(xmlPath, cutName, gamesBin, otherName, otherBin) {
    try {
        if (sc_byName(cutName)) return "ERR: \"" + cutName + "\" is already in this project";
        var root = app.project.rootItem;
        var bGames = sc_bin(root, gamesBin), bSeq = sc_bin(root, "Sequences");
        var bOther = otherName ? sc_bin(root, otherBin) : null;
        var tmpName = "_scriptcut_import";
        var tmp = sc_bin(root, tmpName);
        if (!app.project.importFiles([xmlPath], true, tmp, false)) return "ERR: Premiere refused to import " + xmlPath;
        var items = [];
        sc_walk(tmp, function (c) { items.push(c); });
        var cutId = "", otherId = "", games = 0;
        for (var i = 0; i < items.length; i++) {
            var it = items[i];
            if (it.type === ProjectItemType.BIN) continue;
            var isSeq = false;
            try { isSeq = it.isSequence(); } catch (e0) {}
            if (isSeq) {
                if (it.name === cutName) { it.moveBin(bSeq); cutId = it.nodeId; }
                else if (bOther && it.name === otherName) { it.moveBin(bOther); otherId = it.nodeId; }
                else it.moveBin(bSeq);
            } else {
                it.moveBin(bGames); games++;
            }
        }
        // remove the now-empty temporary bins (only if empty)
        var bins = [];
        sc_walk(tmp, function (c) { if (c.type === ProjectItemType.BIN) bins.push(c); });
        for (var b = bins.length - 1; b >= 0; b--) if (bins[b].children.numItems === 0) bins[b].deleteBin();
        if (tmp.children.numItems === 0) tmp.deleteBin();
        if (bGames.children.numItems === 0) bGames.deleteBin();   // all footage was already in the project
        return "OK " + cutId + "\t" + otherId + "\t" + games;
    } catch (e) { return "ERR: " + e; }
}

function sc_byName(name) {
    for (var i = 0; i < app.project.sequences.numSequences; i++)
        if (app.project.sequences[i].name === name) return app.project.sequences[i];
    return null;
}

// "OK <project path>\t<sequence name>\t<sequence name>..."
function sc_project() {
    try {
        var out = [app.project.path || ""];
        for (var i = 0; i < app.project.sequences.numSequences; i++) out.push(app.project.sequences[i].name);
        return "OK " + out.join("\t");
    } catch (e) { return "ERR: " + e; }
}

// Names of every piece on the first video track, to check that each cut arrived.
function sc_pieces(seqName) {
    try {
        var seq = sc_byName(seqName);
        if (!seq) return "ERR: sequence not found";
        var clips = seq.videoTracks[0].clips, out = [];
        for (var i = 0; i < clips.numItems; i++) out.push(clips[i].name);
        return "OK " + out.join("\t");
    } catch (e) { return "ERR: " + e; }
}

// Opens the sequence and moves the playhead to a cut. Found by its clip name ("G7 3 ASSIST"), so it still works after
// the editor moved things around; "G7 3 " (prefix) is tried next in case only the kind in the name differs.
// plus: seconds after the start of the cut (before it when negative).
function sc_goto(seqName, clipName, prefix, plus) {
    try {
        var seq = sc_byName(seqName);
        if (!seq) return "ERR: nosequence";
        var hit = null;
        for (var t = 0; t < seq.videoTracks.numTracks && !(hit && hit.name === clipName); t++) {
            var clips = seq.videoTracks[t].clips;
            for (var i = 0; i < clips.numItems; i++) {
                var c = clips[i];
                if (c.name === clipName) { hit = c; break; }
                if (!hit && c.name.indexOf(prefix) === 0) hit = c;
            }
        }
        if (!hit) return "ERR: nocut";
        var act = app.project.activeSequence;
        if (!act || act.sequenceID !== seq.sequenceID) app.project.openSequence(seq.sequenceID);
        var at = new Time();
        at.seconds = Math.max(0, hit.start.seconds + (parseFloat(plus) || 0));
        seq.setPlayerPosition(String(parseFloat(plus) ? at.ticks : hit.start.ticks));
        return "OK " + at.seconds;
    } catch (e) { return "ERR: " + e; }
}

// Same for builds that only added markers: find the moment on the active timeline.
function sc_gotoMedia(mediaPath, seconds) {
    try {
        var seq = app.project.activeSequence, want = sc_norm(mediaPath), t = parseFloat(seconds);
        if (!seq) return "ERR: nosequence";
        for (var v = 0; v < seq.videoTracks.numTracks; v++) {
            var clips = seq.videoTracks[v].clips;
            for (var i = 0; i < clips.numItems; i++) {
                var c = clips[i], p = "";
                try { p = c.projectItem.getMediaPath(); } catch (e0) {}
                if (!p || sc_norm(p) !== want || t < c.inPoint.seconds || t >= c.outPoint.seconds) continue;
                var at = new Time();
                at.seconds = c.start.seconds + t - c.inPoint.seconds;
                seq.setPlayerPosition(String(at.ticks));
                return "OK " + at.seconds;
            }
        }
        return "ERR: nocut";
    } catch (e) { return "ERR: " + e; }
}

// K/D/A markers by file path. Imports the video into Games when the project doesn't have it. data "" = only remove.
function kda_applyPath(mediaPath, data) {
    try {
        var want = sc_norm(mediaPath), items = [];
        var look = function () {
            sc_walk(app.project.rootItem, function (pi) {
                if (pi.type !== ProjectItemType.CLIP) return;
                var p = "";
                try { p = pi.getMediaPath(); } catch (e0) {}
                if (p && sc_norm(p) === want) items.push(pi);
            });
        };
        look();
        if (!items.length && data) {
            app.project.importFiles([mediaPath], true, sc_bin(app.project.rootItem, "Games"), false);
            look();
        }
        if (!items.length) return "ERR: this video is not in the open project";
        var out = "";
        for (var i = 0; i < items.length; i++) out = data ? kda_apply(items[i].nodeId, data) : kda_clear(items[i].nodeId);
        return out;
    } catch (e) { return "ERR: " + e; }
}

// Ability markers on the footage, by file path. gamesBin: the bin of this build; footage that was in the project already is used
// where it is. Premiere is slow with markers, so the panel does both in small steps to keep Premiere responsive.
function ab_items(mediaPath, gamesBin) {
    var want = sc_norm(mediaPath), items = [], bin = null, r = app.project.rootItem.children;
    for (var b = 0; b < r.numItems; b++) if (r[b].type === ProjectItemType.BIN && r[b].name === gamesBin) bin = r[b];
    var look = function (root) {
        sc_walk(root, function (pi) {
            if (pi.type !== ProjectItemType.CLIP) return;
            var p = "";
            try { p = pi.getMediaPath(); } catch (e0) {}
            if (p && sc_norm(p) === want) items.push(pi);
        });
    };
    if (bin) look(bin);
    if (!items.length) look(app.project.rootItem);
    return items;
}
// data: lines "t\tname\tcomment\tcolorIndex". Stops after about half a second; added: how many of the lines it did.
function ab_apply(mediaPath, data, gamesBin) {
    try {
        var items = ab_items(mediaPath, gamesBin), lines = decodeURIComponent(data).split("\n"), t0 = new Date().getTime(), j = 0, sets = [];
        if (!items.length) return "ERR: this video is not in the open project";
        for (var i = 0; i < items.length; i++) sets.push(items[i].getMarkers());
        for (; j < lines.length && (!j || new Date().getTime() - t0 < 500); j++) {
            var f = lines[j].split("\t");
            for (var k = 0; k < sets.length; k++) {
                var mk = sets[k].createMarker(parseFloat(f[0]));
                mk.name = f[1];
                mk.comments = ABILITY_TAG + " " + f[2];
                try { mk.setColorByIndex(parseInt(f[3], 10)); } catch (ce) {}
            }
        }
        return "OK added=" + j + " ms=" + (new Date().getTime() - t0);
    } catch (e) { return "ERR: " + e; }
}
// Removes the ability markers that aren't in data (lines as above, or empty) for about half a second. left: how many still have to go,
// so call it until that is 0. have: the lines whose marker is there already.
function ab_clear(mediaPath, gamesBin, data) {
    try {
        var items = ab_items(mediaPath, gamesBin), del = [], have = [], n = 0, t0 = new Date().getTime(), want = {};
        if (!items.length) return "ERR: this video is not in the open project";
        var lines = data && items.length === 1 ? decodeURIComponent(data).split("\n") : [];
        for (var j = 0; j < lines.length; j++) { var f = lines[j].split("\t"); want[Math.round(parseFloat(f[0]) * 20) + f[1]] = [j, ABILITY_TAG + " " + f[2], f[3]]; }
        for (var i = 0; i < items.length; i++) {
            var markers = items[i].getMarkers(), m = markers.getFirstMarker();
            while (m) {
                if (m.comments && m.comments.indexOf(ABILITY_TAG) === 0) {
                    var at = Math.round(m.start.seconds * 20), w = want[at + m.name] || want[(at - 1) + m.name] || want[(at + 1) + m.name], color = null;
                    try { color = String(m.getColorByIndex()); } catch (ce) {}
                    if (w && !w[3] && w[1] === m.comments && (color === null || color === w[2])) { w[3] = true; have.push(w[0]); }
                    else del.push([markers, m]);
                }
                m = markers.getNextMarker(m);
            }
        }
        var t1 = new Date().getTime();
        while (n < del.length && (!n || new Date().getTime() - t1 < 500)) { var d = del[del.length - 1 - n]; d[0].deleteMarker(d[1]); n++; }
        return "OK removed=" + n + " left=" + (del.length - n) + " ms=" + (t1 - t0) + "+" + (new Date().getTime() - t1) + " have=" + have.join(",");
    } catch (e) { return "ERR: " + e; }
}
