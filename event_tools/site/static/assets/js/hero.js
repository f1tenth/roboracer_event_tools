/* Home page: roboracer.ai's hero clips behind the title. No dependencies.

   Ported from roboracer.ai (f1tenth/roboracer-site: src/components/ui/HeroChapter.tsx,
   the clip sequencer, and src/lib/media.ts, the choice of encode), without the scroll
   choreography of its landing page.

   The clips are listed in the page (<template class="hero__clips">), each with its
   encodes (width, average Mbit/s, bytes). Two stacked <video> elements take turns: one
   plays a clip while the other loads the next, which starts downloading once the playing
   clip is fully buffered or 3 s before its end (until then the playing clip has the whole
   connection) and crossfades in over 0.9 s. After the last clip the cycle restarts at
   data-loop-from: the opening clip plays once.

   The encode is chosen per clip, as it starts loading, the way roboracer.ai does:
   Save-Data, a cellular link or anything slower than 4g gets the lowest; a phone at most
   1280 px; never more than the first encode that covers the hero at the screen's pixel
   ratio; within that, the highest encode whose bitrate fits the link with 30 % headroom.
   The link is what this tab's clip downloads measured, else the browser's own estimate
   (Chromium only), else 9 Mbit/s. A clip that keeps waiting for data rules its encode
   and every one above it out for the rest of the session, and the next clip comes in
   lower. So a fast connection gets 1920 or 2560 px clips, a slow one 960 px.

   The poster (the first clip's first frame) stays when the visitor asks for reduced
   motion, without JavaScript, and when a clip cannot load. The video pauses while the
   hero is out of view, and on the pause button (WCAG 2.2.2). */
(function () {
	'use strict';

	var hero = document.querySelector('.hero');
	var list = hero && hero.querySelector('template.hero__clips');
	var footage = hero && hero.querySelector('.hero__footage');
	var button = hero && hero.querySelector('.hero__pause');
	if (!list || !footage || !list.content || !window.matchMedia || !window.requestAnimationFrame) return;
	if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

	var clips = Array.prototype.map.call(list.content.children, function (clip) {
		return Array.prototype.map.call(clip.querySelectorAll('source'), function (s) {
			return { src: s.getAttribute('src'), width: +s.getAttribute('data-width') || 0,
				mbps: +s.getAttribute('data-mbps') || 0, bytes: +s.getAttribute('data-bytes') || 0 };
		}).filter(function (s) { return s.src; }).sort(function (x, y) { return x.width - y.width; });
	}).filter(function (ladder) { return ladder.length > 0; });
	var els = footage.querySelectorAll('video');
	if (clips.length === 0 || els.length < 2) return;
	var loopFrom = Math.min(Math.max(0, parseInt(list.getAttribute('data-loop-from'), 10) || 0), clips.length - 1);

	/* ---------------------------------------------------------------- the link */

	var DOWNLINK_CAP_MBPS = 10;      // Chromium caps navigator.connection.downlink at 10
	var CAPPED_DOWNLINK_MBPS = 12;   // what "10 or more" is taken as: the 1920 encodes
	var NO_API_MBPS = 9;             // Safari, Firefox: until a clip has been measured
	var STREAM_HEADROOM = 1.3;
	var MIN_SAMPLE_MS = 400;
	var MIN_SAMPLE_BYTES = 200000;
	var MAX_SAMPLE_MBPS = 60;
	var EWMA = 0.5;
	var STALL_FACTOR = 0.6;
	var PHONE_MAX_WIDTH = 1280;
	var DISPLAY_FIT = 0.9;
	var LINK_KEY = 'rr-link';
	var SEEN_MAX = 40;
	var desktop = window.matchMedia('(min-width: 48rem) and (min-height: 34rem)');

	/* In sessionStorage, so the next page of this site in the tab keeps what was learnt */
	var link = { est: null, ceiling: null, seen: [] };
	try {
		var saved = JSON.parse(window.sessionStorage.getItem(LINK_KEY) || 'null');
		if (saved && typeof saved.est === 'number' && saved.est > 0) link.est = saved.est;
		if (saved && typeof saved.ceiling === 'number' && saved.ceiling > 0) link.ceiling = saved.ceiling;
		if (saved && Array.isArray(saved.seen)) link.seen = saved.seen.filter(function (k) { return typeof k === 'string'; }).slice(-SEEN_MAX);
	} catch (e) { /* storage blocked: this page only */ }

	function save() {
		try { window.sessionStorage.setItem(LINK_KEY, JSON.stringify(link)); } catch (e) { /* blocked */ }
	}

	/* A clip's first download burst updates the estimate; each file counts once a session
	   (a second play comes from the cache). A short burst only ever raises it. */
	function recordTransfer(bytes, ms, key) {
		if (!(bytes >= MIN_SAMPLE_BYTES) || !(ms > 0)) return;
		if (key) {
			if (link.seen.indexOf(key) !== -1) return;
			link.seen = link.seen.concat([key]).slice(-SEEN_MAX);
		}
		if (ms < MIN_SAMPLE_MS) {
			var floor = Math.min(MAX_SAMPLE_MBPS, bytes * 8 / MIN_SAMPLE_MS / 1000);
			if (link.est === null || floor > link.est) link.est = floor;
			save();
			return;
		}
		var mbps = Math.min(MAX_SAMPLE_MBPS, bytes * 8 / ms / 1000);
		link.est = link.est === null ? mbps : link.est + EWMA * (mbps - link.est);
		save();
	}

	/* The link could not carry an encode of this bitrate: it and those above are out. */
	function markStall(mbps) {
		link.ceiling = link.ceiling === null ? mbps : Math.min(link.ceiling, mbps);
		var drop = mbps * STALL_FACTOR;
		link.est = link.est === null ? drop : Math.min(link.est, drop);
		save();
	}

	function estimate() {
		if (link.est !== null) return link.est;
		var c = navigator.connection;
		var d = c && c.downlink;
		if (typeof d === 'number' && d > 0) return d >= DOWNLINK_CAP_MBPS ? CAPPED_DOWNLINK_MBPS : d;
		return null;
	}

	/* Physical pixels the footage covers: a 16:9 frame cropped to the hero, at the pixel
	   ratio capped at 2 */
	function coverWidth() {
		var dpr = Math.min(window.devicePixelRatio || 1, 2);
		return Math.ceil(Math.max(hero.clientWidth, hero.clientHeight * 16 / 9) * dpr);
	}

	function pick(ladder) {
		var lowest = ladder[0];
		var c = navigator.connection;
		if (c && (c.saveData || c.type === 'cellular' || (c.effectiveType && c.effectiveType !== '4g'))) return lowest;
		var maxWidth = desktop.matches ? Infinity : PHONE_MAX_WIDTH;
		var cover = coverWidth();
		for (var i = 0; i < ladder.length; i++) {
			if (ladder[i].width >= cover * DISPLAY_FIT) { maxWidth = Math.min(maxWidth, ladder[i].width); break; }
		}
		var est = estimate();
		var budget = (est === null ? NO_API_MBPS : est) / STREAM_HEADROOM;
		var choice = lowest;
		for (i = 0; i < ladder.length; i++) {
			var r = ladder[i];
			if (r.width > maxWidth) break;
			if (link.ceiling !== null && r.mbps >= link.ceiling) break;
			if (r.mbps <= budget) choice = r;
		}
		return choice;
	}

	/* ---------------------------------------------------------------- the clips */

	var CROSSFADE_S = 0.9;
	var PRELOAD_LEAD_S = 3;
	var STALL_MS = 1500;
	var STALL_WINDOW_MS = 10000;
	var MEASURE_MIN_S = 1.5;
	var MEASURE_AFTER_MS = 1500;
	var HAVE_FUTURE_DATA = 3;

	var loads = [null, null];   // per element: {ladder, source, t0, started, done, retried}
	var waits = [null, null];   // per element: {since, started, past: [[end, ms]]}
	var stallTimers = [0, 0];
	var active = [els[0]];      // what the pause acts on: the clip on screen (two in a fade)
	var cur = 0;                // the element on screen
	var clip = 0;               // the clip it plays
	var fading = false, queued = false, waiting = false, stopped = false;
	var paused = false, hidden = false;
	var raf = 0, fadeTimer = 0, gapTimer = 0, pending = null;

	function held() { return paused || hidden; }
	function after(i) { return i + 1 < clips.length ? i + 1 : loopFrom; }
	function slot(el) { return el === els[0] ? 0 : 1; }
	function isLowest(l) { return l.source === l.ladder[0]; }
	function fullyBuffered(v) {
		var r = v.buffered;
		return r.length > 0 && isFinite(v.duration) && r.end(r.length - 1) >= v.duration - 0.25;
	}

	function play(el) {
		var p = el.play();
		if (p && p.catch) {
			p.catch(function (err) {
				/* Autoplay refused (a power-saving mode): show the button as paused */
				if (err && err.name === 'NotAllowedError' && !paused) setPaused(true);
			});
		}
	}

	function setClip(k, i) {
		var el = els[k];
		var ladder = clips[i];
		var source = pick(ladder);
		loads[k] = { ladder: ladder, source: source, t0: performance.now(), started: false, done: false, retried: false };
		waits[k] = null;
		el.preload = 'auto';
		el.src = source.src;
		el.load();
	}

	function drop(el) {
		el.removeAttribute('src');
		el.load();
	}

	function queueNext() {
		if (queued || hidden) return;
		queued = true;
		setClip(1 - cur, after(clip));
	}

	/* Throughput: what a clip downloaded in its first burst (to the first suspend, the
	   whole file, or 1.5 s), over the time it took */
	function measure(k, suspended) {
		var l = loads[k];
		var el = els[k];
		if (!l || !l.started || l.done) return;
		var d = el.duration;
		var r = el.buffered;
		if (!isFinite(d) || d <= 0 || r.length === 0) return;
		var have = r.end(r.length - 1);
		var full = have >= d - 0.25;
		var elapsed = performance.now() - l.t0;
		if (!full && !suspended && elapsed < MEASURE_AFTER_MS) return;
		if (!full && have < MEASURE_MIN_S) {
			if (suspended) l.done = true;
			return;
		}
		l.done = true;
		var file = l.source.bytes || l.source.mbps * 1e6 * d / 8;
		recordTransfer(full ? file : file * have / d, elapsed, l.source.src);
	}

	/* After a stall or a resize, the queued clip reloads in the encode chosen now, if it
	   has not started */
	function reselectQueued() {
		var k = 1 - cur;
		var n = els[k];
		if (!queued || fading || !n.paused || !loads[k]) return;
		var next = pick(clips[after(clip)]);
		if (next !== loads[k].source) setClip(k, after(clip));
	}

	/* The clip on screen reached its end before the next could play: past STALL_MS of
	   holding its last frame, the next clip's encode counts as stalled */
	function armGap() {
		window.clearTimeout(gapTimer);
		var l = loads[1 - cur];
		if (held() || !l || isLowest(l)) return;
		var v = els[cur];
		var left = isFinite(v.duration) ? Math.max(0, v.duration - v.currentTime) : 0;
		gapTimer = window.setTimeout(function () {
			if (stopped || !waiting || held()) return;
			markStall(l.source.mbps);
			reselectQueued();
		}, left * 1000 + STALL_MS);
	}

	function advance() {
		if (fading || waiting || stopped || held()) return;
		var v = els[cur];
		var n = els[1 - cur];
		queueNext();
		if (n.readyState < HAVE_FUTURE_DATA) {
			waiting = true;
			var fn = function () {
				window.clearTimeout(gapTimer);
				pending = null;
				waiting = false;
				advance();
			};
			pending = { el: n, fn: fn };
			n.addEventListener('canplay', fn, { once: true });
			armGap();
			return;
		}
		fading = true;
		var next = after(clip);
		n.style.zIndex = '1';
		v.style.zIndex = '0';
		active = [v, n];
		play(n);
		n.classList.add('is-shown');
		fadeTimer = window.setTimeout(function () {
			if (stopped) return;
			v.pause();
			v.classList.remove('is-shown');
			/* A clip cut short lets go of its download */
			if (!fullyBuffered(v)) drop(v);
			clip = next;
			cur = 1 - cur;
			active = [n];
			queued = false;
			fading = false;
		}, CROSSFADE_S * 1000);
	}

	function tick() {
		if (stopped) return;
		var v = els[cur];
		var d = v.duration;
		if (!fading && isFinite(d) && d > 0) {
			if (!queued && (fullyBuffered(v) || v.currentTime >= d - PRELOAD_LEAD_S)) queueNext();
			if (!v.paused && v.currentTime >= d - CROSSFADE_S) advance();
		}
		raf = window.requestAnimationFrame(tick);
	}

	/* Give up on the video: the poster stays */
	function stop() {
		stopped = true;
		window.cancelAnimationFrame(raf);
		window.clearTimeout(fadeTimer);
		window.clearTimeout(gapTimer);
		stallTimers.forEach(function (t) { window.clearTimeout(t); });
		Array.prototype.forEach.call(els, function (el) {
			el.pause();
			el.classList.remove('is-shown');
			drop(el);
		});
		if (button) button.hidden = true;
	}

	/* A clip that fails to load tries its lowest encode once, then the poster stays */
	function onError(e) {
		var el = e.currentTarget;
		var k = slot(el);
		var l = loads[k];
		if (stopped || !el.getAttribute('src') || !l) return;
		if (!l.retried && !isLowest(l)) {
			l.retried = true;
			l.source = l.ladder[0];
			l.t0 = performance.now();
			l.started = false;
			l.done = true;   // not a measure of the link
			el.src = l.source.src;
			el.load();
			if (el === els[cur] && !held()) play(el);
			return;
		}
		stop();
	}

	/* Stall watch: waiting for data over STALL_MS, in one wait or added up over the last
	   STALL_WINDOW_MS (the start-up wait aside), rules the encode out and moves on */
	function waited(w, now) {
		w.past = w.past.filter(function (p) { return now - p[0] < STALL_WINDOW_MS; });
		return w.past.reduce(function (sum, p) { return sum + p[1]; }, 0) + (w.since === null ? 0 : now - w.since);
	}

	function stall(k) {
		var el = els[k];
		var l = loads[k];
		if (stopped || el.paused || !l) return;
		markStall(l.source.mbps);
		reselectQueued();
		if (k === cur && !fading) advance();
	}

	function onWaiting(e) {
		var k = slot(e.currentTarget);
		var l = loads[k];
		if (held() || !l || isLowest(l)) return;
		var w = waits[k] || { since: null, started: false, past: [] };
		waits[k] = w;
		var now = performance.now();
		if (w.since === null) w.since = now;
		window.clearTimeout(stallTimers[k]);
		stallTimers[k] = window.setTimeout(function () { stall(k); }, Math.max(0, STALL_MS - waited(w, now)));
	}

	function onFlowing(e) {
		var el = e.currentTarget;
		var k = slot(el);
		window.clearTimeout(stallTimers[k]);
		if (e.type === 'playing' && k === cur && !fading) el.classList.add('is-shown');
		var w = waits[k];
		if (!w || w.since === null) return;
		var now = performance.now();
		if (w.started) w.past.push([now, now - w.since]);
		w.since = null;
		if (e.type !== 'playing') return;
		w.started = true;
		if (waited(w, now) >= STALL_MS) stall(k);
	}

	Array.prototype.forEach.call(els, function (el) {
		el.addEventListener('waiting', onWaiting);
		el.addEventListener('loadstart', function (e) {
			var l = loads[slot(e.currentTarget)];
			if (!l) return;
			l.t0 = performance.now();
			l.started = true;
		});
		['playing', 'pause', 'ended', 'emptied'].forEach(function (type) { el.addEventListener(type, onFlowing); });
		['progress', 'suspend'].forEach(function (type) {
			el.addEventListener(type, function (e) { measure(slot(e.currentTarget), e.type === 'suspend'); });
		});
		/* Only the clip on screen: the outgoing one ends just after the switch */
		el.addEventListener('ended', function (e) { if (e.currentTarget === els[cur]) advance(); });
		el.addEventListener('error', onError);
	});
	if (desktop.addEventListener) desktop.addEventListener('change', reselectQueued);

	/* ---------------------------------------------------------------- pause and view */

	function hold() {
		window.clearTimeout(gapTimer);
		/* Out of view, a next clip still downloading lets go of the connection */
		if (!hidden || fading || !queued) return;
		var n = els[1 - cur];
		if (!n.paused || fullyBuffered(n)) return;
		if (pending) pending.el.removeEventListener('canplay', pending.fn);
		pending = null;
		waiting = false;
		queued = false;
		drop(n);
	}

	function resume() {
		if (stopped || fading) return;
		if (waiting) { armGap(); return; }
		var v = els[cur];
		var d = v.duration;
		if (v.ended || (isFinite(d) && d > 0 && v.currentTime >= d - CROSSFADE_S)) advance();
	}

	function sync() {
		if (stopped) return;
		if (held()) {
			active.forEach(function (el) { el.pause(); });
			hold();
		} else {
			active.forEach(function (el) { if (!el.ended) play(el); });
			resume();
		}
	}

	function setPaused(p) {
		paused = p;
		if (button) button.setAttribute('aria-pressed', p ? 'true' : 'false');
		sync();
	}

	if (button) {
		button.hidden = false;
		button.addEventListener('click', function () { setPaused(!paused); });
	}

	if ('IntersectionObserver' in window) {
		new IntersectionObserver(function (entries) {
			var out = !entries[entries.length - 1].isIntersecting;
			if (out === hidden) return;
			hidden = out;
			sync();
		}).observe(hero);
	}

	hero.classList.add('has-footage');
	setClip(0, 0);
	if (!held()) play(els[0]);
	raf = window.requestAnimationFrame(tick);
})();
