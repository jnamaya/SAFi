const MERMAID_URL = new URL('../lib/mermaid.min.js', import.meta.url);
const MERMAID_INTEGRITY = 'sha384-EOXBFmc3gx5mb+vn0vPvvGqACToJD24hhacX5Yx+8NUUQrHIle/Qi5Bg9o3zKwW2';
const MERMAID_SOURCE_LIMIT = 20000;
const PENDING_SELECTOR = '.diagram-block[data-diagram-state="pending"]';

const BASE_CONFIG = {
    startOnLoad: false,
    securityLevel: 'strict',
    suppressErrorRendering: true,
    fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif',
    htmlLabels: false,
};

const DIAGRAM_LAYOUT = {
    flowchart: { padding: 12, nodeSpacing: 40, rankSpacing: 44 },
};

function hexToRgb(hex) {
    const match = /^#([0-9a-f]{6})$/i.exec(String(hex).trim());
    return match ? [1, 3, 5].map(i => parseInt(match[1].slice(i, i + 2), 16)) : null;
}

function mix(a, b, weight) {
    const ca = hexToRgb(a);
    const cb = hexToRgb(b);
    if (!ca || !cb) return null;
    return '#' + ca.map((v, i) =>
        Math.round(v * weight + cb[i] * (1 - weight)).toString(16).padStart(2, '0')).join('');
}

function themeVariables() {
    const root = document.documentElement;
    const dark = root.classList.contains('dark');
    const computed = getComputedStyle(root);
    const read = (name, fallback) => computed.getPropertyValue(name).trim() || fallback;
    const fg = read('--fg', dark ? '#f5f5f5' : '#0a0a0a');
    const accent = read('--accent', dark ? '#22c55e' : '#16a34a');
    const surface = read('--diagram-surface', dark ? '#0d1117' : '#ffffff');
    const line = dark ? '#6b7280' : '#9ca3af';
    const fill = mix(accent, surface, 0.16) || (dark ? '#1f2937' : '#f3f4f6');
    const fillAlt = mix(accent, surface, 0.06) || (dark ? '#161d27' : '#f9fafb');
    const pie = mix(accent, fg, 1) && [0.95, 0.8, 0.65, 0.5, 0.35, 0.25, 0.15, 0.08]
        .map((weight) => mix(accent, fg, weight));
    return {
        ...(pie ? Object.fromEntries(pie.map((colour, i) => [`pie${i + 1}`, colour])) : {}),
        darkMode: dark,
        background: surface,
        fontFamily: BASE_CONFIG.fontFamily,
        fontSize: '15px',
        textColor: fg,
        lineColor: line,
        primaryColor: fill,
        primaryTextColor: fg,
        primaryBorderColor: accent,
        nodeBorder: accent,
        secondaryColor: fillAlt,
        secondaryTextColor: fg,
        secondaryBorderColor: line,
        tertiaryColor: surface,
        tertiaryTextColor: fg,
        tertiaryBorderColor: line,
        clusterBkg: fillAlt,
        clusterBorder: line,
        edgeLabelBackground: surface,
        actorBkg: fill,
        actorBorder: accent,
        actorTextColor: fg,
        actorLineColor: line,
        signalColor: line,
        signalTextColor: fg,
        labelBoxBkgColor: surface,
        labelBoxBorderColor: line,
        labelTextColor: fg,
        loopTextColor: fg,
        noteBkgColor: surface,
        noteBorderColor: line,
        noteTextColor: fg,
        activationBorderColor: accent,
        activationBkgColor: fill,
        sequenceNumberColor: fg,
    };
}

let mermaidReady = null;
let sequence = 0;

function loadMermaid() {
    if (mermaidReady) return mermaidReady;
    mermaidReady = new Promise((resolve, reject) => {
        const script = document.createElement('script');
        script.src = MERMAID_URL.href;
        script.integrity = MERMAID_INTEGRITY;
        script.async = true;
        script.onload = () => {
            const mermaid = globalThis.mermaid;
            if (!mermaid || typeof mermaid.initialize !== 'function') {
                reject(new Error('mermaid did not expose an API'));
                return;
            }
            try {
                mermaid.initialize(BASE_CONFIG);
                resolve(mermaid);
            } catch (err) {
                reject(err);
            }
        };
        script.onerror = () => {
            mermaidReady = null;
            reject(new Error('mermaid bundle failed to load'));
        };
        document.head.appendChild(script);
    });
    return mermaidReady;
}

function getMermaid() {
    return loadMermaid().then(mermaid => {
        mermaid.initialize({
            ...BASE_CONFIG,
            ...DIAGRAM_LAYOUT,
            theme: 'base',
            themeVariables: themeVariables(),
        });
        return mermaid;
    });
}

function scopedCss(cssText, id) {
    if (typeof CSSStyleSheet === 'undefined' || typeof CSSRule === 'undefined'
        || typeof CSSStyleSheet.prototype.replaceSync !== 'function') {
        return null;
    }
    const prefix = '#' + id;
    const isScoped = (selector) => {
        const s = selector.trim();
        if (!s.startsWith(prefix)) return false;
        const next = s.charAt(prefix.length);
        return next === '' || /[^A-Za-z0-9_-]/.test(next);
    };
    const check = (rules) => {
        const kept = [];
        for (const rule of rules) {
            if (rule.type === CSSRule.STYLE_RULE) {
                if (!rule.selectorText.split(',').every(isScoped)) return null;
            } else if (rule.type === CSSRule.MEDIA_RULE || rule.type === CSSRule.SUPPORTS_RULE) {
                if (check(rule.cssRules) === null) return null;
            } else if (rule.type !== CSSRule.KEYFRAMES_RULE) {
                return null;
            }
            kept.push(rule.cssText);
        }
        return kept.join('\n');
    };
    try {
        const sheet = new CSSStyleSheet();
        sheet.replaceSync(cssText);
        return check(sheet.cssRules);
    } catch (e) {
        return null;
    }
}

function parseSvg(svg, purify) {
    const template = document.createElement('template');
    template.innerHTML = purify
        ? DOMPurify.sanitize(svg, {
            USE_PROFILES: { svg: true, svgFilters: true, html: true },
            ADD_TAGS: ['style'],
        })
        : svg;
    return template.content.firstElementChild;
}

function labelText(svgEl) {
    if (!svgEl) return '';
    const clone = svgEl.cloneNode(true);
    clone.querySelectorAll('style').forEach(el => el.remove());
    return (clone.textContent || '').replace(/\s+/g, '');
}

function sanitizeSvg(svg, id) {
    if (typeof DOMPurify === 'undefined' || typeof DOMPurify.sanitize !== 'function') return null;
    const svgEl = parseSvg(svg, true);
    if (!svgEl || svgEl.tagName.toLowerCase() !== 'svg') return null;
    for (const styleEl of svgEl.querySelectorAll('style')) {
        const safeCss = scopedCss(styleEl.textContent, id);
        if (safeCss === null) return null;
        styleEl.textContent = safeCss;
    }
    if (labelText(parseSvg(svg, false)) !== labelText(svgEl)) return null;
    return svgEl.outerHTML;
}

function showSource(block, failed) {
    block.dataset.diagramState = failed ? 'failed' : 'source';
    if (!failed) return;
    const note = document.createElement('div');
    note.className = 'diagram-error-note';
    note.textContent = 'This diagram could not be rendered, so its source is shown instead.';
    block.appendChild(note);
}

async function renderBlock(block, root) {
    block.dataset.diagramState = 'loading';
    const codeEl = block.querySelector('.diagram-source code');
    const source = codeEl ? codeEl.textContent.trim() : '';
    if (!source || source.length > MERMAID_SOURCE_LIMIT) {
        showSource(block, false);
        return;
    }

    const id = `safi-diagram-${Date.now().toString(36)}-${++sequence}`;
    let svg = null;
    try {
        const mermaid = await getMermaid();
        if (!root.contains(block)) return;
        svg = sanitizeSvg((await mermaid.render(id, source)).svg, id);
    } catch (e) {
        svg = null;
    }
    if (!root.contains(block)) return;
    if (!svg) {
        showSource(block, true);
        return;
    }

    const canvas = document.createElement('div');
    canvas.className = 'diagram-canvas';
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', 'Diagram');
    canvas.innerHTML = svg;
    block.appendChild(canvas);

    const svgEl = canvas.firstElementChild;
    const viewBox = (svgEl?.getAttribute('viewBox') || '').trim().split(/[\s,]+/).map(Number);
    if (svgEl && !svgEl.style.maxWidth && viewBox.length === 4 && viewBox[2] > 0) {
        svgEl.style.maxWidth = `${Math.ceil(viewBox[2])}px`;
    }

    const header = block.querySelector('.code-block-header');
    const label = header?.querySelector('.code-block-lang');
    if (label) label.textContent = 'diagram';

    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'diagram-toggle-btn';
    toggle.setAttribute('aria-expanded', 'false');
    toggle.textContent = 'Source';
    header.insertBefore(toggle, header.querySelector('.code-copy-btn'));

    block.dataset.diagramState = 'rendered';
}

export function renderDiagramsIn(root) {
    if (!root || typeof root.querySelectorAll !== 'function') return;
    root.querySelectorAll(PENDING_SELECTOR).forEach(block => { renderBlock(block, root); });
}

document.addEventListener('click', (e) => {
    const toggle = e.target.closest('.diagram-toggle-btn');
    if (!toggle) return;
    const block = toggle.closest('.diagram-block');
    if (!block) return;
    const showing = block.classList.toggle('show-source');
    toggle.textContent = showing ? 'Diagram' : 'Source';
    toggle.setAttribute('aria-expanded', String(showing));
});

let themeObserver = null;

function watchTheme() {
    if (themeObserver || typeof MutationObserver !== 'function') return;
    let wasDark = document.documentElement.classList.contains('dark');
    themeObserver = new MutationObserver(() => {
        const dark = document.documentElement.classList.contains('dark');
        if (dark === wasDark) return;
        wasDark = dark;
        document.querySelectorAll('.diagram-block[data-diagram-state="rendered"]').forEach(block => {
            block.querySelector('.diagram-canvas')?.remove();
            block.dataset.diagramState = 'pending';
            renderBlock(block, document);
        });
    });
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
}

watchTheme();
