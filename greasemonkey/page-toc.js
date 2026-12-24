// ==UserScript==
// @name         Page TOC
// @namespace    https://github.com/scillidan/qutebrowser-scripts
// @version      1.0.0
// @description  Minimal h2/h3 table of contents panel with active-section highlight for GitHub README and article pages.
// @match        *://*/*
// @run-at       document-idle
// @grant        GM_addStyle
// @license      MIT
// ==/UserScript==

// Install:
//     Copy or symlink to <config dir>/greasemonkey/page-toc.js (Paths in :version).
//
// Config (recommended):
//     config.bind(",tt", "jseval -q -w main document.dispatchEvent(new Event('page-toc-toggle'))")

(function () {
    'use strict';

    const PANEL_ID = 'page-toc';
    let panel = null;
    let tracked = [];
    let linkRefs = [];
    let lastKey = '';
    let hidden = false;
    let refreshTimer = null;
    let posTimer = null;

    GM_addStyle(`
        #${PANEL_ID} {
            position: fixed; right: 32px; top: 50%; transform: translateY(-50%);
            z-index: 2147483647; box-sizing: border-box;
            width: 210px; max-height: 72vh; overflow-y: auto;
            padding: .5em .6em;
            background: var(--page-toc-bg, #fff); color: var(--page-toc-fg, #000);
            border: 1px solid rgba(128, 128, 128, .35); border-radius: 4px;
            font-family: sans-serif;
            font-size: 14px; line-height: 1.5;
        }
        #${PANEL_ID} ul { list-style: none; margin: 0; padding: 0; }
        #${PANEL_ID} ul ul { padding-left: 1em; }
        #${PANEL_ID} li { margin: 0; }
        #${PANEL_ID} a {
            display: block; color: inherit; text-decoration: none; opacity: .75;
            border-left: 2px solid transparent; padding: .12em 0 .12em .4em;
            white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
        }
        #${PANEL_ID} a.active {
            border-left-color: currentColor; opacity: 1; font-weight: 700;
        }
        h2, h3 { scroll-margin-top: 5rem; }
    `);

    function findRoot() {
        if (location.hostname === 'github.com' || location.hostname.endsWith('.github.com')) {
            // Only README and rendered markdown files, not issue/PR comment bodies.
            return document.querySelector('#readme .markdown-body') ||
                document.querySelector('article.markdown-body');
        }
        return document.querySelector('article') ||
            document.querySelector('main') ||
            document.querySelector('[role="main"]') ||
            document.querySelector('.markdown-body') ||
            document.body;
    }

    // h2 as top level, h3 nested under the preceding h2.
    function buildTwoLevelTree(headings) {
        const roots = [];
        let lastRoot = null;
        let seq = 0;
        for (const h of headings) {
            if (!h.id) {
                let id;
                do { id = 'page-toc-heading-' + seq++; } while (document.getElementById(id));
                h.id = id;
            }
            const label = h.textContent.replace(/\s+/g, ' ').trim();
            const node = { id: h.id, label, children: [] };
            if (h.tagName === 'H2') {
                roots.push(node);
                lastRoot = node;
            } else if (lastRoot) {
                lastRoot.children.push(node);
            } else {
                // h3 before the first h2: keep it at top level.
                roots.push(node);
            }
        }
        return roots;
    }

    function render(roots, flat) {
        const refs = [];
        const makeUl = nodes => {
            const ul = document.createElement('ul');
            for (const n of nodes) {
                const li = document.createElement('li');
                const a = document.createElement('a');
                a.setAttribute('href', '#' + encodeURIComponent(n.id));
                a.textContent = n.label;
                li.appendChild(a);
                ul.appendChild(li);
                refs.push({ id: n.id, el: a });
                if (n.children.length) ul.appendChild(makeUl(n.children));
            }
            return ul;
        };

        tracked = flat.map(h => ({ id: h.id, el: h }));
        linkRefs = refs;
        if (!panel) {
            panel = document.createElement('div');
            panel.id = PANEL_ID;
            document.body.appendChild(panel);
        }
        panel.replaceChildren(makeUl(roots));
        updatePosition();
    }

    function parseRgb(color) {
        const m = color && color.match(
            /rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,\s/]+([\d.]+))?\s*\)/
        );
        if (!m || (m[4] !== undefined && Number(m[4]) < 0.5)) return null;
        return [Number(m[1]), Number(m[2]), Number(m[3])];
    }

    function contrast(c1, c2) {
        const lum = ([r, g, b]) => {
            const f = v => {
                v /= 255;
                return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
            };
            return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
        };
        const a = lum(c1), b = lum(c2);
        return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    }

    function applyPanelColors() {
        if (!panel) return;
        const prevVisibility = panel.style.visibility;
        panel.style.visibility = 'hidden';
        let bg = null;
        try {
            const rect = panel.getBoundingClientRect();
            const x = Math.round(rect.width ? rect.left + rect.width / 2 : window.innerWidth - 24);
            const y = Math.round(rect.height ? rect.top + rect.height / 2 : window.innerHeight / 2);
            for (let el = document.elementFromPoint(x, y); el; el = el.parentElement) {
                bg = parseRgb(getComputedStyle(el).backgroundColor);
                if (bg) break;
            }
        } catch { /* sampling is best-effort */ } finally {
            panel.style.visibility = prevVisibility || '';
        }
        bg = bg || [255, 255, 255];
        const inverse = [255 - bg[0], 255 - bg[1], 255 - bg[2]];
        // Pure inversion fails on mid-grey backgrounds; fall back to black/white.
        const fg = contrast(bg, inverse) >= 4.5 ? inverse
            : (contrast(bg, [0, 0, 0]) > contrast(bg, [255, 255, 255]) ? [0, 0, 0] : [255, 255, 255]);
        panel.style.setProperty('--page-toc-bg', `rgb(${bg.join(', ')})`);
        panel.style.setProperty('--page-toc-fg', `rgb(${fg.join(', ')})`);
    }

    function updatePosition() {
        if (!panel || !tracked.length) return;
        const limit = Math.min((window.innerHeight || 800) * 0.3, 200);
        let activeId = tracked[0].id;
        for (const item of tracked) {
            if (item.el.getBoundingClientRect().top <= limit) activeId = item.id;
            else break;
        }
        for (const { id, el } of linkRefs) el.classList.toggle('active', id === activeId);
        applyPanelColors();
    }

    function refresh() {
        if (hidden) {
            if (panel) panel.remove();
            panel = null;
            return;
        }
        const root = findRoot();
        const headings = root ? Array.from(root.querySelectorAll('h2, h3'))
            .filter(h => h.textContent.trim() &&
                (!panel || !panel.contains(h)) &&
                !(h.closest && h.closest('details:not([open])'))) : [];

        if (headings.length < 2) {
            if (panel) panel.remove();
            panel = null;
            lastKey = '';
            return;
        }

        const tree = buildTwoLevelTree(headings);
        const key = headings.map(h => `${h.tagName}#${h.id}:${h.textContent}`).join('|');
        if (panel && key === lastKey) return;
        lastKey = key;
        render(tree, headings);
    }

    function scheduleRefresh() {
        clearTimeout(refreshTimer);
        refreshTimer = setTimeout(refresh, 150);
    }

    // Remove leftover panels from older script versions still in the live DOM.
    for (const stale of document.querySelectorAll('#qb-smart-toc, #edge-toc, #page-toc')) {
        stale.remove();
    }
    refresh();
    document.addEventListener('turbo:load', scheduleRefresh);
    // Bound in qutebrowser config.py via :jseval document.dispatchEvent(...).
    document.addEventListener('page-toc-toggle', () => {
        hidden = !hidden;
        lastKey = '';
        refresh();
    });
    window.addEventListener('popstate', scheduleRefresh);
    // Capture phase also catches scrolling inside nested page containers.
    window.addEventListener('scroll', () => {
        if (posTimer) return;
        posTimer = setTimeout(() => {
            posTimer = null;
            updatePosition();
        }, 80);
    }, { capture: true, passive: true });
    window.addEventListener('resize', updatePosition);
    new MutationObserver(mutations => {
        if (mutations.some(m => !panel || !panel.contains(m.target))) scheduleRefresh();
    }).observe(document.body, { childList: true, subtree: true });
})();
