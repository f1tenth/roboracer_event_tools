/* Event site: the menu button of the top bar on small screens, and no autoplay for
   visitors who ask for reduced motion. No dependencies. Without JavaScript the page
   links stay visible under the wordmark. */
(function () {
	'use strict';

	var bar = document.querySelector('.site-bar');
	var button = bar && bar.querySelector('.site-menu-button');
	var nav = bar && document.getElementById('site-nav');

	if (button && nav) {
		var wide = window.matchMedia('(min-width: 75rem)');

		var setOpen = function (open) {
			bar.classList.toggle('is-open', open);
			button.setAttribute('aria-expanded', open ? 'true' : 'false');
		};

		button.addEventListener('click', function () {
			setOpen(button.getAttribute('aria-expanded') !== 'true');
		});

		document.addEventListener('keydown', function (event) {
			if (event.key === 'Escape' && bar.classList.contains('is-open')) {
				setOpen(false);
				button.focus();
			}
		});

		/* A click outside the bar closes the menu; so does growing past the breakpoint. */
		document.addEventListener('click', function (event) {
			if (bar.classList.contains('is-open') && !bar.contains(event.target)) setOpen(false);
		});
		var onWide = function () { if (wide.matches) setOpen(false); };
		if (wide.addEventListener) wide.addEventListener('change', onWide);
		else if (wide.addListener) wide.addListener(onWide);
	}

	/* Reduced motion: looping clips wait for the play button. */
	if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
		Array.prototype.forEach.call(document.querySelectorAll('video[autoplay]'), function (video) {
			if (video.closest('.rr-gallery')) return;   /* gallery.js handles its previews */
			video.removeAttribute('autoplay');
			video.pause();
		});
	}
})();
