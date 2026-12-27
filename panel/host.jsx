// Premiere-side (ExtendScript) half of the KDA Markers panel.
// Every function returns a plain string; errors come back as "ERR: ...".
// Markers this panel creates carry TAG at the start of their comment, and only those are ever removed.

var KDA_TAG = "[KDA]";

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

function kda_removeTagged(markers) {
    var n = 0, m = markers.getFirstMarker(), del = [];
    while (m) {
        if (m.comments && m.comments.indexOf(KDA_TAG) === 0) del.push(m);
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
        return "OK removed=" + kda_removeTagged(pi.getMarkers());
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


// ---- Script Cut (scriptcut.py builds the XML + plan; these functions put it into the project) ----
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

// Imports the XML into a temporary bin, then sorts what it created into Games / DaVinci / Sequences.
// Returns "OK <cut sequence nodeId>\t<davinci sequence nodeId>\t<games moved>".
function sc_import(xmlPath, cutName, dvName, gamesBin) {
    try {
        if (sc_byName(cutName)) return "ERR: \"" + cutName + "\" is already in this project";
        var root = app.project.rootItem;
        var bGames = sc_bin(root, gamesBin), bSeq = sc_bin(root, "Sequences");
        var bDV = dvName ? sc_bin(root, "DaVinci") : null;
        var tmpName = "_scriptcut_import";
        var tmp = sc_bin(root, tmpName);
        if (!app.project.importFiles([xmlPath], true, tmp, false)) return "ERR: Premiere refused to import " + xmlPath;
        var items = [];
        sc_walk(tmp, function (c) { items.push(c); });
        var cutId = "", dvId = "", games = 0;
        for (var i = 0; i < items.length; i++) {
            var it = items[i];
            if (it.type === ProjectItemType.BIN) continue;
            var isSeq = false;
            try { isSeq = it.isSequence(); } catch (e0) {}
            if (isSeq) {
                if (it.name === cutName) { it.moveBin(bSeq); cutId = it.nodeId; }
                else if (bDV && it.name === dvName) { it.moveBin(bDV); dvId = it.nodeId; }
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
        return "OK " + cutId + "\t" + dvId + "\t" + games;
    } catch (e) { return "ERR: " + e; }
}

// Clip markers on every project item whose media is mediaPath. lines: "t\tname\tcomment\tcolorIndex"
// Clip markers on the footage. lines: "t\tdur\tname\tcomment\tcolorIndex\ttag"; tags: "|"-separated,
// markers whose comment starts with one of them are replaced (other markers are never touched).
function sc_clipmarkers(mediaPath, data, tags, gamesBin) {
    try {
        var want = sc_norm(mediaPath), added = 0, removed = 0, tl = tags.split("|");
        var lines = decodeURIComponent(data).split("\n"), own = [], all = [], bin = null, r = app.project.rootItem.children;
        for (var b = 0; b < r.numItems; b++) if (r[b].type === ProjectItemType.BIN && r[b].name === gamesBin) bin = r[b];
        function collect(root, list) {
            sc_walk(root, function (pi) {
                if (pi.type !== ProjectItemType.CLIP) return;
                var p = "";
                try { p = pi.getMediaPath(); } catch (e0) {}
                if (p && sc_norm(p) === want) list.push(pi);
            });
        }
        if (bin) collect(bin, own);
        // Premiere reuses footage that is already in the project. Then an earlier build shares these clips:
        // remove nothing, only add the markers that are missing.
        var shared = own.length === 0;
        if (shared) { collect(app.project.rootItem, all); own = all; }
        if (!own.length) return "ERR: no project item uses " + mediaPath;
        for (var n = 0; n < own.length; n++) {
            var markers = own[n].getMarkers(), m = markers.getFirstMarker(), del = [], have = {};
            while (m) {
                have[m.start.seconds.toFixed(1) + m.name + m.comments] = 1;
                for (var k = 0; k < tl.length; k++) if (m.comments && m.comments.indexOf(tl[k]) === 0) { del.push(m); break; }
                m = markers.getNextMarker(m);
            }
            if (!shared) for (var d = 0; d < del.length; d++) { markers.deleteMarker(del[d]); removed++; }
            for (var i = 0; i < lines.length; i++) {
                if (!lines[i]) continue;
                var f = lines[i].split("\t"), t = parseFloat(f[0]), dur = parseFloat(f[1]) || 0, text = f[5] + " " + f[3];
                if (shared && (have[t.toFixed(1) + f[2] + text] || have[(t - 0.05).toFixed(1) + f[2] + text] || have[(t + 0.05).toFixed(1) + f[2] + text])) continue;
                var mk = markers.createMarker(t);
                mk.name = f[2];
                mk.comments = text;
                if (dur > 0) mk.end = t + dur;
                try { mk.setColorByIndex(parseInt(f[4], 10)); } catch (ce) {}
                added++;
            }
        }
        return "OK items=" + own.length + " removed=" + removed + " added=" + added + (shared ? " (shared footage)" : "");
    } catch (e) { return "ERR: " + e; }
}

// Imports audio files into the Voiceover bin, skipping ones already there. data: one path per line.
// Same file reached over two paths (one folder can be a link to the other) counts as the same: compare project\\folder\\file.
function sc_tail(p) { return sc_norm(p).split(/[\\\/]/).slice(-3).join("/"); }
function sc_vo(data) {
    try {
        var bin = sc_bin(app.project.rootItem, "Voiceover"), have = {}, todo = [];
        sc_walk(bin, function (pi) { try { have[sc_tail(pi.getMediaPath())] = 1; } catch (e0) {} });
        var lines = decodeURIComponent(data).split("\n");
        for (var i = 0; i < lines.length; i++) if (lines[i] && !have[sc_tail(lines[i])]) todo.push(lines[i]);
        if (todo.length) app.project.importFiles(todo, true, bin, false);
        return "OK imported=" + todo.length + " already=" + (lines.length - todo.length);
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
function sc_goto(seqName, clipName, prefix) {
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
        seq.setPlayerPosition(String(hit.start.ticks));
        return "OK " + hit.start.seconds;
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
