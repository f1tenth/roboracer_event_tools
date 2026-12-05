/* Engine tests, run in headless Chrome by test_engine.py.
 * The page loads engine.js and view.js, sets window.FIXTURES (the IROS example), then this
 * script. It writes one JSON object into <pre id="results">:
 *   {cases: {name: {ok, detail}}, structures: [...], csvUrls: [...]}
 * structures and csvUrls are checked against the Python side by test_structure.py. */
(function () {
  'use strict';
  var F = window.FIXTURES || {};
  var cases = {}, structures = [], csvUrls = [], awkward = [];

  function fail(msg) { throw new Error(msg); }
  function assert(c, msg) { if (!c) fail(msg); }
  function eq(a, b) { return JSON.stringify(a) === JSON.stringify(b); }
  function assertEq(a, b, msg) { if (!eq(a, b)) fail(msg + ': got ' + JSON.stringify(a) + ', expected ' + JSON.stringify(b)); }
  /* Same value, whatever the order of object keys. */
  function canon(v) {
    if (Array.isArray(v)) return v.map(canon);
    if (v && typeof v === 'object') { var o = Object.create(null); Object.keys(v).sort().forEach(function (k) { o[k] = canon(v[k]); }); return o; }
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

  /* ---------- generation and validation, 2 to 32 teams ---------- */
  ['topup', 'bye'].forEach(function (uneven) {
    check('generate_valid_' + uneven, function () {
      for (var n = 2; n <= 32; n++) checkBracket(n, fmt({ uneven: uneven }), n + ' teams ' + uneven);
    });
  });
  check('generate_valid_other_car_counts', function () {
    [2, 3, 5, 6].forEach(function (cars) {
      for (var n = 2; n <= 16; n++) checkBracket(n, fmt({ cars: cars, points: [5, 3, 2, 1, 0, 0] }), n + ' teams, ' + cars + ' cars');
    });
  });
  check('generate_valid_7_and_8_cars', function () {
    [7, 8].forEach(function (cars) {
      ['topup', 'bye'].forEach(function (uneven) {
        for (var n = 2; n <= 24; n++) checkBracket(n, fmt({ cars: cars, uneven: uneven, points: [8, 6, 5, 4, 3, 2, 1, 0] }), n + ' teams, ' + cars + ' cars ' + uneven);
      });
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

  /* ---------- the class-race preset of the bracket prototype (14 teams) ---------- */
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
      '  https://example.org/results.csv  ',
      'https://docs.google.com/spreadsheets/u/1/d/AbC_12-x/edit#gid=8',
      'https://docs.google.com/spreadsheets/u/0/d/AbC_12-x/edit?usp=sharing',
      'https://docs.google.com/spreadsheets/d/AbC_12-x/pubhtml',
      'https://docs.google.com/spreadsheets/d/AbC_12-x/pubhtml?gid=3&single=true',
      'https://docs.google.com/spreadsheets/d/AbC_12-x/pub?output=csv&gid=3'
    ].forEach(function (u) { csvUrls.push([u, RRBracket.csvUrl(u)]); });
    assertEq(csvUrls[8][1], 'https://docs.google.com/spreadsheets/d/AbC_12-x/export?format=csv&gid=8', 'u/1 share link');
    assertEq(csvUrls[9][1], 'https://docs.google.com/spreadsheets/d/AbC_12-x/export?format=csv', 'u/0 share link: no gid, the first tab');
    assertEq(csvUrls[10][1], 'https://docs.google.com/spreadsheets/d/AbC_12-x/pub?output=csv', 'pubhtml link: no gid, the first tab');
    assertEq(csvUrls[11][1], 'https://docs.google.com/spreadsheets/d/AbC_12-x/pub?output=csv&gid=3&single=true', 'pubhtml link with gid');
    assertEq(csvUrls[12][1], csvUrls[12][0], 'pub CSV address unchanged');
    assertEq(csvUrls[0][1], 'https://docs.google.com/spreadsheets/d/AbC_12-x/export?format=csv', 'share link: no gid, the first tab');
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
    assertEq(rep.dropped.map(function (d) { return d.row; }), [2, 5, 6, 7, 8, 10, 11, 13], 'dropped rows');
    var reasons = rep.dropped.map(function (d) { return d.reason; }).join(' | ');
    ['is not in race C', 'not known yet', 'no race Z', 'heats 1 to 4', 'Replaced by row 9', 'is not a team', 'named twice', 'Not complete'].forEach(function (w) {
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


  /* ---------- review fixes ---------- */
  function irosCtx(extra) {
    var s = irosState(), races = RRCore.parseText(s.b.structure).races;
    var ctx = { races: races, teams: s.teams, format: s.b.format, order: RRCore.defaultOrder(races), code: RRCore.structureCode(races, s.b.seeds) };
    Object.keys(extra || {}).forEach(function (k) { ctx[k] = extra[k]; });
    return { s: s, ctx: ctx, head: 'Race,Shown as,Heat,1st,2nd,3rd,4th,bracket:' + ctx.code + '\n' };
  }
  function rowsOf(s, rids) {
    var out = '';
    rids.forEach(function (rid) {
      s.b.results[rid].forEach(function (heat, h) { out += rid + ',,' + (h + 1) + ',' + heat.map(function (id) { return s.names[id]; }).join(',') + '\n'; });
    });
    return out;
  }

  /* 1. Names are bound when the sheet is written: the stored mapping comes first. */
  check('read_sheet_sheet_names', function () {
    var x = irosCtx({ sheetNames: { 'Old Fireball': 'fireball', 'CarBonara': 'fireball', 'Fireball': 'carbonara', 'Ghost': 'nobody' } });
    var csv = x.head + 'A,,1,Fireball,Old Fireball,Mountaineers 2,UNICS\n' + 'B,,1,Slip Stream,Mountaineers 1,Tartan Racing,Ghost\n';
    var rep = RRBracket.readSheet(csv, x.ctx);
    assertEq(rep.error, null, 'error');
    assertSame(rep.results.A, [{ carbonara: 1, fireball: 2, 'mountaineers 2': 3, unics: 4 }], 'race A through the stored names');
    assertEq(rep.dropped.map(function (d) { return d.row; }), [3], 'a stored name pointing at no team of this bracket');
  });

  /* 2. Stored results are vetted heat by heat. */
  check('stored_heats_vetted_one_by_one', function () {
    /* Grand final heat 4 names a team that is not in the final: only that heat is ignored. */
    var b = JSON.parse(JSON.stringify(F.bracket));
    b.results.J[3] = ['carbonara', 'fireball', 'mountaineers 1', 'slip stream'];
    var D = RRBracket.derive(RRBracket.toState({ bracket: b, teams: F.teams }));
    assertEq(D.res.cleared, [], 'nothing cleared by the engine');
    assertEq(D.ignored.map(function (x) { return [x.race, x.heat]; }), [['J', 4]], 'ignored heats');
    assert(/"Slip Stream" is not in race J/.test(D.ignored[0].reason), D.ignored[0].reason);
    assertEq(D.res.info.J.heats.map(function (h) { return h.complete; }), [true, true, true, false], 'grand final heats');
    assertEq(D.res.info.J.status, 'partial', 'grand final status');
    assertEq(D.res.info.I.status, 'done', 'losers final untouched');
    assertEq(D.res.classification.slice(4).map(function (c) { return c.team; }), ['mountaineers 2', 'tartan racing', 'slip stream', 'unics', 'boiler autonomy'], 'places 5 to 9');
    /* A bad heat early on: the races that do not depend on it keep their results. */
    b = JSON.parse(JSON.stringify(F.bracket));
    b.results.C = [['fireball', 'mountaineers 1', 'mountaineers 2', 'tartan racing', 'unics']];
    D = RRBracket.derive(RRBracket.toState({ bracket: b, teams: F.teams }));
    assertEq(D.ignored[0].race + D.ignored[0].heat, 'C1', 'first ignored heat');
    assertEq([D.res.info.A.status, D.res.info.B.status, D.res.info.C.status, D.res.info.D.status], ['done', 'done', 'ready', 'waiting'], 'statuses');
    /* A heat listing fewer cars than the race has, or a team twice, is ignored too. */
    b = JSON.parse(JSON.stringify(F.bracket));
    b.results.I[1] = ['team 3', 'tartan racing', 'slip stream'];
    b.results.I[2] = ['team 3', 'team 3', 'tartan racing', 'slip stream'];
    D = RRBracket.derive(RRBracket.toState({ bracket: b, teams: F.teams }));
    assertEq(D.ignored.filter(function (x) { return x.race === 'I'; }).map(function (x) { return x.race + x.heat; }).sort(), ['I2', 'I3'], 'short and doubled heats');
    assertEq(D.ignored.filter(function (x) { return x.race === 'J'; }).length, 4, 'the grand final waits for the losers final');
    assertEq(D.res.info.I.heats.map(function (h) { return h.complete; }), [true, false, false, true], 'losers final heats');
  });

  /* 3. For one heat, the last complete row is the one that counts; the cars check then
   * applies to it, and an earlier row never takes its place. */
  check('read_sheet_last_complete_row_counts', function () {
    var x = irosCtx();
    var csv = x.head + rowsOf(x.s, ['A', 'B']) +
      'C,,1,Fireball,Mountaineers 1,UNICS,Tartan Racing\n' +                    /* row 4: replaced */
      'C,,1,Fireball,Mountaineers 1,Mountaineers 2,Tartan Racing\n' +           /* row 5: the correction */
      'D,,1,Nobody,Mountaineers 2,Slip Stream,Team 3\n' +                       /* row 6: not complete (unknown team) */
      'D,,1,CarBonara,Mountaineers 2,Slip Stream,Team 3\n' +                    /* row 7: counts */
      'G,,1,Team 3,Tartan Racing,UNICS,Boiler Autonomy\n' +                     /* row 8: replaced */
      'G,,1,Team 3,Tartan Racing,Boiler Autonomy,UNICS\n' +                     /* row 9: counts */
      'G,,1,Team 3,Tartan Racing,,\n';                                          /* row 10: not complete */
    var rep = RRBracket.readSheet(csv, x.ctx);
    assertEq(rep.error, null, 'error');
    assertSame(rep.results.C, [{ fireball: 1, 'mountaineers 1': 2, 'mountaineers 2': 3, 'tartan racing': 4 }], 'race C from the correction');
    assertSame(rep.results.D[0].carbonara, 1, 'race D from the complete row');
    assertSame(rep.results.G, [{ 'team 3': 1, 'tartan racing': 2, 'boiler autonomy': 3, unics: 4 }], 'race G from its last complete row');
    var why = {};
    rep.dropped.forEach(function (d) { why[d.row] = d.reason; });
    assertEq(Object.keys(why).sort(), ['10', '4', '6', '8'], 'dropped rows');
    assertEq([why[4], why[8]], ['Replaced by row 5.', 'Replaced by row 9.'], 'replaced rows');
    assert(/is not a team/.test(why[6]), why[6]);
    assert(/Not complete/.test(why[10]), why[10]);
    assertEq(rep.held, [], 'nothing held back');

    /* A later complete row naming a team that is not in race A: race A has no result, the
     * earlier correct row does not come back, and the races after A wait. */
    csv = x.head + rowsOf(x.s, ['A', 'B']) + 'A,,1,CarBonara,Fireball,Mountaineers 2,Tartan Racing\n';
    rep = RRBracket.readSheet(csv, x.ctx);
    assertEq(rep.error, null, 'error');
    assertEq(Object.keys(rep.results), ['B'], 'races counted');
    assertEq(rep.held.map(function (d) { return [d.race, d.heat, d.row]; }), [['A', 1, 4]], 'held heats');
    assertEq(rep.held[0].reason, '"Tartan Racing" is not in race A.', 'reason');
    why = {};
    rep.dropped.forEach(function (d) { why[d.row] = d.reason; });
    assertEq([why[2], why[4]], ['Replaced by row 4.', '"Tartan Racing" is not in race A.'], 'check view rows');
  });

  /* 8. The header row and reads that must fail. */
  check('read_sheet_header_rules', function () {
    var x = irosCtx();
    var lone = 'Race\n,\n' + x.head + 'A,,1,CarBonara,Fireball,Mountaineers 2,UNICS\n';
    var rep = RRBracket.readSheet(lone, x.ctx);
    assertEq(rep.error, null, 'a lone "Race" cell above the header');
    assertEq(rep.counted, 1, 'counted under the real header');
    var broken = x.head.replace('4th', 'Fourth') + 'A,,1,CarBonara,Fireball,Mountaineers 2,UNICS\n';
    rep = RRBracket.readSheet(broken, x.ctx);
    assert(rep.error && /4th/.test(rep.error), 'a missing place column fails the read: ' + rep.error);
    var none = x.head + 'A,,1,Nobody,Fireball,Mountaineers 2,UNICS\nB,,1,Slip Stream,,,\n';
    rep = RRBracket.readSheet(none, x.ctx);
    assert(rep.error && /none of the 2 filled-in rows/i.test(rep.error), 'filled-in rows and none counts: ' + rep.error);
    assertEq(rep.dropped.length, 2, 'the dropped rows are still listed');
    var empty = x.head + 'A,"Race 1, Winners round 1",1,,,,\nB,,1,,,,\n';
    rep = RRBracket.readSheet(empty, x.ctx);
    assertEq([rep.error, rep.counted, rep.dropped.length], [null, 0, 0], 'an empty sheet is a normal read');
  });

  /* 11. An HTML answer is called what it is. */
  check('read_sheet_html_answer', function () {
    var x = irosCtx();
    var rep = RRBracket.readSheet('<!DOCTYPE html><html><head><title>Sign in</title></head><body>Race Heat 1st</body></html>', x.ctx);
    assert(rep.error && /HTML/.test(rep.error) && !/shared/.test(rep.error), 'error: ' + rep.error);
  });

  /* 5. refresh_seconds is clamped to 15..3600. */
  check('refresh_clamped', function () {
    function r(v) { return RRBracket.toState({ bracket: { seeds: [], results_source: { csv_url: 'x', refresh_seconds: v } } }).source.refresh; }
    assertEq([r(1e12), r(3601), r(3600), r(60), r(5), r('abc'), r(null), r(-3), r(Infinity)], [3600, 3600, 3600, 60, 15, 60, 60, 60, 60], 'refresh');
  });

  /* 6. A break after a heat inside a series stays there. */
  check('schedule_break_inside_series', function () {
    var races = RRCore.parseText(F.bracket.structure).races, order = RRCore.defaultOrder(races);
    var sc = RRCore.schedule(races, order, { start: '10:00', raceMin: 15, heatMin: 15, breaks: [{ after: 10, min: 60, label: 'Lunch' }, { after: 2, min: 5, label: 'Reset' }] });
    var byId = {}, brk = {};
    sc.items.forEach(function (it) { if (it.type === 'race') byId[it.id] = it; else brk[it.label] = it; });
    function hhmm(m) { return RRCore.fmtTime(m, '24'); }
    assertEq(byId.I.starts.map(hhmm), ['12:05', '12:20', '13:35', '13:50'], 'losers final heats');
    assertEq([hhmm(brk.Lunch.start), hhmm(brk.Lunch.end), brk.Lunch.after], ['12:35', '13:35', 10], 'lunch');
    assertEq([hhmm(brk.Reset.start), brk.Reset.after], ['10:30', 2], 'break after a single race');
    assertEq([hhmm(byId.I.start), hhmm(byId.I.end), hhmm(byId.J.start)], ['12:05', '14:05', '14:05'], 'series start and end');
    assertEq(byId.B.starts.map(hhmm), ['10:15'], 'single race starts');
    assertEq([sc.races, hhmm(sc.end)], [16, '15:05'], 'totals');
  });

  /* 9. One ASCII grammar in both parsers: the shared awkward inputs. */
  check('parser_awkward', function () {
    var A = F.awkward;
    A.texts.forEach(function (t) {
      var p = RRCore.parseText(t);
      awkward.push({ errors: p.errors, canonical: RRCore.toText(p.races), code: RRCore.structureCode(t, A.seeds) });
    });
    assertEq(awkward[1].canonical, awkward[0].canonical, 'byte-order mark and CRLF');
    assertEq(awkward[2].canonical, awkward[0].canonical, 'bare carriage return');
    assertEq(awkward[1].errors.concat(awkward[2].errors), [], 'no errors for line endings');
    assert(/U\+2028/.test(awkward[11].errors.join(' ')), 'U+2028 inside a line: ' + awkward[11].errors.join(' '));
    assertEq(awkward[13].errors, [], 'U+2028 inside a comment');
    assert(/U\+017F/.test(awkward[6].errors.join(' ')), 'long s as an id: ' + awkward[6].errors.join(' '));
  });

  /* 10. Ids that are names of built-in object properties. */
  check('prototype_named_ids', function () {
    var teams = ['constructor', '__proto__', 'toString', 'hasOwnProperty'].map(function (id) { return { id: id, name: 'Team ' + id, score: '' }; });
    var races = RRCore.parseText('A GF x2: #1 #2 #3 #4').races;
    var results = JSON.parse('{"A": [{"__proto__": 1, "constructor": 2, "toString": 3, "hasOwnProperty": 4}, {}]}');
    var res = RRCore.resolve(races, teams, results, fmt(), ['A']);
    assertEq(res.info.A.heats.map(function (h) { return h.complete; }), [true, false], 'heat completeness');
    assertEq(res.info.A.status, 'partial', 'status');
    assertEq(res.info.A.standings.map(function (r) { return [r.team, r.pts]; }), [['__proto__', 3], ['constructor', 2], ['toString', 1], ['hasOwnProperty', 0]], 'standings');
    var st = RRBracket.toState({ bracket: { seeds: teams.map(function (t) { return t.id; }), structure: 'A GF x2: #1 #2 #3 #4', results: { A: [['__proto__', 'constructor', 'toString', 'hasOwnProperty'], []] } }, teams: teams });
    var D = RRBracket.derive(st);
    assertEq(D.ignored, [], 'ignored');
    assertSame(RRBracket.fileResults(D), { A: [['__proto__', 'constructor', 'toString', 'hasOwnProperty'], []] }, 'file results');
    var code = RRCore.structureCode(races, teams.map(function (t) { return t.id; }));
    var rep = RRBracket.readSheet('Race,Heat,1st,2nd,3rd,4th,bracket:' + code + '\nA,2,Team toString,Team __proto__,Team constructor,Team hasOwnProperty\n',
      { races: races, teams: teams, format: fmt(), order: ['A'], code: code });
    assertEq([rep.error, rep.counted], [null, 1], 'sheet read');
    assertSame(rep.results.A[1], JSON.parse('{"toString": 1, "__proto__": 2, "constructor": 3, "hasOwnProperty": 4}'), 'sheet heat');
  });

  document.getElementById('results').textContent = JSON.stringify({ cases: cases, structures: structures, csvUrls: csvUrls, awkward: awkward });
})();
