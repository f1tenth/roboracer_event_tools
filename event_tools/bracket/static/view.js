/* RoboRacer bracket viewer: the Bracket, Schedule and Standings views of one bracket,
 * read-only by default, with the result-entry dialog as an option. Needs engine.js
 * (global RRCore) loaded first, and bracket.css for its looks. Everything it draws lives
 * inside the element it is mounted in, under the class "rrb".
 *
 * Interface
 * ---------
 *   var view = RRBracket.mount(element, options)
 *
 *   options.data       {title, bracket, teams}, required.
 *                        title    shown in the page layout's top bar
 *                        bracket  the parsed bracket.json
 *                        teams    teams.json's "teams" list (id, name, members)
 *   options.layout     "embed" (default): the standings, then the bracket and schedule under
 *                      a "Bracket" sub-heading, for a page that has its own heading.
 *                      "page": full screen, a top bar with title, date and three tabs
 *                      (#bracket, #schedule, #standings in the address).
 *   options.fullscreenHref   embed layout: link to the full-screen page, e.g. "bracket.html".
 *   options.headingLevel     embed layout: level of the "Bracket" sub-heading (default 3).
 *   options.editable   false (default). true: clicking a race opens the result-entry dialog
 *                      (the place buttons of the draft), and every change calls onChange.
 *   options.onChange   function (results), called after each change in edit mode. results is
 *                      in bracket.json form: race id -> list of heats, each a list of team ids
 *                      in finishing order. A heat not complete is [] (places entered for it
 *                      stay in the dialog until it is complete); races with nothing complete
 *                      are left out.
 *   options.live       read the results sheet (default: true unless editable).
 *   options.check      show the organizer check panel (default: "?check" in the address).
 *   options.pollMs     tests only: poll interval in milliseconds, without the 15 s minimum.
 *
 *   view.update(data)  redraw with new data, keeping the open tab; restarts the sheet reading.
 *   view.results()     the current results in bracket.json form.
 *   view.scheduleCsv(), view.standingsCsv()   the draft's two CSV exports, as text.
 *   view.destroy()     stop reading the sheet and empty the element.
 *
 *   RRBracket.toState(data), RRBracket.parseCSV(text), RRBracket.readSheet(text, ctx) and
 *   RRBracket.csvUrl(link) are the pure parts, exposed for tests and the Event Manager.
 *
 * Live results
 * ------------
 * When bracket.results_source.csv_url is set and frozen is not true, the viewer fetches that
 * address (a Google Sheets share link is turned into its CSV export address) every
 * refresh_seconds (default 60, never below 15) with up to 10% random jitter, never while the
 * tab is hidden. It makes no other request. A failed read keeps the last good results; the
 * public sees a quiet "could not update" note, the check view the reason.
 *
 * Sheet layout: a header row "Race, Shown as, Heat, 1st, 2nd, ..." and one more header cell
 * "bracket:<code>" (RRCore.structureCode of the structure and the seeds), then one row per
 * heat. Columns are found by their header, unknown columns and blank rows are ignored, and
 * "Shown as" is for people only. A sheet whose code differs is ignored entirely. A row counts
 * only when every place the race uses holds a team name of this bracket, the names are
 * distinct, and all of them are cars of that race as the engine resolves it; place cells past
 * the race's number of cars are ignored, and a row whose places are all empty is a heat not
 * run yet. A sheet that is read replaces the results stored in bracket.json.
 */
var RRBracket = (function () {
  'use strict';

  var Core = RRCore;
  var SIDE = { W: 'Winners', L: 'Losers', LF: 'Losers final', GF: 'Grand final' };
  var MEDALS = ['🥇', '🥈', '🥉'];
  var MIN_REFRESH = 15, DEFAULT_REFRESH = 60;
  var PAGE_TABS = [['bracket', 'Bracket'], ['schedule', 'Schedule'], ['standings', 'Standings']];
  var EMBED_TABS = [['bracket', 'Bracket'], ['schedule', 'Schedule']];
  var count = 0;

  /* ---------- small helpers ---------- */
  function esc(s) { return Core.escHtml(s); }
  function ord(n) { var s = ['th', 'st', 'nd', 'rd'], v = n % 100; return n + (s[(v - 20) % 10] || s[v] || s[0]); }
  function num(v, d) { var n = Number(v); return isNaN(n) || n <= 0 ? d : n; }
  function trim(s) { return String(s == null ? '' : s).trim(); }
  function looseName(s) { return trim(s).replace(/\s+/g, ' ').toLowerCase(); }
  function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
  function rotate(arr, by) { var k = arr.length ? by % arr.length : 0; return arr.slice(k).concat(arr.slice(0, k)); }

  /* ---------- bracket.json -> engine state ---------- */
  function fileToMaps(res) {
    var out = {};
    if (!res || typeof res !== 'object') return out;
    Object.keys(res).forEach(function (rid) {
      var heats = res[rid];
      if (!Array.isArray(heats)) return;
      out[String(rid).toUpperCase()] = heats.map(function (heat) {
        var m = {};
        (Array.isArray(heat) ? heat : []).forEach(function (tid, i) {
          tid = String(tid);
          if (!has(m, tid)) m[tid] = i + 1;
        });
        return m;
      });
    });
    return out;
  }

  function toState(data) {
    data = data && typeof data === 'object' ? data : {};
    var b = data.bracket && typeof data.bracket === 'object' ? data.bracket : {};
    var info = {};
    (Array.isArray(data.teams) ? data.teams : []).forEach(function (t) {
      if (t && t.id != null && !has(info, String(t.id))) info[String(t.id)] = t;
    });
    var scores = b.scores && typeof b.scores === 'object' ? b.scores : {};
    var seen = {}, teams = [];
    (Array.isArray(b.seeds) ? b.seeds : []).forEach(function (id) {
      id = String(id);
      if (has(seen, id)) return;
      seen[id] = true;
      var t = has(info, id) ? info[id] : {};
      teams.push({
        id: id,
        name: t.name != null && String(t.name) !== '' ? String(t.name) : id,
        score: has(scores, id) && scores[id] != null ? scores[id] : '',
        members: Array.isArray(t.members) ? t.members.map(String).filter(Boolean) : []
      });
    });
    var tm = b.timing && typeof b.timing === 'object' ? b.timing : {};
    var src = b.results_source && typeof b.results_source === 'object' ? b.results_source : {};
    var refresh = Number(src.refresh_seconds);
    return {
      event: {
        name: String(data.title || b.title || 'Bracket'),
        date: String(tm.date || ''),
        start: String(tm.start || '10:00'),
        raceMin: num(tm.raceMin, 10),
        heatMin: num(tm.heatMin, num(tm.raceMin, 10)),
        clock: String(tm.clock) === '24' ? '24' : '12',
        breaks: (Array.isArray(tm.breaks) ? tm.breaks : []).map(function (x) {
          x = x || {};
          return { after: Math.max(1, parseInt(x.after, 10) || 1), min: num(x.min, 15), label: String(x.label || 'Break') };
        })
      },
      format: Core.normFormat(b.format),
      teams: teams,
      structure: typeof b.structure === 'string' && b.structure.trim() ? b.structure : null,
      order: Array.isArray(b.order) ? b.order.map(String) : null,
      results: fileToMaps(b.results),
      source: {
        csvUrl: trim(src.csv_url),
        refresh: Math.max(MIN_REFRESH, isNaN(refresh) || refresh <= 0 ? DEFAULT_REFRESH : refresh),
        frozen: src.frozen === true
      }
    };
  }

  /* Everything the views need, worked out from the state (the draft's recompute). */
  function derive(state) {
    var n = state.teams.length, races = null, structErrors = null;
    if (state.structure) {
      var parsed = Core.parseText(state.structure);
      var errs = parsed.errors.length ? parsed.errors : Core.validate(parsed.races, n);
      if (errs.length) structErrors = errs; else races = parsed.races;
    }
    if (!races) races = Core.generate(n, state.format);
    var byId = Core.index(races);
    Object.keys(state.results).forEach(function (rid) { if (!byId[rid]) delete state.results[rid]; });
    var order = (state.order && Core.validOrder(state.order, races)) ? state.order.slice() : Core.defaultOrder(races);
    var res = Core.resolve(races, state.teams, state.results, state.format, order);
    res.cleared.forEach(function (rid) { delete state.results[rid]; });
    var sched = Core.schedule(races, order, state.event);
    var slotOf = {};
    sched.items.forEach(function (it) { if (it.type === 'race') slotOf[it.id] = it; });
    var teamById = {}, seedOf = {};
    state.teams.forEach(function (t, i) { teamById[t.id] = t; seedOf[t.id] = i + 1; });
    var nextId = null;
    order.forEach(function (id) {
      var st = res.info[id].status;
      if (!nextId && (st === 'ready' || st === 'partial')) nextId = id;
    });
    return {
      races: races, byId: byId, order: order, res: res, sched: sched, slotOf: slotOf, teamById: teamById, seedOf: seedOf,
      depth: Core.layers(races), structErrors: structErrors, nextId: nextId,
      code: Core.structureCode(races, state.teams.map(function (t) { return t.id; }))
    };
  }

  /* Results in bracket.json form: complete heats as team ids in finishing order. */
  function fileResults(D) {
    var out = {};
    D.order.forEach(function (rid) {
      var r = D.byId[rid], inf = D.res.info[rid];
      if (!r || !inf) return;
      var any = false, heats = inf.heats.map(function (h) {
        if (h.complete) { any = true; return h.order.slice(); }
        return [];
      });
      if (any) out[rid] = heats;
    });
    return out;
  }

  /* ---------- results sheet ---------- */

  /* RFC 4180 CSV: quoted fields, doubled quotes, commas and line breaks inside quotes. */
  function parseCSV(text) {
    text = String(text == null ? '' : text);
    if (text.charCodeAt(0) === 0xFEFF) text = text.slice(1);
    var rows = [], row = [], field = '', quoted = false, i = 0, n = text.length;
    while (i < n) {
      var c = text.charAt(i);
      if (quoted) {
        if (c === '"') {
          if (text.charAt(i + 1) === '"') { field += '"'; i += 2; continue; }
          quoted = false;
        } else field += c;
        i++;
        continue;
      }
      if (c === '"' && field === '') quoted = true;
      else if (c === ',') { row.push(field); field = ''; }
      else if (c === '\r' || c === '\n') {
        if (c === '\r' && text.charAt(i + 1) === '\n') i++;
        row.push(field);
        rows.push(row);
        row = [];
        field = '';
      } else field += c;
      i++;
    }
    if (field !== '' || row.length) { row.push(field); rows.push(row); }
    return rows;
  }

  /* A Google Sheets share link -> its CSV export address; anything else unchanged. */
  function csvUrl(link) {
    var u = trim(link);
    var m = /^https?:\/\/docs\.google\.com\/spreadsheets\/d\/([A-Za-z0-9_-]+)(\/[^?#]*)?(\?[^#]*)?(#.*)?$/.exec(u);
    if (!m) return u;
    var path = m[2] || '', query = m[3] || '', frag = m[4] || '';
    var g = /[?&#]gid=(\d+)/.exec(query + '&' + frag);
    var gid = g ? g[1] : '0';
    if (m[1] === 'e') {
      var p = /^\/([A-Za-z0-9_-]+)\/pubhtml/.exec(path);
      return p ? 'https://docs.google.com/spreadsheets/d/e/' + p[1] + '/pub?output=csv&gid=' + gid + '&single=true' : u;
    }
    if (/^\/(export|gviz|pub)/.test(path)) return u;
    return 'https://docs.google.com/spreadsheets/d/' + m[1] + '/export?format=csv&gid=' + gid;
  }

  function headerColumns(head) {
    var col = { race: -1, heat: -1, places: {}, code: null };
    head.forEach(function (c, j) {
      var l = looseName(c), m;
      if (l === 'race' && col.race < 0) col.race = j;
      else if (l === 'heat' && col.heat < 0) col.heat = j;
      else if ((m = /^(\d+)(st|nd|rd|th)$/.exec(l))) { if (!has(col.places, parseInt(m[1], 10))) col.places[parseInt(m[1], 10)] = j; }
      else if ((m = /^bracket:\s*(\S+)$/.exec(l)) && col.code == null) col.code = m[1];
    });
    return col;
  }

  function teamLookup(teams) {
    var exact = {}, loose = {};
    teams.forEach(function (t) {
      var e = trim(t.name), l = looseName(t.name);
      if (!has(exact, e)) exact[e] = t.id;
      if (!has(loose, l)) loose[l] = t.id;
    });
    return function (name) {
      var e = trim(name), l = looseName(name);
      if (has(exact, e)) return exact[e];
      return has(loose, l) ? loose[l] : null;
    };
  }

  function cell(row, j) { return j >= 0 && j < row.length ? trim(row[j]) : ''; }

  /* The checks one row can pass on its own. Returns {skip} for a heat not run yet. */
  function checkRow(row, rowNo, col, byId, idOf) {
    var rid = cell(row, col.race).toUpperCase(), heatText = cell(row, col.heat);
    var out = { row: rowNo, race: rid, heat: heatText };
    if (!rid) { out.reason = 'No race id in the Race column.'; return out; }
    var r = byId[rid];
    if (!r) { out.reason = 'There is no race ' + rid + ' in this bracket.'; return out; }
    var heat = heatText === '' && r.heats === 1 ? 1 : (/^\d+(\.0+)?$/.test(heatText) ? parseInt(heatText, 10) : NaN);
    if (!(heat >= 1 && heat <= r.heats)) {
      out.reason = (r.heats > 1 ? 'Race ' + rid + ' has heats 1 to ' + r.heats : 'Race ' + rid + ' has one heat') + ', not "' + heatText + '".';
      return out;
    }
    out.heat = heat;
    var names = [], empty = [];
    for (var p = 1; p <= r.slots.length; p++) {
      if (!has(col.places, p)) { out.reason = 'The sheet has no "' + ord(p) + '" column.'; return out; }
      var v = cell(row, col.places[p]);
      names.push(v);
      if (!v) empty.push(ord(p));
    }
    if (empty.length === names.length) { out.skip = true; return out; }
    if (empty.length) { out.reason = 'Not complete: ' + empty.join(', ') + (empty.length > 1 ? ' are' : ' is') + ' empty.'; return out; }
    var ids = [], seen = {};
    for (var k = 0; k < names.length; k++) {
      var id = idOf(names[k]);
      if (!id) { out.reason = '"' + names[k] + '" (' + ord(k + 1) + ') is not a team of this bracket.'; return out; }
      if (has(seen, id)) { out.reason = '"' + names[k] + '" is named twice.'; return out; }
      seen[id] = true;
      ids.push(id);
    }
    out.ids = ids;
    return out;
  }

  /* Read a results sheet (CSV text) against a bracket.
   * ctx = {races, teams (engine teams, seed order), format, order, code}.
   * Returns {results (engine form), counted, dropped: [{row, race, heat, reason}], code,
   * expected, error, mismatch}. With error set, the sheet is not used at all. */
  function readSheet(text, ctx) {
    var rep = { results: {}, counted: 0, dropped: [], code: null, expected: ctx.code, error: null, mismatch: false };
    var rows = parseCSV(text), hi = -1, i;
    for (i = 0; i < rows.length && hi < 0; i++) {
      if (rows[i].some(function (c) { return looseName(c) === 'race'; })) hi = i;
    }
    if (hi < 0) {
      rep.error = 'The sheet has no header row with a "Race" column. Is it shared as "anyone with the link can view"?';
      return rep;
    }
    var col = headerColumns(rows[hi]);
    rep.code = col.code;
    if (!col.code) {
      rep.mismatch = true;
      rep.error = 'The sheet has no "bracket:<code>" cell in its header row, so it cannot be matched to this bracket.';
      return rep;
    }
    if (col.code !== String(ctx.code).toLowerCase()) {
      rep.mismatch = true;
      rep.error = 'The sheet was made for another bracket: its code is bracket:' + col.code + ', this bracket\'s is bracket:' +
        ctx.code + '. The seeds or the structure changed after the sheet was made; make a new sheet.';
      return rep;
    }
    var byId = Core.index(ctx.races), idOf = teamLookup(ctx.teams), nameOf = {}, byRace = {}, taken = {};
    ctx.teams.forEach(function (t) { nameOf[t.id] = t.name; });
    function drop(c, reason) { rep.dropped.push({ row: c.row, race: c.race, heat: c.heat, reason: reason }); }
    for (i = hi + 1; i < rows.length; i++) {
      var row = rows[i];
      if (!row.some(function (c) { return trim(c) !== ''; })) continue;
      var c = checkRow(row, i + 1, col, byId, idOf);
      if (c.skip) continue;
      if (c.reason) { drop(c, c.reason); continue; }
      var key = c.race + ':' + c.heat;
      if (has(taken, key)) { drop(c, 'Race ' + c.race + ' heat ' + c.heat + ' is already on row ' + taken[key] + '.'); continue; }
      taken[key] = c.row;
      (byRace[c.race] = byRace[c.race] || []).push(c);
    }
    /* Cars, in bracket order: who is in a race depends on the rows of the races before it. */
    var results = {};
    (Core.topo(ctx.races) || []).forEach(function (r) {
      var list = byRace[r.id];
      if (!list) return;
      var inf = Core.resolve(ctx.races, ctx.teams, results, ctx.format, ctx.order).info[r.id];
      list.forEach(function (c) {
        if (!inf.known) { drop(c, 'The cars of race ' + r.id + ' are not known yet: a result before it is missing or did not count.'); return; }
        var out = c.ids.filter(function (id) { return inf.entrants.indexOf(id) < 0; });
        if (out.length) { drop(c, '"' + nameOf[out[0]] + '" is not in race ' + r.id + '.'); return; }
        var arr = results[r.id] = results[r.id] || [];
        while (arr.length < r.heats) arr.push({});
        var m = {};
        c.ids.forEach(function (id, k) { m[id] = k + 1; });
        arr[c.heat - 1] = m;
        rep.counted++;
      });
    });
    rep.results = results;
    rep.dropped.sort(function (a, b) { return a.row - b.row; });
    return rep;
  }

  /* ---------- the view ---------- */
  function mount(element, options) {
    if (!element) throw new Error('RRBracket.mount: no element');
    var opts = options || {};
    var uidp = 'rrb' + (++count) + '-';
    var layout = opts.layout === 'page' ? 'page' : 'embed';
    var editable = opts.editable === true;
    var liveOn = opts.live != null ? !!opts.live : !editable;
    var checkOn = opts.check != null ? !!opts.check : /[?&]check(=|&|$)/.test(String(window.location.search || ''));
    var root = element, state, D;
    var ui = { tab: 'bracket', modal: null, toast: null };
    var live = { timer: null, waiting: false, busy: false, lastOk: null, lastFail: null, error: null, report: null, updates: 0, url: '' };
    var toastTimer = null, wireTimer = null, litTeam = null, alive = true;

    root.classList.add('rrb');
    root.classList.add(layout === 'page' ? 'rrb-page' : 'rrb-embed');

    function setData(data) {
      state = toState(data);
      D = derive(state);
      live.url = csvUrl(state.source.csvUrl);
    }

    /* ---------- labels ---------- */
    function time(min) { return Core.fmtTime(min, state.event.clock); }
    function clockOf(date) { return time(date.getHours() * 60 + date.getMinutes()); }
    function raceNo(r) {
      var it = D.slotOf[r.id];
      if (!it) return '';
      return r.heats > 1 ? it.n0 + '–' + it.n1 : String(it.n0);
    }
    function raceTitle(r) { return (r.heats > 1 ? 'Races ' : 'Race ') + raceNo(r); }
    function srcLabel(slot) {
      if (slot.seed != null) return 'Seed ' + slot.seed;
      var src = D.byId[slot.from];
      if (!src) return '';
      if (src.heats > 1 && slot.place === 1) return 'Winner of ' + raceNo(src);
      return ord(slot.place) + ' of race ' + raceNo(src);
    }
    function stage(r, h) {
      var s = r.side === 'W' ? 'Winners' + (r.round ? ' R' + r.round : '') : SIDE[r.side];
      return s + (r.heats > 1 && h != null ? ' ' + (h + 1) + '/' + r.heats : '');
    }
    function teamName(tid) { var t = D.teamById[tid]; return t ? (t.name || 'Unnamed') : '?'; }
    /* True when this finishing place keeps the team on its side of the bracket. */
    function advances(r, place) {
      var d = D.res.consumers[r.id + ':' + place];
      if (!d) return r.side === 'GF';
      var to = D.byId[d];
      return !(r.side === 'W' && to && (to.side === 'L' || to.side === 'LF'));
    }

    /* ---------- live status ---------- */
    function liveActive() { return liveOn && !!state.source.csvUrl && !state.source.frozen; }
    function liveNote() {
      if (!liveActive()) return '';
      if (live.error && live.lastFail && (!live.lastOk || live.lastFail > live.lastOk)) {
        return '<span class="rrb-note rrb-quiet-warn" data-rrb-live="failed">Could not update' +
          (live.lastOk ? ' · last update ' + esc(clockOf(live.lastOk)) : '') + '</span>';
      }
      if (live.lastOk) return '<span class="rrb-note" data-rrb-live="ok"><i class="rrb-dot"></i>Live · updated ' + esc(clockOf(live.lastOk)) + '</span>';
      return '<span class="rrb-note" data-rrb-live="waiting"><i class="rrb-dot"></i>Live results</span>';
    }

    function checkPanel() {
      if (!checkOn) return '';
      var items = [];
      var src = state.source;
      items.push('<li class="rrb-li">This bracket\'s sheet code: <code class="rrb-code">bracket:' + esc(D.code) + '</code></li>');
      if (!src.csvUrl) items.push('<li class="rrb-li">No results sheet is set: results come from bracket.json.</li>');
      else if (src.frozen) items.push('<li class="rrb-li">Results are frozen: the sheet is not read.</li>');
      else if (!liveOn) items.push('<li class="rrb-li">Reading the sheet is switched off here.</li>');
      else {
        items.push('<li class="rrb-li">Sheet: <span class="rrb-url">' + esc(live.url) + '</span></li>');
        if (live.lastOk) items.push('<li class="rrb-li">Last read ' + esc(clockOf(live.lastOk)) + (live.report && !live.report.error ? ': ' + live.report.counted + ' heat' + (live.report.counted === 1 ? '' : 's') + ' counted' : '') + '.</li>');
        else if (!live.error) items.push('<li class="rrb-li">Not read yet.</li>');
        if (live.error) items.push('<li class="rrb-li rrb-bad" data-rrb-check="error">' + (live.report && live.report.mismatch ? 'Code mismatch. ' : 'Read failed. ') + esc(live.error) + (live.lastFail ? ' (' + esc(clockOf(live.lastFail)) + ')' : '') + '</li>');
      }
      var drops = live.report && !live.report.error ? live.report.dropped : [];
      var table = '';
      if (drops.length) {
        table = '<div class="rrb-sheet"><table class="rrb-table"><thead class="rrb-thead"><tr class="rrb-tr"><th class="rrb-th rrb-num">Row</th><th class="rrb-th">Race</th><th class="rrb-th rrb-num">Heat</th><th class="rrb-th">Not counted because</th></tr></thead><tbody class="rrb-tbody">' +
          drops.map(function (d) {
            return '<tr class="rrb-tr" data-rrb-dropped="' + d.row + '"><td class="rrb-td rrb-num">' + d.row + '</td><td class="rrb-td">' + esc(d.race) + '</td><td class="rrb-td rrb-num">' + esc(d.heat) + '</td><td class="rrb-td">' + esc(d.reason) + '</td></tr>';
          }).join('') + '</tbody></table></div>';
      } else if (live.report && !live.report.error) {
        items.push('<li class="rrb-li">Every filled-in row counted.</li>');
      }
      return '<section class="rrb-check" aria-label="Organizer check"><div class="rrb-check-h">Organizer check</div><ul class="rrb-ul">' + items.join('') + '</ul>' + table + '</section>';
    }

    /* ---------- views ---------- */
    function pageHeader() {
      var ev = state.event;
      var tabs = PAGE_TABS.map(function (t) {
        var on = ui.tab === t[0];
        return '<a class="rrb-tab' + (on ? ' rrb-on' : '') + '" href="#' + t[0] + '"' + (on ? ' aria-current="page"' : '') + '>' + t[1] + '</a>';
      }).join('');
      return '<header class="rrb-top"><div class="rrb-title"><h1 class="rrb-h1">' + esc(ev.name) + '</h1>' + (ev.date ? '<span class="rrb-date">' + esc(ev.date) + '</span>' : '') + '</div>' +
        '<nav class="rrb-tabs" aria-label="Views">' + tabs + '</nav><div class="rrb-status" aria-live="polite">' + liveNote() + '</div></header>';
    }

    function embedHeader() {
      var lvl = Math.min(6, Math.max(2, parseInt(opts.headingLevel, 10) || 3));
      var tabs = EMBED_TABS.map(function (t) {
        var on = ui.tab === t[0];
        return '<button type="button" class="rrb-tab' + (on ? ' rrb-on' : '') + '" data-act="tab" data-tab="' + t[0] + '" aria-pressed="' + on + '">' + t[1] + '</button>';
      }).join('');
      var full = opts.fullscreenHref ? '<a class="rrb-link" href="' + esc(opts.fullscreenHref) + '">Full screen</a>' : '';
      return '<div class="rrb-subhead"><h' + lvl + ' class="rrb-h">Bracket</h' + lvl + '><nav class="rrb-tabs" aria-label="Bracket views">' + tabs + '</nav>' +
        '<div class="rrb-status" aria-live="polite">' + full + '</div></div>';
    }

    function rowHtml(tid, cls, score, label) {
      if (!tid) return '<div class="rrb-row rrb-tbd"><span class="rrb-sd"></span><span class="rrb-nm">' + esc(label) + '</span><span class="rrb-sc"></span></div>';
      var t = D.teamById[tid], tip = 'Seed ' + D.seedOf[tid] + (t && t.score !== '' ? ', qualifying score ' + t.score : '');
      return '<div class="rrb-row' + (cls ? ' ' + cls : '') + '" data-team="' + esc(tid) + '"><span class="rrb-sd" title="' + esc(tip) + '">' + D.seedOf[tid] + '</span><span class="rrb-nm">' + esc(teamName(tid)) + '</span><span class="rrb-sc">' + (score == null ? '' : score) + '</span></div>';
    }

    function match(r, caption) {
      var inf = D.res.info[r.id], it = D.slotOf[r.id], done = inf.status === 'done', rows = '';
      if (r.heats > 1 && inf.known && inf.heats.some(function (h) { return h.complete; })) {
        inf.standings.forEach(function (row, i) {
          var cls = done ? (i === 0 ? 'rrb-win' : (advances(r, i + 1) ? '' : 'rrb-last')) : '';
          rows += rowHtml(row.team, cls, row.pts);
        });
      } else {
        r.slots.forEach(function (slot, i) {
          var tid = inf.entrants[i], p = tid && r.heats === 1 ? inf.heats[0].places[i] : null;
          var cls = done && p ? (p === 1 ? 'rrb-win' : (advances(r, p) ? '' : 'rrb-last')) : '';
          rows += rowHtml(tid, cls, p, srcLabel(slot));
        });
      }
      var cls2 = ['rrb-mt'];
      if (r.heats > 1) cls2.push('rrb-series');
      if (D.nextId === r.id) cls2.push('rrb-next');
      var tip = raceTitle(r) + (it ? ', ' + time(it.start) : '') + (r.heats > 1 ? ', ' + r.heats + ' heats' : '');
      var champ = r.side === 'GF' && D.res.champion ? '<div class="rrb-champ">Champion <strong class="rrb-strong">' + esc(teamName(D.res.champion)) + '</strong></div>' : '';
      return '<div class="' + cls2.join(' ') + '" data-race="' + esc(r.id) + '">' + (caption ? '<span class="rrb-cap">' + esc(caption) + '</span>' : '') + '<span class="rrb-no">' + esc(raceNo(r)) + '</span>' +
        '<article class="rrb-box" role="button" tabindex="0" data-act="open" data-id="' + esc(r.id) + '" title="' + esc(tip) + '" aria-label="' + esc(tip) + (done ? ', finished' : '') + '">' + rows + '</article>' + champ + '</div>';
    }

    function viewBracket() {
      var html = '';
      if (D.structErrors) html += '<div class="rrb-alert" role="alert">The stored bracket does not fit these teams, so a generated one is shown. ' + esc(D.structErrors[0]) + '</div>';
      var W = D.races.filter(function (r) { return r.side === 'W'; });
      var L = D.races.filter(function (r) { return r.side === 'L' || r.side === 'LF'; });
      var GF = D.races.filter(function (r) { return r.side === 'GF'; });
      var useRounds = W.every(function (r) { return r.round > 0; }), cols = [];
      W.forEach(function (r) {
        var c = useRounds ? r.round - 1 : (D.depth[r.id] || 0);
        (cols[c] = cols[c] || []).push(r);
      });
      cols = cols.filter(Boolean);
      var heads = cols.map(function (c, i) { return i === cols.length - 1 && c.length === 1 && cols.length > 1 ? 'Winners final' : 'Round ' + (i + 1); });
      if (GF.length) { cols.push(GF); heads.push('Grand final'); }
      if (cols.length) {
        html += '<section class="rrb-bk"><div class="rrb-scroll" data-cv="w"><div class="rrb-inner"><div class="rrb-bar">' + heads.map(function (h) { return '<span class="rrb-bar-h">' + h + '</span>'; }).join('') + '</div>' +
          '<div class="rrb-cols">' + cols.map(function (c) { return '<div class="rrb-bcol">' + c.map(function (r) { return match(r); }).join('') + '</div>'; }).join('') + '</div>' +
          '<svg class="rrb-wires" aria-hidden="true"></svg></div></div></section>';
      }
      if (L.length) {
        var perRow = Math.max(cols.length, Math.min(L.length, 4));
        html += '<section class="rrb-bk"><div class="rrb-scroll" data-cv="l"><div class="rrb-inner"><div class="rrb-bar rrb-single"><span class="rrb-bar-h">Losers bracket</span></div>' +
          '<div class="rrb-chain" style="--per-row:' + perRow + '">' + L.map(function (r) { return match(r, r.side === 'LF' ? 'Losers final' : ''); }).join('') + '</div>' +
          '<svg class="rrb-wires" aria-hidden="true"></svg></div></div></section>';
      }
      if (!html) html = '<p class="rrb-p rrb-muted">The bracket needs at least two seeded teams.</p>';
      return html;
    }

    /* Bracket wires. Each round joins the next through one vertical line, as on Challonge. */
    function drawWires() {
      if (!alive) return;
      var scrolls = root.querySelectorAll('[data-cv]');
      for (var s = 0; s < scrolls.length; s++) {
        var sc = scrolls[s], kind = sc.getAttribute('data-cv');
        var inner = sc.querySelector('.rrb-inner'), svg = sc.querySelector('.rrb-wires');
        var base = inner.getBoundingClientRect(), d = '';
        var geo = function (el) {
          var b = el.querySelector('.rrb-box').getBoundingClientRect(), n = el.querySelector('.rrb-no').getBoundingClientRect();
          return { l: Math.round(n.left - base.left) - 4, r: Math.round(b.right - base.left), y: Math.round((b.top + b.bottom) / 2 - base.top) + 0.5, top: Math.round(el.getBoundingClientRect().top) };
        };
        var list = function (nodes) { var out = []; for (var i = 0; i < nodes.length; i++) out.push(geo(nodes[i])); return out; };
        if (kind === 'w') {
          var cols = inner.querySelectorAll('.rrb-bcol');
          for (var i = 0; i + 1 < cols.length; i++) {
            var A = list(cols[i].querySelectorAll('.rrb-mt')), B = list(cols[i + 1].querySelectorAll('.rrb-mt'));
            if (!A.length || !B.length) continue;
            var xa = Math.max.apply(null, A.map(function (g) { return g.r; }));
            var xb = Math.min.apply(null, B.map(function (g) { return g.l; }));
            var xm = Math.round((xa + xb) / 2) + 0.5;
            var ys = A.concat(B).map(function (g) { return g.y; });
            A.forEach(function (g) { d += 'M' + g.r + ' ' + g.y + 'H' + xm; });
            B.forEach(function (g) { d += 'M' + xm + ' ' + g.y + 'H' + g.l; });
            d += 'M' + xm + ' ' + Math.min.apply(null, ys) + 'V' + Math.max.apply(null, ys);
          }
        } else {
          var items = list(inner.querySelectorAll('.rrb-mt')), prev = null;
          items.forEach(function (g) {
            if (prev && Math.abs(prev.top - g.top) < 30 && g.l > prev.r) {
              var xm2 = Math.round((prev.r + g.l) / 2) + 0.5;
              d += 'M' + prev.r + ' ' + prev.y + 'H' + xm2 + 'V' + g.y + 'H' + g.l;
            }
            prev = g;
          });
        }
        svg.setAttribute('width', inner.scrollWidth);
        svg.setAttribute('height', inner.scrollHeight);
        svg.innerHTML = d ? '<path class="rrb-wire" d="' + d + '"></path>' : '';
      }
    }

    function viewSchedule() {
      var rows = '';
      D.sched.items.forEach(function (it) {
        if (it.type === 'break') {
          rows += '<tr class="rrb-tr rrb-brk"><td class="rrb-td"></td><td class="rrb-td rrb-num">' + time(it.start) + '</td><td class="rrb-td" colspan="2">' + esc(it.label) + '</td></tr>';
          return;
        }
        var r = D.byId[it.id], inf = D.res.info[r.id], firstOpen = -1;
        inf.heats.forEach(function (h, i) { if (firstOpen < 0 && !h.complete) firstOpen = i; });
        for (var h = 0; h < r.heats; h++) {
          var hi = inf.heats[h], cars;
          if (hi.complete) {
            cars = hi.order.map(function (tid, i) { return '<span class="rrb-car"><i class="rrb-i">' + (i + 1) + '</i>' + esc(teamName(tid)) + '</span>'; }).join('');
          } else {
            cars = rotate(r.slots.map(function (_, i) { return i; }), r.heats > 1 ? h : 0).map(function (i) {
              var tid = inf.entrants[i];
              return tid ? '<span class="rrb-car">' + esc(teamName(tid)) + '</span>' : '<span class="rrb-car rrb-tbd">' + esc(srcLabel(r.slots[i])) + '</span>';
            }).join('');
          }
          var cls = ['rrb-tr', 'rrb-click'];
          if (hi.complete) cls.push('rrb-done');
          if (D.nextId === r.id && firstOpen === h) cls.push('rrb-next');
          rows += '<tr class="' + cls.join(' ') + '" data-act="open" data-id="' + esc(r.id) + '" data-heat="' + (h + 1) + '" tabindex="0" role="button"><td class="rrb-td rrb-num"><strong class="rrb-strong">' + (it.n0 + h) + '</strong></td><td class="rrb-td rrb-num">' + time(it.start + h * it.per) + '</td>' +
            '<td class="rrb-td rrb-fit rrb-muted">' + esc(stage(r, h)) + '</td><td class="rrb-td"><div class="rrb-cars">' + cars + '</div></td></tr>';
        }
      });
      return '<div class="rrb-sheet rrb-wide"><table class="rrb-table"><thead class="rrb-thead"><tr class="rrb-tr"><th class="rrb-th rrb-num">Race</th><th class="rrb-th rrb-num">Start</th><th class="rrb-th">Stage</th><th class="rrb-th">Cars</th></tr></thead><tbody class="rrb-tbody">' + rows + '</tbody></table></div>';
    }

    function finishedText(c) {
      var r = D.byId[c.race], inf = D.res.info[c.race], where;
      if (r.side === 'GF' || r.side === 'LF') {
        where = SIDE[r.side];
        if (c.team && r.heats > 1 && inf.standings) inf.standings.forEach(function (row) { if (row.team === c.team) where += ' · ' + row.pts + ' pts'; });
      } else where = 'Out in race ' + raceNo(r);
      return where;
    }

    function viewStandings() {
      var members = state.teams.some(function (t) { return t.members.length > 0; });
      var rows = D.res.classification.map(function (c) {
        var t = c.team ? D.teamById[c.team] : null, podium = c.rank <= 3;
        var medal = '<span class="rrb-medal" aria-hidden="true">' + (podium ? MEDALS[c.rank - 1] : '') + '</span>';
        var name = t ? (podium ? '<strong class="rrb-strong">' + esc(t.name) + '</strong>' : esc(t.name)) : '<span class="rrb-open">Open</span>';
        return '<tr class="rrb-tr' + (podium ? ' rrb-podium' : '') + '" data-rank="' + c.rank + '"' + (c.team ? ' data-team="' + esc(c.team) + '"' : '') + '>' +
          '<td class="rrb-td rrb-place">' + medal + ord(c.rank) + '</td>' +
          '<td class="rrb-td rrb-team">' + name + '</td>' +
          (members ? '<td class="rrb-td rrb-members">' + (t ? esc(t.members.join(', ')) : '') + '</td>' : '') +
          '<td class="rrb-td rrb-num rrb-muted">' + (t ? D.seedOf[c.team] : '') + '</td>' +
          '<td class="rrb-td rrb-muted rrb-fin">' + (t ? esc(finishedText(c)) : '') + '</td></tr>';
      }).join('');
      return '<div class="rrb-sheet rrb-standings"><table class="rrb-table"><thead class="rrb-thead"><tr class="rrb-tr"><th class="rrb-th">Place</th><th class="rrb-th">Team</th>' +
        (members ? '<th class="rrb-th">Team members</th>' : '') + '<th class="rrb-th rrb-num">Seed</th><th class="rrb-th">Finished</th></tr></thead><tbody class="rrb-tbody">' + rows + '</tbody></table></div>';
    }

    function dialog() {
      if (!ui.modal) return '';
      var r = D.byId[ui.modal];
      if (!r) return '';
      var inf = D.res.info[r.id], it = D.slotOf[r.id], edit = editable && inf.known, body = '', any = false;
      for (var h = 0; h < r.heats; h++) {
        var hi = inf.heats[h], n = r.slots.length;
        if (hi.places.some(Boolean)) any = true;
        var items = rotate(r.slots.map(function (_, i) { return i; }), r.heats > 1 ? h : 0).map(function (i) {
          var tid = inf.entrants[i], p = hi.places[i], right = '';
          if (!tid) return '<li class="rrb-li"><span class="rrb-who rrb-muted">' + esc(srcLabel(r.slots[i])) + '</span></li>';
          if (edit) {
            for (var q = 1; q <= n; q++) {
              right += '<button type="button" class="rrb-pbtn' + (p === q ? ' rrb-on' : '') + '" id="' + uidp + 'pb-' + esc(r.id) + '-' + h + '-' + esc(tid) + '-' + q + '" data-act="place" data-heat="' + h + '" data-team="' + esc(tid) + '" data-p="' + q + '" aria-pressed="' + (p === q) + '" aria-label="' + esc(teamName(tid) + ' ' + ord(q)) + '">' + q + '</button>';
            }
          } else if (p) right = '<strong class="rrb-strong">' + ord(p) + '</strong>';
          return '<li class="rrb-li"><span class="rrb-who">' + esc(teamName(tid)) + '</span><span class="rrb-pbtns">' + right + '</span></li>';
        }).join('');
        body += '<div>' + (r.heats > 1 ? '<div class="rrb-heat-h"><span>Heat ' + (h + 1) + '</span><span>' + time(it.start + h * it.per) + '</span></div>' : '') + '<ul class="rrb-entry">' + items + '</ul></div>';
      }
      if (r.heats > 1 && inf.known && inf.heats.some(function (x) { return x.complete; })) {
        body += '<div><div class="rrb-heat-h"><span>Points</span></div><ul class="rrb-entry">' + inf.standings.map(function (row) {
          return '<li class="rrb-li"><span class="rrb-who">' + esc(teamName(row.team)) + '</span><strong class="rrb-strong rrb-num">' + row.pts + '</strong></li>';
        }).join('') + '</ul></div>';
      }
      return '<div class="rrb-overlay" data-act="overlay"><div class="rrb-dialog" role="dialog" aria-modal="true" aria-labelledby="' + uidp + 'dlg-title">' +
        '<div class="rrb-dhead"><h2 class="rrb-h2" id="' + uidp + 'dlg-title">' + esc(raceTitle(r)) + '</h2><span class="rrb-muted">' + esc(stage(r)) + (it ? ' · ' + time(it.start) : '') + '</span></div>' +
        '<div class="rrb-dbody">' + body + '</div><div class="rrb-dfoot">' + (edit && any ? '<button type="button" class="rrb-btn rrb-quiet" data-act="clear-race">Clear</button>' : '<span></span>') +
        '<button type="button" class="rrb-btn rrb-primary" id="' + uidp + 'dlg-done" data-act="close-modal">Done</button></div></div></div>';
    }

    /* ---------- render ---------- */
    var renderQueued = false;
    function scheduleRender() {
      if (renderQueued) return;
      renderQueued = true;
      setTimeout(function () { renderQueued = false; render(); }, 0);
    }

    function render() {
      if (!alive) return;
      var ae = document.activeElement, fid = ae && ae.id && root.contains(ae) ? ae.id : null;
      var keep = {}, scs = root.querySelectorAll('[data-cv]');
      for (var i = 0; i < scs.length; i++) keep[scs[i].getAttribute('data-cv')] = scs[i].scrollLeft;
      var html;
      if (layout === 'page') {
        var view = ui.tab === 'schedule' ? viewSchedule() : ui.tab === 'standings' ? viewStandings() : viewBracket();
        html = pageHeader() + '<main class="rrb-main">' + checkPanel() + view + '</main>';
      } else {
        var note = liveNote();
        html = (note ? '<div class="rrb-livebar">' + note + '</div>' : '') + checkPanel() + viewStandings() + embedHeader() +
          '<div class="rrb-main">' + (ui.tab === 'schedule' ? viewSchedule() : viewBracket()) + '</div>';
      }
      litTeam = null;
      root.innerHTML = html + dialog() + (ui.toast ? '<div class="rrb-toast" role="status">' + esc(ui.toast) + '</div>' : '');
      root.setAttribute('data-rrb-tab', ui.tab);
      root.setAttribute('data-rrb-updates', String(live.updates));
      root.setAttribute('data-rrb-code', D.code);
      scs = root.querySelectorAll('[data-cv]');
      for (i = 0; i < scs.length; i++) { var k = scs[i].getAttribute('data-cv'); if (has(keep, k)) scs[i].scrollLeft = keep[k]; }
      drawWires();
      var target = fid ? document.getElementById(fid) : null;
      if (!target && ui.modal) target = document.getElementById(uidp + 'dlg-done');
      if (target) { try { target.focus({ preventScroll: true }); } catch (e) { /* focus is a nicety */ } }
    }

    /* ---------- edit mode ---------- */
    function toast(msg) {
      ui.toast = msg;
      if (toastTimer) clearTimeout(toastTimer);
      toastTimer = setTimeout(function () { ui.toast = null; scheduleRender(); }, 5000);
      scheduleRender();
    }

    function changed() {
      D = derive(state);
      var cleared = D.res.cleared;
      if (cleared.length) toast('Cleared ' + cleared.length + (cleared.length > 1 ? ' later results. Their cars changed.' : ' later result. Its cars changed.'));
      scheduleRender();
      if (typeof opts.onChange === 'function') {
        try { opts.onChange(fileResults(D)); } catch (e) { if (window.console) window.console.error(e); }
      }
    }

    function setPlace(rid, h, tid, p) {
      var r = D.byId[rid], inf = D.res.info[rid];
      if (!editable || !r || !inf || !inf.known) return;
      var arr = state.results[rid] = state.results[rid] || [];
      while (arr.length < r.heats) arr.push({});
      var map = arr[h];
      if (map[tid] === p) delete map[tid];
      else {
        Object.keys(map).forEach(function (k) { if (map[k] === p) delete map[k]; });
        map[tid] = p;
        /* One car and one place left: fill it in. */
        var missing = inf.entrants.filter(function (e) { return !map[e]; });
        if (missing.length === 1) {
          var usedP = {};
          Object.keys(map).forEach(function (k) { usedP[map[k]] = true; });
          for (var q = 1; q <= inf.entrants.length; q++) if (!usedP[q]) { map[missing[0]] = q; break; }
        }
      }
      changed();
    }

    /* ---------- events ---------- */
    var actions = {
      open: function (el) { ui.modal = el.getAttribute('data-id'); scheduleRender(); },
      'close-modal': function () { ui.modal = null; scheduleRender(); },
      overlay: function (el, e) { if (e.target === el) { ui.modal = null; scheduleRender(); } },
      place: function (el) { setPlace(ui.modal, parseInt(el.getAttribute('data-heat'), 10), el.getAttribute('data-team'), parseInt(el.getAttribute('data-p'), 10)); },
      'clear-race': function () {
        if (!editable || !ui.modal) return;
        delete state.results[ui.modal];
        changed();
      },
      tab: function (el) { ui.tab = el.getAttribute('data-tab') === 'schedule' ? 'schedule' : 'bracket'; scheduleRender(); }
    };

    function onClick(e) {
      var el = e.target && e.target.closest ? e.target.closest('[data-act]') : null;
      if (!el || el.disabled || !root.contains(el)) return;
      var act = el.getAttribute('data-act');
      if (has(actions, act)) actions[act](el, e);
    }
    function onKey(e) {
      if (e.key === 'Escape') { if (ui.modal) { ui.modal = null; scheduleRender(); } return; }
      var t = e.target;
      if ((e.key === 'Enter' || e.key === ' ') && t && t.getAttribute && t.getAttribute('role') === 'button' && t.getAttribute('data-act') === 'open') {
        e.preventDefault();
        actions.open(t);
      }
    }
    /* Point at a team to light it up everywhere in the view. */
    function light(tid) {
      if (tid === litTeam) return;
      litTeam = tid;
      var all = root.querySelectorAll('.rrb-row.rrb-lit');
      for (var i = 0; i < all.length; i++) all[i].classList.remove('rrb-lit');
      if (!tid) return;
      var rows = root.querySelectorAll('.rrb-row[data-team]');
      for (var j = 0; j < rows.length; j++) if (rows[j].getAttribute('data-team') === tid) rows[j].classList.add('rrb-lit');
    }
    function onOver(e) {
      var el = e.target && e.target.closest ? e.target.closest('.rrb-row[data-team]') : null;
      light(el ? el.getAttribute('data-team') : null);
    }
    function onResize() {
      if (wireTimer) clearTimeout(wireTimer);
      wireTimer = setTimeout(drawWires, 80);
    }
    function readHash() {
      var h = String(window.location.hash || '').replace(/^#/, '');
      if (h === 'races') h = 'schedule';
      return PAGE_TABS.some(function (t) { return t[0] === h; }) ? h : 'bracket';
    }
    function onHash() { ui.tab = readHash(); scheduleRender(); }

    root.addEventListener('click', onClick);
    root.addEventListener('keydown', onKey);
    root.addEventListener('mouseover', onOver);
    window.addEventListener('resize', onResize);
    if (layout === 'page') window.addEventListener('hashchange', onHash);
    if (document.fonts && document.fonts.ready && document.fonts.ready.then) document.fonts.ready.then(drawWires, function () {});

    /* ---------- live results ---------- */
    function stopLive() {
      if (live.timer) clearTimeout(live.timer);
      live.timer = null;
      live.waiting = false;
      live.gen = (live.gen || 0) + 1;
    }
    function nextDelay() {
      var every = opts.pollMs > 0 ? Number(opts.pollMs) : state.source.refresh * 1000;
      return every * (1 + Math.random() * 0.1);
    }
    function applySheet(text) {
      var rep = readSheet(text, { races: D.races, teams: state.teams, format: state.format, order: D.order, code: D.code });
      live.report = rep;
      if (rep.error) throw new Error(rep.error);
      state.results = rep.results;
      D = derive(state);
      live.lastOk = new Date();
      live.error = null;
      live.updates++;
    }
    function tick(gen) {
      if (!alive || gen !== live.gen) return;
      live.timer = null;
      if (document.hidden) { live.waiting = true; return; }
      if (!/^https?:\/\//i.test(live.url)) {
        live.error = 'The results address is not a web address (http or https).';
        live.lastFail = new Date();
        scheduleRender();
        return;
      }
      fetch(live.url, { cache: 'no-store', credentials: 'omit', redirect: 'follow' }).then(function (resp) {
        if (!resp.ok) throw new Error('The sheet answered with HTTP ' + resp.status + '.');
        return resp.text();
      }).then(function (text) {
        if (gen !== live.gen) return;
        applySheet(text);
      }).catch(function (err) {
        if (gen !== live.gen) return;
        live.error = err && err.message ? err.message : 'The sheet could not be read.';
        if (err && err.name === 'TypeError') live.error = 'The sheet could not be fetched (offline, blocked, or not shared publicly).';
        live.lastFail = new Date();
      }).then(function () {
        if (!alive || gen !== live.gen) return;
        scheduleRender();
        live.timer = setTimeout(function () { tick(gen); }, nextDelay());
      });
    }
    function onVisible() {
      if (!document.hidden && live.waiting && alive) { live.waiting = false; tick(live.gen); }
    }
    function startLive() {
      stopLive();
      if (!liveActive()) return;
      var gen = live.gen;
      live.timer = setTimeout(function () { tick(gen); }, 0);
    }
    document.addEventListener('visibilitychange', onVisible);

    /* ---------- start ---------- */
    setData(opts.data);
    if (layout === 'page') ui.tab = readHash();
    render();
    startLive();

    return {
      update: function (data) { setData(data); ui.modal = null; render(); startLive(); },
      results: function () { return fileResults(D); },
      scheduleCsv: function () { return scheduleCsv(state, D); },
      standingsCsv: function () { return standingsCsv(state, D); },
      destroy: function () {
        alive = false;
        stopLive();
        root.removeEventListener('click', onClick);
        root.removeEventListener('keydown', onKey);
        root.removeEventListener('mouseover', onOver);
        window.removeEventListener('resize', onResize);
        window.removeEventListener('hashchange', onHash);
        document.removeEventListener('visibilitychange', onVisible);
        root.innerHTML = '';
      }
    };
  }

  /* ---------- the draft's CSV exports ---------- */
  function csvLine(cells) {
    return cells.map(function (c) {
      c = c == null ? '' : String(c);
      return /[",\r\n]/.test(c) ? '"' + c.replace(/"/g, '""') + '"' : c;
    }).join(',');
  }
  function labels(state, D) {
    function raceNo(r) { var it = D.slotOf[r.id]; return !it ? '' : (r.heats > 1 ? it.n0 + '–' + it.n1 : String(it.n0)); }
    return {
      raceNo: raceNo,
      time: function (min) { return Core.fmtTime(min, state.event.clock); },
      name: function (tid) { var t = D.teamById[tid]; return t ? (t.name || 'Unnamed') : '?'; },
      stage: function (r, h) { var s = r.side === 'W' ? 'Winners' + (r.round ? ' R' + r.round : '') : SIDE[r.side]; return s + (r.heats > 1 && h != null ? ' ' + (h + 1) + '/' + r.heats : ''); },
      src: function (slot) {
        if (slot.seed != null) return 'Seed ' + slot.seed;
        var src = D.byId[slot.from];
        if (!src) return '';
        return src.heats > 1 && slot.place === 1 ? 'Winner of ' + raceNo(src) : ord(slot.place) + ' of race ' + raceNo(src);
      }
    };
  }
  /* One row per heat: the cars in grid order, then the finishing order once it is in. */
  function scheduleCsv(state, D) {
    var L = labels(state, D), k = 0, i;
    D.races.forEach(function (r) { k = Math.max(k, r.slots.length); });
    var head = ['Race', 'Start', 'Stage'];
    for (i = 1; i <= k; i++) head.push('Car ' + i);
    for (i = 1; i <= k; i++) head.push(ord(i));
    var lines = [csvLine(head)];
    D.sched.items.forEach(function (it) {
      if (it.type === 'break') { lines.push(csvLine(['', L.time(it.start), it.label])); return; }
      var r = D.byId[it.id], inf = D.res.info[r.id];
      for (var h = 0; h < r.heats; h++) {
        var cells = [it.n0 + h, L.time(it.start + h * it.per), L.stage(r, h)];
        var grid = rotate(r.slots.map(function (_, j) { return j; }), r.heats > 1 ? h : 0);
        for (i = 0; i < k; i++) {
          var tid = grid[i] != null ? inf.entrants[grid[i]] : null;
          cells.push(grid[i] == null ? '' : (tid ? L.name(tid) : L.src(r.slots[grid[i]])));
        }
        for (i = 0; i < k; i++) cells.push(inf.heats[h].complete && inf.heats[h].order[i] ? L.name(inf.heats[h].order[i]) : '');
        lines.push(csvLine(cells));
      }
    });
    return lines.join('\r\n') + '\r\n';
  }
  function standingsCsv(state, D) {
    var L = labels(state, D), lines = [csvLine(['Rank', 'Team', 'Seed', 'Finished', 'Points'])];
    D.res.classification.forEach(function (c) {
      var r = D.byId[c.race], inf = D.res.info[c.race], pts = '';
      if (c.team && r.heats > 1 && inf.standings) inf.standings.forEach(function (row) { if (row.team === c.team) pts = row.pts; });
      var where = r.side === 'GF' || r.side === 'LF' ? SIDE[r.side] : 'Out in race ' + L.raceNo(r);
      lines.push(csvLine([c.rank, c.team ? L.name(c.team) : '', c.team ? D.seedOf[c.team] : '', c.team ? where : '', pts]));
    });
    return lines.join('\r\n') + '\r\n';
  }

  return {
    mount: mount,
    toState: toState,
    derive: derive,
    fileResults: fileResults,
    parseCSV: parseCSV,
    readSheet: readSheet,
    csvUrl: csvUrl
  };
})();

if (typeof module !== 'undefined' && module.exports) module.exports = RRBracket;
