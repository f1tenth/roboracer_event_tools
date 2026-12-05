/* RoboRacer bracket engine. Pure functions, no DOM. Loads as a plain script (global RRCore)
 * and as a CommonJS module.
 *
 * Format (IROS 2026 multi-car double elimination):
 *   - Heats of `cars` cars. Last place of a winners heat drops to the losers bracket.
 *   - Last place of a losers heat is eliminated.
 *   - Winners final sends its top (cars - 1) to the grand final and its last place to the losers final.
 *   - Losers final winner takes the last grand final seat.
 *   - Losers final and grand final can be multi-heat points series.
 *
 * A bracket is a list of races. Each race has slots, and a slot is either a seed
 * ({seed: 3}) or a finishing place of an earlier race ({from: "A", place: 2}).
 *
 * The engine's logic is that of the single-page bracket prototype it was taken from, with
 * two deliberate changes:
 *
 * 1. Ties on points in a multi-heat race are broken head-to-head: among the teams level on
 *    points, the one that finished ahead of the others of that group in more completed heats
 *    ranks higher; then most heat wins, most second places, better seed, slot. (The original
 *    logic ranked by most heat wins first.)
 * 2. Breaks are placed after the heat they name, also inside a multi-heat race, and the heats
 *    after a break start when it ends; each race item of schedule() lists its heats' start
 *    times in `starts`, and each break item names the heat it follows in `after`. (The
 *    original logic moved such a break to the end of the series.)
 *
 * The text form is read with one ASCII grammar (letters, digits, spaces, tabs, "#", ",", ":"),
 * after dropping a byte-order mark and turning \r\n and \r into \n; any other character outside
 * a "//" comment is an error. event_tools/bracket/structure.py reads it the same way.
 *
 * structureCode(text, seedIds) is the short code a results sheet carries; event_tools/bracket/
 * structure.py computes the same code in Python. Keep the two in step.
 *
 * Maps keyed by team or race ids have no prototype, so an id such as "constructor" or
 * "__proto__" is an ordinary key.
 */
var RRCore = (function () {
  'use strict';

  function dict() { return Object.create(null); }
  function has(o, k) { return o != null && Object.prototype.hasOwnProperty.call(o, k); }

  var DEFAULT_FORMAT = { cars: 4, uneven: 'topup', lfHeats: 4, gfHeats: 4, points: [3, 2, 1, 0] };

  function clampInt(v, lo, hi, dflt) {
    var n = parseInt(v, 10);
    if (isNaN(n)) return dflt;
    return Math.max(lo, Math.min(hi, n));
  }

  function normFormat(f) {
    f = f || {};
    var cars = clampInt(f.cars, 2, 8, DEFAULT_FORMAT.cars);
    var pts = Array.isArray(f.points) ? f.points.map(Number).filter(function (x) { return !isNaN(x); }) : [];
    if (!pts.length) pts = DEFAULT_FORMAT.points.slice();
    return {
      cars: cars,
      uneven: f.uneven === 'bye' ? 'bye' : 'topup',
      lfHeats: clampInt(f.lfHeats, 1, 9, DEFAULT_FORMAT.lfHeats),
      gfHeats: clampInt(f.gfHeats, 1, 9, DEFAULT_FORMAT.gfHeats),
      points: pts
    };
  }

  /* 0 -> A, 25 -> Z, 26 -> AA */
  function letters(i) {
    var s = '';
    i += 1;
    while (i > 0) {
      var r = (i - 1) % 26;
      s = String.fromCharCode(65 + r) + s;
      i = Math.floor((i - 1) / 26);
    }
    return s;
  }

  /* Deal tokens (best first) into h balanced heats, serpentine. */
  function snake(tokens, h) {
    var heats = [];
    for (var i = 0; i < h; i++) heats.push([]);
    tokens.forEach(function (t, j) {
      var row = Math.floor(j / h), col = j % h;
      heats[row % 2 === 0 ? col : h - 1 - col].push(t);
    });
    return heats;
  }

  function byExp(a, b) { return a.exp - b.exp; }

  /* Build the bracket for n seeded teams.
   * The structure is laid out by simulating the event with every seed finishing in seed order.
   * Under that simulation each winners heat drops the worst team still alive, so the bracket
   * is consistent with the seeding.
   */
  function generate(n, format) {
    var fmt = normFormat(format);
    var k = fmt.cars;
    var list = [];

    var roundNo = 0;
    function add(side, tokens, heats, keepOrder) {
      var race = { side: side, round: side === 'W' ? roundNo : 0, heats: heats || 1, _i: list.length, _tokens: null };
      var ordered = tokens.slice();
      if (!keepOrder) {
        ordered.sort(function (a, b) {
          var as = a.src.seed != null, bs = b.src.seed != null;
          if (as && bs) return a.src.seed - b.src.seed;
          if (as) return -1;
          if (bs) return 1;
          if (a.src.from._i !== b.src.from._i) return a.src.from._i - b.src.from._i;
          return a.src.place - b.src.place;
        });
      }
      race._tokens = ordered;
      list.push(race);
      return race;
    }

    /* Run one heat under the seed-order simulation. Returns finishers, best first. */
    function finish(race) {
      return race._tokens.slice().sort(byExp).map(function (t, i) {
        return { exp: t.exp, src: { from: race, place: i + 1 } };
      });
    }

    var alive = [];
    for (var s = 1; s <= n; s++) alive.push({ exp: s, src: { seed: s } });
    var droppers = [];

    /* A batch is a set of heats run side by side. Its droppers join the losers queue worst first,
     * so the losers bracket also eliminates in seed order under the simulation. */
    var batch = null;
    function winnersHeat(tokens) {
      var out = finish(add('W', tokens));
      var dropped = out.pop();
      if (batch) batch.push(dropped); else droppers.push(dropped);
      return out;
    }
    function flushBatch() {
      batch.sort(function (a, b) { return b.exp - a.exp; });
      droppers = droppers.concat(batch);
      batch = null;
    }

    if (n >= 2 && n <= k) {
      add('GF', alive, fmt.gfHeats, true);
    } else if (n > k) {
      var first = true;
      while (alive.length > k - 1) {
        roundNo++;
        alive.sort(byExp);
        var m = alive.length;
        if (m <= k) { alive = winnersHeat(alive); break; }
        var h = Math.floor(m / k), r = m - h * k;
        var top = alive.slice(0, r), rest = alive.slice(r);
        var survivors = [];
        batch = [];
        snake(rest, h).forEach(function (group) { survivors = survivors.concat(winnersHeat(group)); });
        flushBatch();
        if (r === 0) {
          alive = survivors;
        } else if (first || fmt.uneven === 'bye') {
          /* Round 1, or bye mode: the top teams sit this round out. */
          alive = top.concat(survivors);
        } else {
          /* Top-up: the top teams race in an upper heat filled with the lowest survivors. */
          survivors.sort(byExp);
          var need = k - r;
          var fill = survivors.splice(survivors.length - need, need);
          alive = winnersHeat(top.concat(fill)).concat(survivors);
        }
        first = false;
      }
      alive.sort(byExp);

      /* Losers bracket: a chain. Survivors meet the next team dropping from the winners side. */
      var D = droppers.length, lf;
      if (D <= k) {
        lf = add('LF', droppers, fmt.lfHeats, true);
      } else {
        var cur = finish(add('L', droppers.slice(0, k), 1, true));
        cur.pop();
        for (var j = k; j <= D - 2; j++) {
          cur = finish(add('L', cur.concat([droppers[j]]), 1, true));
          cur.pop();
        }
        lf = add('LF', cur.concat([droppers[D - 1]]), fmt.lfHeats, true);
      }
      var lfWinner = finish(lf)[0];
      add('GF', alive.concat([lfWinner]), fmt.gfHeats, true);
    }

    list.forEach(function (race, i) { race.id = letters(i); });
    return list.map(function (race) {
      return {
        id: race.id,
        side: race.side,
        round: race.round,
        heats: race.heats,
        slots: race._tokens.map(function (t) {
          return t.src.seed != null ? { seed: t.src.seed } : { from: t.src.from.id, place: t.src.place };
        })
      };
    });
  }

  function index(races) {
    var m = dict();
    races.forEach(function (r) { m[r.id] = r; });
    return m;
  }

  /* Stable topological order. Returns null when the structure has a cycle or a dangling source. */
  function topo(races) {
    var done = dict(), out = [], left = races.slice();
    while (left.length) {
      var next = [], progressed = false;
      for (var i = 0; i < left.length; i++) {
        var r = left[i];
        var ok = r.slots.every(function (s) { return s.seed != null || done[s.from]; });
        if (ok) { out.push(r); done[r.id] = true; progressed = true; } else next.push(r);
      }
      if (!progressed) return null;
      left = next;
    }
    return out;
  }

  /* Running order: winners heats in bracket order, each losers heat as soon as its cars are known,
   * then the losers final and the grand final. */
  function defaultOrder(races) {
    var W = races.filter(function (r) { return r.side === 'W'; });
    var L = races.filter(function (r) { return r.side === 'L'; });
    var tail = races.filter(function (r) { return r.side !== 'W' && r.side !== 'L'; });
    var done = dict(), order = [], li = 0;
    function ready(r) { return r.slots.every(function (s) { return s.seed != null || done[s.from]; }); }
    function push(r) { order.push(r.id); done[r.id] = true; }
    W.forEach(function (w) {
      if (!ready(w)) return;
      push(w);
      while (li < L.length && ready(L[li])) push(L[li++]);
    });
    while (li < L.length && ready(L[li])) push(L[li++]);
    tail.forEach(function (r) { if (ready(r)) push(r); });
    if (order.length !== races.length) {
      var t = topo(races);
      return t ? t.map(function (r) { return r.id; }) : races.map(function (r) { return r.id; });
    }
    return order;
  }

  function validOrder(order, races) {
    if (!Array.isArray(order) || order.length !== races.length) return false;
    var byId = index(races), seen = dict();
    for (var i = 0; i < order.length; i++) {
      var r = byId[order[i]];
      if (!r || seen[r.id]) return false;
      var ok = r.slots.every(function (s) { return s.seed != null || seen[s.from]; });
      if (!ok) return false;
      seen[r.id] = true;
    }
    return true;
  }

  /* Text form, one race per line:   C W2: A2 A3 B2 B3    I LF x4: H1 H2 H3 F4    D W2: #1 A1 B1 C3
   * The number after W is the winners round, used to lay the bracket out in columns. */
  function toText(races) {
    return races.map(function (r) {
      return r.id + ' ' + r.side + (r.round ? r.round : '') + (r.heats > 1 ? ' x' + r.heats : '') + ': ' + r.slots.map(function (s) {
        return s.seed != null ? '#' + s.seed : s.from + s.place;
      }).join(' ');
    }).join('\n');
  }

  /* The text with a leading byte-order mark dropped and every line ending turned into \n. */
  function normText(text) {
    var s = text == null ? '' : String(text);
    if (s.charCodeAt(0) === 0xFEFF) s = s.slice(1);
    return s.replace(/\r\n?/g, '\n');
  }

  /* "U+XXXX" of the first character outside tab and printable ASCII, or null. */
  function badChar(line) {
    for (var i = 0; i < line.length; i++) {
      var c = line.charCodeAt(i);
      if (c === 9 || (c >= 32 && c <= 126)) continue;
      if (c >= 0xD800 && c <= 0xDBFF && i + 1 < line.length) {
        var d = line.charCodeAt(i + 1);
        if (d >= 0xDC00 && d <= 0xDFFF) c = 0x10000 + ((c - 0xD800) << 10) + (d - 0xDC00);
      }
      var hx = c.toString(16).toUpperCase();
      while (hx.length < 4) hx = '0' + hx;
      return 'U+' + hx;
    }
    return null;
  }

  var LINE_RE = /^([A-Za-z]+)[ \t]+(LF|GF|W|L)([0-9]{1,4})?(?:[ \t]+x[ \t]*([0-9]{1,4}))?[ \t]*:[ \t]*(.+)$/i;
  var SEED_RE = /^#([0-9]{1,4})$/, FROM_RE = /^([A-Za-z]+)([0-9]{1,4})$/;

  function parseText(text) {
    var races = [], errors = [];
    normText(text).split('\n').forEach(function (raw, ln) {
      var line = raw.replace(/\/\/[^\n]*$/, '').replace(/^[ \t]+|[ \t]+$/g, '');
      if (!line) return;
      var bad = badChar(line);
      if (bad) { errors.push('Line ' + (ln + 1) + ': unexpected character ' + bad + '. Use plain letters, digits, spaces, # and commas.'); return; }
      var m = LINE_RE.exec(line);
      if (!m) { errors.push('Line ' + (ln + 1) + ': expected "ID SIDE: slots", for example "C W2: A2 A3 B2 B3".'); return; }
      var slots = [];
      m[5].split(/[ \t,]+/).forEach(function (tok) {
        var a = SEED_RE.exec(tok), b = FROM_RE.exec(tok);
        if (a) slots.push({ seed: parseInt(a[1], 10) });
        else if (b) slots.push({ from: b[1].toUpperCase(), place: parseInt(b[2], 10) });
        else errors.push('Line ' + (ln + 1) + ': cannot read slot "' + tok + '". Use #3 for seed 3 or A2 for 2nd place of race A.');
      });
      var side = m[2].toUpperCase();
      races.push({ id: m[1].toUpperCase(), side: side, round: side === 'W' && m[3] ? parseInt(m[3], 10) : 0, heats: m[4] ? Math.max(1, parseInt(m[4], 10)) : 1, slots: slots });
    });
    return { races: races, errors: errors };
  }

  function validate(races, n) {
    var errors = [], byId = dict(), seeds = dict(), used = dict();
    if (!races.length) errors.push('The bracket has no races.');
    races.forEach(function (r) {
      if (byId[r.id]) errors.push('Race ' + r.id + ' is defined twice.');
      byId[r.id] = r;
      if (r.slots.length < 2) errors.push('Race ' + r.id + ' needs at least two cars.');
    });
    races.forEach(function (r) {
      r.slots.forEach(function (s) {
        if (s.seed != null) {
          if (s.seed < 1 || (n != null && s.seed > n)) errors.push('Race ' + r.id + ' uses seed ' + s.seed + ', but there are ' + n + ' teams.');
          if (seeds[s.seed]) errors.push('Seed ' + s.seed + ' enters twice (' + seeds[s.seed] + ' and ' + r.id + ').');
          seeds[s.seed] = r.id;
        } else {
          var src = byId[s.from];
          if (!src) { errors.push('Race ' + r.id + ' takes a car from race ' + s.from + ', which does not exist.'); return; }
          if (s.from === r.id) errors.push('Race ' + r.id + ' takes a car from itself.');
          if (s.place < 1 || s.place > src.slots.length) errors.push('Race ' + r.id + ' takes place ' + s.place + ' of race ' + s.from + ', which has ' + src.slots.length + ' cars.');
          var key = s.from + ':' + s.place;
          if (used[key]) errors.push('Place ' + s.place + ' of race ' + s.from + ' feeds two races (' + used[key] + ' and ' + r.id + ').');
          used[key] = r.id;
        }
      });
    });
    if (n != null) for (var i = 1; i <= n; i++) if (!seeds[i]) errors.push('Seed ' + i + ' never enters the bracket.');
    var gf = races.filter(function (r) { return r.side === 'GF'; });
    if (gf.length !== 1) errors.push('The bracket needs exactly one GF race. Found ' + gf.length + '.');
    if (!errors.length && !topo(races)) errors.push('The races depend on each other in a loop.');
    return errors;
  }

  function consumersOf(races) {
    var c = dict();
    races.forEach(function (r) {
      r.slots.forEach(function (s) { if (s.seed == null) c[s.from + ':' + s.place] = r.id; });
    });
    return c;
  }

  /* Column of each race inside its half of the bracket. */
  function layers(races) {
    var byId = index(races), depth = dict();
    function group(r) { return r.side === 'W' ? 'W' : (r.side === 'GF' ? 'GF' : 'L'); }
    (topo(races) || races).forEach(function (r) {
      var d = 0;
      r.slots.forEach(function (s) {
        if (s.seed != null) return;
        var src = byId[s.from];
        if (src && group(src) === group(r) && depth[src.id] != null) d = Math.max(d, depth[src.id] + 1);
      });
      depth[r.id] = d;
    });
    return depth;
  }

  /* Work out who is in each race and what has been decided.
   * results[raceId] = [ {teamId: place, ...} per heat ].  Places are 1-based and may be partial.
   * Returns per-race info plus the ids of races whose stored results no longer match their cars.
   */
  function resolve(races, teams, results, format, order) {
    var fmt = normFormat(format);
    var seedOf = dict();
    teams.forEach(function (t, i) { seedOf[t.id] = i + 1; });
    var info = dict(), cleared = [];
    var sorted = topo(races) || [];
    results = results || {};

    sorted.forEach(function (r) {
      var entrants = r.slots.map(function (s) {
        if (s.seed != null) return teams[s.seed - 1] ? teams[s.seed - 1].id : null;
        var src = info[s.from];
        return src && src.ranking ? (src.ranking[s.place - 1] || null) : null;
      });
      var known = entrants.every(Boolean);
      var n = entrants.length;
      var stored = has(results, r.id) && Array.isArray(results[r.id]) ? results[r.id] : [];
      var touched = false, valid = true, heats = [];
      for (var h = 0; h < r.heats; h++) {
        var map = stored[h] && typeof stored[h] === 'object' ? stored[h] : dict();
        Object.keys(map).forEach(function (tid) {
          touched = true;
          if (entrants.indexOf(tid) < 0) valid = false;
        });
        heats.push(map);
      }
      if (touched && (!known || !valid)) {
        cleared.push(r.id);
        heats = heats.map(function () { return dict(); });
        touched = false;
      }

      var heatInfo = heats.map(function (map) {
        var places = entrants.map(function (e) { return e && has(map, e) ? (map[e] || null) : null; });
        var seen = dict(), complete = known;
        places.forEach(function (p) {
          if (!p || p < 1 || p > n || seen[p]) complete = false;
          seen[p] = true;
        });
        var orderByPlace = null;
        if (complete) {
          orderByPlace = entrants.slice().sort(function (a, b) { return map[a] - map[b]; });
        }
        return { places: places, complete: complete, order: orderByPlace };
      });
      var allDone = known && heatInfo.every(function (hi) { return hi.complete; });

      var standings = null, ranking = null;
      if (r.heats > 1) {
        standings = entrants.map(function (e, i) {
          var row = { team: e, slot: i, pts: 0, wins: 0, seconds: 0, places: [] };
          heatInfo.forEach(function (hi) {
            var p = hi.complete ? hi.places[i] : null;
            row.places.push(p);
            if (p) {
              row.pts += fmt.points[p - 1] != null ? fmt.points[p - 1] : 0;
              if (p === 1) row.wins++;
              if (p === 2) row.seconds++;
            }
          });
          return row;
        });
        /* Head-to-head among the teams level on points: how many times each finished ahead
         * of another team of its group, over the completed heats of this race. */
        standings.forEach(function (row) {
          row.h2h = 0;
          standings.forEach(function (other) {
            if (other === row || other.pts !== row.pts) return;
            row.places.forEach(function (p, h) {
              var q = other.places[h];
              if (p && q && p < q) row.h2h++;
            });
          });
        });
        standings.sort(function (a, b) {
          if (b.pts !== a.pts) return b.pts - a.pts;
          if (b.h2h !== a.h2h) return b.h2h - a.h2h;
          if (b.wins !== a.wins) return b.wins - a.wins;
          if (b.seconds !== a.seconds) return b.seconds - a.seconds;
          var sa = a.team ? seedOf[a.team] : 1e9, sb = b.team ? seedOf[b.team] : 1e9;
          if (sa !== sb) return sa - sb;
          return a.slot - b.slot;
        });
        if (allDone) ranking = standings.map(function (row) { return row.team; });
      } else if (allDone) {
        ranking = heatInfo[0].order;
      }

      info[r.id] = {
        entrants: entrants,
        known: known,
        heats: heatInfo,
        standings: standings,
        ranking: ranking,
        status: !known ? 'waiting' : (allDone ? 'done' : (touched ? 'partial' : 'ready'))
      };
    });

    /* Final classification: grand final places first, then eliminations, latest first. */
    var consumers = consumersOf(races), byId = index(races);
    var seq = (order && validOrder(order, races)) ? order : defaultOrder(races);
    var classification = [];
    var gf = races.filter(function (r) { return r.side === 'GF'; })[0];
    function terminal(r) {
      for (var p = 1; p <= r.slots.length; p++) {
        if (consumers[r.id + ':' + p]) continue;
        var inf = info[r.id];
        classification.push({ rank: classification.length + 1, race: r.id, place: p, team: inf && inf.ranking ? inf.ranking[p - 1] : null });
      }
    }
    if (gf) terminal(gf);
    seq.slice().reverse().forEach(function (id) {
      var r = byId[id];
      if (r && r !== gf) terminal(r);
    });
    var champion = gf && info[gf.id] && info[gf.id].ranking ? info[gf.id].ranking[0] : null;

    return { info: info, cleared: cleared, classification: classification, champion: champion, consumers: consumers };
  }

  function parseTime(s) {
    var m = /^\s*(\d{1,2})[:.h](\d{2})\s*(am|pm)?\s*$/i.exec(String(s || ''));
    if (!m) return 10 * 60;
    var h = parseInt(m[1], 10), mi = parseInt(m[2], 10);
    if (m[3]) {
      var pm = m[3].toLowerCase() === 'pm';
      if (h === 12) h = pm ? 12 : 0; else if (pm) h += 12;
    }
    return (h * 60 + mi) % (24 * 60);
  }

  function fmtTime(min, clock) {
    min = ((Math.round(min) % 1440) + 1440) % 1440;
    var h = Math.floor(min / 60), m = min % 60, mm = (m < 10 ? '0' : '') + m;
    if (clock === '24') return (h < 10 ? '0' : '') + h + ':' + mm;
    var suffix = h >= 12 ? 'pm' : 'am', h12 = h % 12 === 0 ? 12 : h % 12;
    return h12 + ':' + mm + suffix;
  }

  /* Time slots. ev = {start: "10:00", raceMin, heatMin, breaks: [{after, min, label}]}
   * Items: {type: 'race', id, n0, n1, start, end, per, starts} with starts[h] the start of heat
   * h; then the race's breaks {type: 'break', label, start, end, after}, where `after` is the
   * running number of the heat the break follows (it may be inside the series). */
  function schedule(races, order, ev) {
    var byId = index(races);
    var raceMin = Math.max(1, Number(ev.raceMin) || 10), heatMin = Math.max(1, Number(ev.heatMin) || raceMin);
    var t = parseTime(ev.start), n = 0, items = [];
    var breaks = (ev.breaks || []).map(function (b) {
      return { after: parseInt(b.after, 10), len: Number(b.min) || 0, label: b.label || 'Break' };
    }).filter(function (b) { return b.len > 0; });
    order.forEach(function (id) {
      var r = byId[id];
      if (!r) return;
      var per = r.heats > 1 ? heatMin : raceMin;
      var item = { type: 'race', id: id, n0: n + 1, n1: n + r.heats, start: t, end: t, per: per, starts: [] };
      var pauses = [];
      for (var h = 0; h < r.heats; h++) {
        var no = n + 1 + h;
        item.starts.push(t);
        t += per;
        item.end = t;
        breaks.forEach(function (b) {
          if (b.after !== no) return;
          pauses.push({ type: 'break', label: b.label, start: t, end: t + b.len, after: no });
          t += b.len;
        });
      }
      items.push(item);
      items.push.apply(items, pauses);
      n = item.n1;
    });
    return { items: items, end: t, races: n };
  }

  function escHtml(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  /* UTF-8 bytes of a string (lone surrogates become U+FFFD, as TextEncoder does). */
  function utf8(str) {
    var out = [];
    for (var i = 0; i < str.length; i++) {
      var c = str.charCodeAt(i);
      if (c >= 0xD800 && c <= 0xDBFF && i + 1 < str.length) {
        var d = str.charCodeAt(i + 1);
        if (d >= 0xDC00 && d <= 0xDFFF) { c = 0x10000 + ((c - 0xD800) << 10) + (d - 0xDC00); i++; } else c = 0xFFFD;
      } else if (c >= 0xD800 && c <= 0xDFFF) c = 0xFFFD;
      if (c < 0x80) out.push(c);
      else if (c < 0x800) out.push(0xC0 | (c >> 6), 0x80 | (c & 63));
      else if (c < 0x10000) out.push(0xE0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
      else out.push(0xF0 | (c >> 18), 0x80 | ((c >> 12) & 63), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
    }
    return out;
  }

  /* 32-bit FNV-1a of the UTF-8 bytes of str, as 8 lowercase hex digits. */
  function fnv1a(str) {
    var h = 0x811c9dc5, bytes = utf8(String(str));
    for (var i = 0; i < bytes.length; i++) {
      h ^= bytes[i];
      h = Math.imul(h, 0x01000193) >>> 0;
    }
    return ('0000000' + h.toString(16)).slice(-8);
  }

  /* The structure text in the one spelling toText writes. races: a list of races or a text form. */
  function canonicalText(races) {
    return toText(typeof races === 'string' ? parseText(races).races : races);
  }

  /* The code a results sheet carries, written "bracket:<code>" in its header row:
   *   fnv1a(canonicalText(structure) + "\n\n" + seedIds.join("\n"))
   * so it changes when the structure or the seeding changes, and only then. */
  function structureCode(races, seedIds) {
    return fnv1a(canonicalText(races) + '\n\n' + (seedIds || []).map(String).join('\n'));
  }

  return {
    escHtml: escHtml,
    fnv1a: fnv1a,
    canonicalText: canonicalText,
    structureCode: structureCode,
    DEFAULT_FORMAT: DEFAULT_FORMAT,
    normFormat: normFormat,
    letters: letters,
    generate: generate,
    defaultOrder: defaultOrder,
    validOrder: validOrder,
    toText: toText,
    parseText: parseText,
    validate: validate,
    consumersOf: consumersOf,
    layers: layers,
    resolve: resolve,
    schedule: schedule,
    parseTime: parseTime,
    fmtTime: fmtTime,
    topo: topo,
    index: index
  };
})();

if (typeof module !== 'undefined' && module.exports) module.exports = RRCore;
