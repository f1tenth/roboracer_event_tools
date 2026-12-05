/* Engine tests, run in headless Chrome by test_engine.py.
 * The page loads engine.js and view.js, sets window.FIXTURES (the IROS example), then this
 * script. It writes one JSON object into <pre id="results">:
 *   {cases: {name: {ok, detail}}, structures: [...], csvUrls: [...]}
 * structures and csvUrls are checked against the Python side by test_structure.py. */
(function () {
  'use strict';
  var F = window.FIXTURES || {};
  var cases = {}, structures = [], csvUrls = [];

  function fail(msg) { throw new Error(msg); }
  function assert(c, msg) { if (!c) fail(msg); }
  function eq(a, b) { return JSON.stringify(a) === JSON.stringify(b); }
  function assertEq(a, b, msg) { if (!eq(a, b)) fail(msg + ': got ' + JSON.stringify(a) + ', expected ' + JSON.stringify(b)); }
  /* Same value, whatever the order of object keys. */
  function canon(v) {
    if (Array.isArray(v)) return v.map(canon);
    if (v && typeof v === 'object') { var o = {}; Object.keys(v).sort().forEach(function (k) { o[k] = canon(v[k]); }); return o; }
    return v;
  }
  function assertSame(a, b, msg) { assertEq(canon(a), canon(b), msg); }
  function check(name, fn) {
    try { fn(); cases[name] = { ok: true, detail: '' }; } catch (e) { cases[name] = { ok: false, detail: String(e && e.message || e) }; }
  }
  function teamsOf(n) { var t = []; for (var i = 1; i <= n; i++) t.push({ id: 't' + i, name: 'Team ' + i, score: '' }); return t; }
  function fmt(extra) {
    var f = { cars: 4, uneven: 'topup', lfHeats: 4, gfHeats: 4, points: [3, 2, 1, 0] };
    Object.keys(extra || {}).forEach(function (k) { f[k] = extra[k]; });
    return f;
  }
  function maps(listOfOrders) {
    return listOfOrders.map(function (order) { var m = {}; order.forEach(function (id, i) { m[id] = i + 1; }); return m; });
  }

  /* Every heat finishes in seed order: the simulation the generator lays the bracket out by. */
  function simulate(races, teams, format) {
    var results = {}, seedOf = {};
    teams.forEach(function (t, i) { seedOf[t.id] = i + 1; });
    var order = RRCore.defaultOrder(races);
    RRCore.topo(races).forEach(function (r) {
      var inf = RRCore.resolve(races, teams, results, format, order).info[r.id];
      if (!inf.known) fail('race ' + r.id + ': cars not known when it is due');
      var bySeed = inf.entrants.slice().sort(function (a, b) { return seedOf[a] - seedOf[b]; });
      var heats = [];
      for (var h = 0; h < r.heats; h++) heats.push(bySeed);
      results[r.id] = maps(heats);
    });
    return RRCore.resolve(races, teams, results, format, order);
  }

  function checkBracket(n, format, label) {
    var races = RRCore.generate(n, format);
    var errs = RRCore.validate(races, n);
    if (errs.length) fail(label + ': ' + errs.join(' / '));
    var text = RRCore.toText(races);
    var back = RRCore.parseText(text);
    assert(!back.errors.length, label + ': text form does not parse back: ' + back.errors.join(' / '));
    assertEq(back.races, races, label + ': text round trip');
    assert(RRCore.validOrder(RRCore.defaultOrder(races), races), label + ': default order is not valid');
    var teams = teamsOf(n), res = simulate(races, teams, format);
    assert(!res.cleared.length, label + ': simulation cleared ' + res.cleared.join(','));
    assertEq(res.classification.length, n, label + ': classification length');
    var ids = res.classification.map(function (c) { return c.team; });
    assert(ids.every(Boolean), label + ': a place is still open after every race ran');
    assertEq(ids.slice().sort(), teams.map(function (t) { return t.id; }).sort(), label + ': classification teams');
    assertEq(res.champion, 't1', label + ': champion under the seed-order simulation');
    var seeds = teams.map(function (t) { return t.id; });
    structures.push({
      label: label, n: n, format: RRCore.normFormat(format), text: text, order: RRCore.defaultOrder(races),
      seeds: seeds, code: RRCore.structureCode(races, seeds), codeFromText: RRCore.structureCode(text, seeds),
      classification: ids
    });
    return { races: races, res: res };
  }

  /* ---------- generation and validation, 2 to 24 teams ---------- */
  ['topup', 'bye'].forEach(function (uneven) {
    check('generate_valid_' + uneven, function () {
      for (var n = 2; n <= 24; n++) checkBracket(n, fmt({ uneven: uneven }), n + ' teams ' + uneven);
    });
  });
  check('generate_valid_other_car_counts', function () {
    [2, 3, 5, 6].forEach(function (cars) {
      for (var n = 2; n <= 16; n++) checkBracket(n, fmt({ cars: cars, points: [5, 3, 2, 1, 0, 0] }), n + ' teams, ' + cars + ' cars');
    });
  });
  check('seed_order_simulation_ranks_by_seed', function () {
    structures.forEach(function (s) {
      var expect = s.seeds.slice(0, s.classification.length);
      assertEq(s.classification, expect, s.label + ': classification under the seed-order simulation');
    });
  });

  /* ---------- a losers final with fewer than four cars ---------- */
  check('short_losers_final', function () {
    var f = fmt(), races = RRCore.generate(5, f), lf = races.filter(function (r) { return r.side === 'LF'; })[0];
    assert(lf, 'no losers final for 5 teams');
    assert(lf.slots.length < 4, 'the losers final has ' + lf.slots.length + ' cars');
    assertEq(RRCore.validate(races, 5), [], 'validate');
    var teams = teamsOf(5), order = RRCore.defaultOrder(races), results = {};
    /* Run everything up to the losers final in seed order. */
    RRCore.topo(races).forEach(function (r) {
      if (r.side === 'LF' || r.side === 'GF') return;
      var inf = RRCore.resolve(races, teams, results, f, order).info[r.id];
      results[r.id] = maps([inf.entrants.slice().sort()]);
    });
    var inf = RRCore.resolve(races, teams, results, f, order).info[lf.id];
    assert(inf.known, 'losers final cars not known');
    var a = inf.entrants[0], b = inf.entrants[1];
    /* b wins three heats of four: b takes the grand final seat. */
    results[lf.id] = maps([[a, b], [b, a], [b, a], [b, a]]);
    var res = RRCore.resolve(races, teams, results, f, order);
    var lfi = res.info[lf.id];
    assertEq(lfi.status, 'done', 'losers final status');
    assertEq(lfi.ranking, [b, a], 'losers final ranking');
    assertEq(lfi.standings.map(function (r) { return r.pts; }), [3 * 3 + 2, 2 * 3 + 3], 'losers final points');
    var gf = races.filter(function (r) { return r.side === 'GF'; })[0];
    assert(res.info[gf.id].entrants.indexOf(b) >= 0, 'the losers final winner is not in the grand final');
    assertEq(res.classification.length, 5, 'classification length');
  });

  /* ---------- text form ---------- */
  check('text_round_trip', function () {
    var hand = '// IROS-like\n a w1: #2, #5 #6 #9   // first heat\nB W1: #3 #4 #7 #8\n\nC lf X2 : A2 A3 B2 B3\nd GF: A1 B1 C1 #1';
    var p = RRCore.parseText(hand);
    assertEq(p.errors, [], 'errors');
    assertEq(RRCore.toText(p.races), 'A W1: #2 #5 #6 #9\nB W1: #3 #4 #7 #8\nC LF x2: A2 A3 B2 B3\nD GF: A1 B1 C1 #1', 'canonical text');
    assertEq(RRCore.canonicalText(hand), RRCore.toText(p.races), 'canonicalText');
    assertEq(RRCore.parseText(RRCore.toText(p.races)).races, p.races, 'round trip');
    var bad = RRCore.parseText('A W1 #1 #2\nB W1: #1 X');
    assertEq(bad.errors.length, 2, 'errors for a line without a colon and a bad slot');
  });

  /* ---------- the IROS 2026 results ---------- */
  function irosState() {
    var b = F.bracket, names = {};
    F.teams.forEach(function (t) { names[t.id] = t.name; });
    var teams = b.seeds.map(function (id) { return { id: id, name: names[id], score: b.scores[id] }; });
    var results = {};
    Object.keys(b.results).forEach(function (rid) { results[rid] = maps(b.results[rid]); });
    return { b: b, names: names, teams: teams, results: results };
  }
  check('iros_structure_is_generated_text', function () {
    var b = F.bracket;
    assertEq(RRCore.toText(RRCore.generate(b.seeds.length, b.format)), b.structure, 'generate(9) text');
  });
  check('iros_nine_places', function () {
    var s = irosState(), races = RRCore.parseText(s.b.structure).races;
    assertEq(RRCore.validate(races, s.teams.length), [], 'validate');
    var res = RRCore.resolve(races, s.teams, s.results, s.b.format, RRCore.defaultOrder(races));
    assertEq(res.cleared, [], 'cleared');
    assertEq(res.classification.map(function (c) { return s.names[c.team]; }), F.expected, 'places');
    assertEq(s.names[res.champion], 'CarBonara', 'champion');
    var gf = res.info.J.standings.map(function (r) { return [s.names[r.team], r.pts, r.h2h]; });
    assertEq(gf.slice(2), [['Mountaineers 1', 3, 3], ['Team 3', 3, 1]], 'grand final tie broken head-to-head');
  });

  /* ---------- head-to-head ---------- */
  var one = 'A GF x4: #1 #2 #3 #4';
  function series(heats, structure, format) {
    var races = RRCore.parseText(structure || one).races, teams = teamsOf(4);
    var res = RRCore.resolve(races, teams, { A: maps(heats) }, format || fmt(), ['A']);
    return res.info.A.standings.map(function (r) { return r.team; });
  }
  check('h2h_two_way', function () {
    /* t3 and t4 level on 3 points; t4 has the only heat win, t3 finished ahead in three heats. */
    var order = series([['t4', 't1', 't2', 't3'], ['t1', 't2', 't3', 't4'], ['t1', 't2', 't3', 't4'], ['t1', 't2', 't3', 't4']]);
    assertEq(order, ['t1', 't2', 't3', 't4'], 'order');
  });
  check('h2h_three_way', function () {
    /* t1, t3, t4 level on 5 points. Among them t3 finished ahead 5 times, t4 4, t1 3.
     * Most heat wins would give t1, t4, t3 instead. */
    var order = series([['t1', 't2', 't3', 't4'], ['t2', 't3', 't4', 't1'], ['t2', 't3', 't4', 't1'], ['t4', 't1', 't2', 't3']]);
    assertEq(order, ['t2', 't3', 't4', 't1'], 'order');
  });
  check('h2h_level_then_wins', function () {
    /* t1 and t4 level on 3 points and 1-1 head-to-head: t4's heat win ranks it above seed 1. */
    var order = series([['t4', 't1', 't2', 't3'], ['t2', 't3', 't1', 't4']], 'A GF x2: #1 #2 #3 #4');
    assertEq(order, ['t2', 't4', 't1', 't3'], 'order');
  });
  check('h2h_level_then_seconds', function () {
    /* Points 1/0/0/0. t3 and t4 level on 0 points, 1-1 head-to-head, no wins; t4 has a
     * second place, so it ranks above the better seed t3. */
    var f = fmt({ points: [1, 0, 0, 0] });
    var order = series([['t1', 't4', 't3', 't2'], ['t2', 't1', 't3', 't4']], 'A GF x2: #1 #2 #3 #4', f);
    assertEq(order, ['t1', 't2', 't4', 't3'], 'order');
  });
  check('h2h_level_then_seed_then_slot', function () {
    /* Mirror-image heats: every pair level on all counts, so the better seed ranks higher,
     * even though the slots list the seeds backwards. */
    var order = series([['t2', 't1', 't4', 't3'], ['t1', 't2', 't3', 't4']], 'A GF x2: #4 #3 #2 #1');
    assertEq(order, ['t1', 't2', 't3', 't4'], 'order');
  });

  /* ---------- results naming a team that is not in the race ---------- */
  check('non_entrant_results_cleared', function () {
    var s = irosState(), races = RRCore.parseText(s.b.structure).races, order = RRCore.defaultOrder(races);
    var results = { A: s.results.A, B: s.results.B, C: maps([['fireball', 'mountaineers 1', 'unics', 'tartan racing']]) };
    var res = RRCore.resolve(races, s.teams, results, s.b.format, order);
    assertEq(res.cleared, ['C'], 'cleared');
    assertEq(res.info.C.status, 'ready', 'race C after clearing');
    /* Results for a race whose cars are not known yet are cleared too. */
    var res2 = RRCore.resolve(races, s.teams, { E: maps([['fireball', 'mountaineers 1', 'mountaineers 2', 'slip stream']]) }, s.b.format, order);
    assertEq(res2.cleared, ['E'], 'cleared when the cars are unknown');
  });

  /* ---------- the draft's class preset ---------- */
  check('class_preset_14_teams', function () {
    var r = checkBracket(14, { cars: 4, uneven: 'topup', lfHeats: 4, gfHeats: 4, points: [4, 3, 2, 1] }, 'ESE 6150 Race 3 preset');
    assert(r.races.filter(function (x) { return x.side === 'GF'; })[0].heats === 4, 'grand final heats');
  });

  /* ---------- structure code ---------- */
  check('structure_code', function () {
    var races = RRCore.generate(9, fmt()), seeds = teamsOf(9).map(function (t) { return t.id; });
    var code = RRCore.structureCode(races, seeds);
    assert(/^[0-9a-f]{8}$/.test(code), 'code format ' + code);
    assertEq(RRCore.structureCode(RRCore.toText(races).toLowerCase().replace(/ /g, '  '), seeds), code, 'code of a differently spelled text');
    assert(RRCore.structureCode(races, seeds.slice().reverse()) !== code, 'code ignores the seeds');
    assert(RRCore.structureCode(RRCore.generate(9, fmt({ uneven: 'bye' })), seeds) !== code || RRCore.toText(RRCore.generate(9, fmt({ uneven: 'bye' }))) === RRCore.toText(races), 'code ignores the structure');
    assertEq(RRCore.fnv1a(''), '811c9dc5', 'FNV-1a of nothing');
    assertEq(RRCore.fnv1a('a'), 'e40c292c', 'FNV-1a of "a"');
    structures.push({ label: 'unicode seeds', n: 9, text: RRCore.toText(races), seeds: ['équipe ü', 'チーム', 'x🚀'].concat(seeds.slice(3)), code: RRCore.structureCode(races, ['équipe ü', 'チーム', 'x🚀'].concat(seeds.slice(3))) });
  });

  /* ---------- the viewer's pure parts ---------- */
  check('csv_parser', function () {
    var rows = RRBracket.parseCSV('﻿a,b,c\r\n"x, y","say ""hi""","two\nlines"\n,,\nlast');
    assertEq(rows, [['a', 'b', 'c'], ['x, y', 'say "hi"', 'two\nlines'], ['', '', ''], ['last']], 'rows');
    assertEq(RRBracket.parseCSV('a,b\n'), [['a', 'b']], 'trailing newline');
    assertEq(RRBracket.parseCSV(''), [], 'empty');
  });
  check('csv_url', function () {
    [
      'https://docs.google.com/spreadsheets/d/AbC_12-x/edit?usp=sharing',
      'https://docs.google.com/spreadsheets/d/AbC_12-x/edit#gid=123456',
      'https://docs.google.com/spreadsheets/d/AbC_12-x/edit?gid=77#gid=77',
      'https://docs.google.com/spreadsheets/d/AbC_12-x/export?format=csv&gid=5',
      'https://docs.google.com/spreadsheets/d/e/2PACX-abc/pubhtml?gid=9&single=true',
      'https://docs.google.com/spreadsheets/d/e/2PACX-abc/pub?output=csv',
      'http://127.0.0.1:8000/sheet.csv',
      '  https://example.org/results.csv  '
    ].forEach(function (u) { csvUrls.push([u, RRBracket.csvUrl(u)]); });
    assertEq(csvUrls[0][1], 'https://docs.google.com/spreadsheets/d/AbC_12-x/export?format=csv&gid=0', 'share link');
    assertEq(csvUrls[1][1], 'https://docs.google.com/spreadsheets/d/AbC_12-x/export?format=csv&gid=123456', 'share link with gid');
    assertEq(csvUrls[3][1], csvUrls[3][0], 'export address unchanged');
  });
  check('read_sheet', function () {
    var s = irosState(), races = RRCore.parseText(s.b.structure).races;
    var ctx = { races: races, teams: s.teams, format: s.b.format, order: RRCore.defaultOrder(races), code: RRCore.structureCode(races, s.b.seeds) };
    var csv = 'Notes,Race,Shown as,Heat,1st,2nd,3rd,4th,Extra,bracket:' + ctx.code + '\n' +
      ',A,Race 1,1,CarBonara,Fireball,Mountaineers 2,UNICS,,\n' +
      ',,,,,,,,,\n' +
      ',B,Race 2,1,Slip Stream,Mountaineers 1,Tartan Racing,Boiler Autonomy,,\n' +
      ',C,Race 3,1,Fireball,Mountaineers 1,UNICS,Tartan Racing,,\n' +           /* UNICS is not in C */
      ',D,Race 4,1,carbonara , Mountaineers  2,Slip Stream,Team 3,x,\n' +        /* loose names; C3 unknown */
      ',Z,?,1,a,b,c,d,,\n' +                                                     /* no race Z */
      ',I,Race 9,5,Team 3,Mountaineers 2,Tartan Racing,Slip Stream,,\n' +        /* heat 5 of 4 */
      ',A,again,1,CarBonara,Fireball,Mountaineers 2,UNICS,,\n' +                 /* A heat 1 twice */
      ',J,Race 13,1,Nobody,Fireball,CarBonara,Mountaineers 1,,\n' +              /* unknown team */
      ',J,Race 14,2,CarBonara,CarBonara,Fireball,Team 3,,\n' +                   /* named twice */
      ',J,Race 15,3,,,,,,\n' +                                                   /* not run yet */
      ',G,Race 5,1,Team 3,Tartan Racing,UNICS,,,\n';                             /* not complete */
    var rep = RRBracket.readSheet(csv, ctx);
    assertEq(rep.error, null, 'error');
    assertEq(rep.counted, 2, 'counted');
    assertEq(Object.keys(rep.results).sort(), ['A', 'B'], 'races counted');
    assertEq(rep.dropped.map(function (d) { return d.row; }), [5, 6, 7, 8, 9, 10, 11, 13], 'dropped rows');
    var reasons = rep.dropped.map(function (d) { return d.reason; }).join(' | ');
    ['is not in race C', 'not known yet', 'no race Z', 'heats 1 to 4', 'already on row 2', 'is not a team', 'named twice', 'Not complete'].forEach(function (w) {
      assert(reasons.indexOf(w) >= 0, 'no reason mentioning "' + w + '" in: ' + reasons);
    });
    var wrong = RRBracket.readSheet(csv.replace('bracket:' + ctx.code, 'bracket:00000000'), ctx);
    assert(wrong.mismatch && wrong.error && !Object.keys(wrong.results).length, 'a wrong code is not ignored');
    var none = RRBracket.readSheet('<html><body>Sign in</body></html>', ctx);
    assert(none.error && !none.mismatch, 'a page that is not a sheet');
    /* Every IROS heat, typed by name, gives back the stored results. */
    var all = 'Race,Shown as,Heat,1st,2nd,3rd,4th,bracket:' + ctx.code + '\n';
    Object.keys(s.b.results).forEach(function (rid) {
      s.b.results[rid].forEach(function (heat, h) { all += rid + ',,' + (h + 1) + ',' + heat.map(function (id) { return s.names[id]; }).join(',') + '\n'; });
    });
    var full = RRBracket.readSheet(all, ctx);
    assertEq(full.dropped, [], 'dropped from the full sheet');
    assertEq(full.counted, 16, 'heats counted');
    assertSame(full.results, s.results, 'results from the full sheet');
  });
  check('to_state', function () {
    var st = RRBracket.toState({ title: 'T', bracket: F.bracket, teams: F.teams });
    assertEq(st.teams.map(function (t) { return t.name; }).slice(0, 3), ['Team 3', 'CarBonara', 'Mountaineers 1'], 'teams in seed order');
    assertEq(st.teams[0].score, 18, 'score');
    assertEq(st.event, { name: 'T', date: 'Wednesday 30/09/2026', start: '10:00', raceMin: 15, heatMin: 15, clock: '24', breaks: [] }, 'event');
    assertSame(st.results.I[1], { 'team 3': 1, 'tartan racing': 2, 'slip stream': 3, 'mountaineers 2': 4 }, 'results as place maps');
    var D = RRBracket.derive(st);
    assertSame(RRBracket.fileResults(D), F.bracket.results, 'results back in file form');
    var src = RRBracket.toState({ bracket: { seeds: [], results_source: { csv_url: 'x', refresh_seconds: 5 } } }).source;
    assertEq(src.refresh, 15, 'refresh never below 15 s');
  });

  document.getElementById('results').textContent = JSON.stringify({ cases: cases, structures: structures, csvUrls: csvUrls });
})();
