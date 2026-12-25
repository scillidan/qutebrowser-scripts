import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "greasemonkey" / "page-toc.js"

# Minimal DOM stub to exercise the userscript's rendering logic under Node.
DOM_STUB = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const code = fs.readFileSync(process.argv[1], 'utf8');

class El {
    constructor(tag) {
        this.tagName = tag.toUpperCase();
        this.children = [];
        this.parent = null;
        this.id = '';
        this.textContent = '';
        this.attrs = {};
        this.style = { setProperty: (k, v) => { this.style[k] = v; } };
        this._classes = new Set();
        this._top = 0;
        this.classList = {
            toggle: (c, force) => {
                if (force) this._classes.add(c); else this._classes.delete(c);
            },
            contains: c => this._classes.has(c),
        };
    }
    appendChild(c) { c.parent = this; this.children.push(c); return c; }
    replaceChildren(...nodes) {
        this.children = [];
        for (const n of nodes) this.appendChild(n);
    }
    remove() {
        if (this.parent) {
            this.parent.children = this.parent.children.filter(c => c !== this);
        }
        this.parent = null;
    }
    contains(el) {
        while (el) { if (el === this) return true; el = el.parent; }
        return false;
    }
    closest(sel) {
        if (sel !== 'details:not([open])') return null;
        let n = this;
        while (n) { if (n.tagName === 'DETAILS') return n; n = n.parent; }
        return null;
    }
    getBoundingClientRect() { return { top: this._top }; }
    setAttribute(k, v) { this.attrs[k] = v; }
    getAttribute(k) { return this.attrs[k]; }
    _walk(out = []) {
        for (const c of this.children) { out.push(c); c._walk(out); }
        return out;
    }
    querySelectorAll(sel) {
        if (sel === 'h2, h3') {
            return this._walk().filter(e => /^H[23]$/.test(e.tagName));
        }
        return [];
    }
}

function heading(tag, text, top = 0, id = '') {
    const h = new El(tag);
    h.textContent = text;
    h._top = top;
    h.id = id;
    return h;
}

function run(opts) {
    const { hostname, selectors = {}, bodyChildren = [],
        bg = 'rgb(255, 255, 255)' } = opts;
    const body = new El('body');
    body._bg = bg;
    const listeners = {};
    const timers = new Map();
    let nextTimerId = 1;
    const flushTimers = () => {
        for (const [id, fn] of [...timers]) { timers.delete(id); fn(); }
    };
    const doc = {
        body,
        createElement: tag => {
            const el = new El(tag);
            el.ownerBody = body;
            return el;
        },
        getElementById: id => body._walk().find(e => e.id === id) || null,
        querySelector: sel => selectors[sel] || null,
        querySelectorAll: sel => {
            if (sel === '#qb-smart-toc, #edge-toc, #page-toc') {
                return body.children.filter(
                    e => ['qb-smart-toc', 'edge-toc', 'page-toc'].includes(e.id)
                );
            }
            return [];
        },
        elementFromPoint: () => body,
        addEventListener: (ev, fn) => { listeners[ev] = fn; },
    };
    for (const c of bodyChildren) body.appendChild(c);
    const sandbox = {
        document: doc,
        window: {
            innerWidth: 1200,
            innerHeight: 800,
            addEventListener: (ev, fn) => { listeners[ev] = fn; },
        },
        getComputedStyle: el => ({ backgroundColor: el._bg || 'rgba(0, 0, 0, 0)' }),
        location: { hostname },
        MutationObserver: class { observe() {} },
        GM_addStyle: () => {},
        setTimeout: fn => { const id = nextTimerId++; timers.set(id, fn); return id; },
        clearTimeout: id => timers.delete(id),
        console,
    };
    vm.runInNewContext(code, sandbox);
    const panel = body.children.find(e => e.id === 'page-toc');
    return { panel, body, listeners, flushTimers };
}
"""

CHECKS = r"""
// 1. h2/h3 tree only, active highlight tracks scroll, key-event toggles panel.
{
    const article = new El('article');
    article.appendChild(heading('h1', 'Page Title', -100));
    const h2a = heading('h2', 'Usage <script>', -20);
    const h3a = heading('h3', 'Sub A', 250);
    const h2b = heading('h2', 'Install & Setup', 500);
    article.appendChild(h2a); article.appendChild(h3a); article.appendChild(h2b);

    const { body, listeners, flushTimers } = run({
        hostname: 'example.com', selectors: { article }, bodyChildren: [article],
    });
    assert.strictEqual(body.children.find(e => e.id === 'page-toc'), undefined,
        'panel starts closed');
    listeners['page-toc-toggle']();
    const panel = body.children.find(e => e.id === 'page-toc');
    assert(panel, 'panel should exist after toggle');
    assert.strictEqual(panel.children.length, 1);
    assert.strictEqual(panel.children[0].tagName, 'UL');

    const uls = panel._walk().filter(e => e.tagName === 'UL');
    assert.strictEqual(uls.length, 2, 'h3 nested under h2');
    const links = panel._walk().filter(e => e.tagName === 'A');
    assert.deepStrictEqual(
        links.map(a => a.textContent),
        ['Usage <script>', 'Sub A', 'Install & Setup'],
    );
    assert.deepStrictEqual(
        links.filter(a => a.classList.contains('active')).map(a => a.textContent),
        ['Usage <script>'],
    );
    assert.strictEqual(panel.style['--page-toc-bg'], 'rgb(255, 255, 255)');
    assert.strictEqual(panel.style['--page-toc-fg'], 'rgb(0, 0, 0)');

    h2a._top = -400; h3a._top = 40;
    listeners.scroll();
    flushTimers();
    assert.deepStrictEqual(
        links.filter(a => a.classList.contains('active')).map(a => a.textContent),
        ['Sub A'],
    );

    // Toggle event removes the panel, then recreates it on second press.
    listeners['page-toc-toggle']();
    assert.strictEqual(body.children.find(e => e.id === 'page-toc'), undefined);
    listeners['page-toc-toggle']();
    assert(body.children.find(e => e.id === 'page-toc'));
}

// 2. Fewer than 2 h2/h3 headings (h1 does not count): no panel.
{
    const article = new El('article');
    article.appendChild(heading('h1', 'Title'));
    article.appendChild(heading('h2', 'Only one h2'));
    const r = run({
        hostname: 'example.com', selectors: { article }, bodyChildren: [article],
    });
    r.listeners['page-toc-toggle']();
    assert(!r.body.children.find(e => e.id === 'page-toc'));
}

// 3. GitHub non-README ignored; stale panels removed; h3 ids generated.
{
    const other = new El('div');
    other.appendChild(heading('h2', 'A'));
    other.appendChild(heading('h2', 'B'));
    const otherRun = run({ hostname: 'github.com', bodyChildren: [other] });
    otherRun.listeners['page-toc-toggle']();
    assert(!otherRun.body.children.find(e => e.id === 'page-toc'));

    const md = new El('article');
    const stale1 = new El('div'); stale1.id = 'qb-smart-toc';
    const stale2 = new El('div'); stale2.id = 'edge-toc';
    md.appendChild(heading('h1', 'Repo Title', -100));
    md.appendChild(heading('h2', 'A', -10, 'existing-id'));
    md.appendChild(heading('h3', 'Sub A', 300));
    md.appendChild(heading('h2', 'B', 600));
    const r3 = run({
        hostname: 'github.com',
        selectors: { '#readme .markdown-body': md },
        bodyChildren: [md, stale1, stale2],
    });
    const { body, listeners } = r3;
    assert.strictEqual(stale1.parent, null);
    assert.strictEqual(stale2.parent, null);
    assert.strictEqual(body.children.filter(e => e.id === 'page-toc').length, 0);
    listeners['page-toc-toggle']();
    assert.strictEqual(body.children.filter(e => e.id === 'page-toc').length, 1);
    const panel = body.children.find(e => e.id === 'page-toc');
    const links = panel._walk().filter(e => e.tagName === 'A');
    assert.deepStrictEqual(links.map(a => a.textContent), ['A', 'Sub A', 'B']);
    assert.strictEqual(links[0].getAttribute('href'), '#existing-id');
    assert.strictEqual(md.children[2].id, 'page-toc-heading-0');
}

// 4. Panel background matches page bg; foreground inverts (with contrast fallback).
{
    for (const [bg, expectedFg] of [
        ['rgb(255, 255, 255)', 'rgb(0, 0, 0)'],
        ['rgb(0, 0, 0)', 'rgb(255, 255, 255)'],
        ['rgb(20, 40, 80)', 'rgb(235, 215, 175)'],
        ['rgb(128, 128, 128)', 'rgb(0, 0, 0)'],
    ]) {
        const article = new El('article');
        article.appendChild(heading('h2', 'One', 0));
        article.appendChild(heading('h2', 'Two', 500));
        const r = run({
            hostname: 'example.com', selectors: { article },
            bodyChildren: [article], bg,
        });
        r.listeners['page-toc-toggle']();
        const panel = r.body.children.find(e => e.id === 'page-toc');
        assert.strictEqual(panel.style['--page-toc-bg'], bg);
        assert.strictEqual(panel.style['--page-toc-fg'], expectedFg, bg);
    }
}
console.log('page-toc checks passed');
"""


@unittest.skipIf(shutil.which("node") is None, "node is not installed")
class PageTocTest(unittest.TestCase):
    def test_toc_rendering(self):
        result = subprocess.run(
            ["node", "-e", DOM_STUB + CHECKS, str(SCRIPT)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
