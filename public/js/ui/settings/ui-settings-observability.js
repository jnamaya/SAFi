import * as api from '../../core/api.js';

// Observability & Real-Time Monitoring tab.
// Objects monitored:
//  - Installation integrity (last TCB / supply-chain verdict)
//  - Local inference server status
//  - Live governance activity (latest audit-ledger events: decisions, violations, flagged turns)
//  - Monitoring alerts (alignment degradation, consistency drop, review backlog)
//  - Faculty load (Intellect / Conscience / Will traffic and token consumption)

const REFRESH_MS = 30000;
const RECENT_WINDOW = 100;
const RECENT_ROWS = 8;

let _orgId = null;
let _timer = null;
let _windowDays = 7;

function esc(s) {
    const div = document.createElement('div');
    div.textContent = String(s ?? '');
    return div.innerHTML;
}

function fmtDate(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    return isNaN(d.getTime()) ? esc(String(iso)) : d.toLocaleString();
}

function fmtTokens(n) {
    if (n == null) return '—';
    if (n >= 1e9) return (n / 1e9).toFixed(1) + 'B';
    if (n >= 1e6) return (n / 1e6).toFixed(1) + 'M';
    if (n >= 1e3) return (n / 1e3).toFixed(1) + 'k';
    return String(n);
}

const BADGE = 'inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold whitespace-nowrap';
const GREEN = 'bg-green-100 text-green-800 dark:bg-green-900/60 dark:text-green-200';
const AMBER = 'bg-amber-100 text-amber-800 dark:bg-amber-900/60 dark:text-amber-200';
const RED = 'bg-red-100 text-red-800 dark:bg-red-900/60 dark:text-red-200';
const GRAY = 'bg-gray-100 text-gray-700 dark:bg-neutral-800 dark:text-gray-300';

function badge(text, cls) {
    return `<span class="${BADGE} ${cls}">${esc(text)}</span>`;
}

function decisionBadge(decision) {
    const d = String(decision || '').toLowerCase();
    if (d.startsWith('approv')) return badge('Approved', GREEN);
    if (d.startsWith('redirect')) return badge('Redirected', GREEN);
    if (d.startsWith('violat')) return badge('Violation', RED);
    return badge(decision || 'Unknown', GRAY);
}

function isFlagged(ev) {
    // Same thresholds as the Audit Hub: Alignment < 6 or Consistency drift > 0.4.
    return (ev.spirit_score != null && ev.spirit_score < 6) ||
        (ev.drift != null && ev.drift > 0.4);
}

function setSection(id, html) {
    const el = document.getElementById(id);
    if (el) el.innerHTML = html;
}

function cardTitle(title, body) {
    return `<h3 class="text-sm font-semibold text-gray-900 dark:text-white mb-3">${esc(title)}</h3>${body}`;
}

function spinner() {
    return `<div class="flex items-center justify-center h-16"><div class="thinking-spinner"></div></div>`;
}

function sectionError(label, err) {
    return `<p class="text-xs text-red-500">Failed to load ${esc(label)}: ${esc(err?.message || err)}</p>`;
}

function stat(label, value, tone = 'text-gray-900 dark:text-white') {
    return `<div class="rounded-lg border border-gray-200 dark:border-neutral-700 px-3 py-2">
        <p class="text-xs text-gray-500 dark:text-gray-400">${esc(label)}</p>
        <p class="text-xl font-bold tabular-nums ${tone}">${value}</p>
    </div>`;
}

const ROUTE_LABELS = {
    intellect: 'Primary inference',
    conscience: 'Policy audit',
    will: 'Runtime gate',
    background: 'Background tasks',
};

const ALERT_LABELS = {
    alignment_degradation: 'Alignment degradation',
    drift_spike: 'Consistency drop',
    queue_backlog: 'Review backlog',
};

function summariseAlert(a) {
    const d = a.detail || {};
    if (a.alert_type === 'alignment_degradation' && d.observed !== undefined)
        return `— rolling Alignment ${Number(d.observed).toFixed(1)} / 10 (threshold ${d.threshold})`;
    if (a.alert_type === 'drift_spike' && d.drift !== undefined)
        return `— Consistency ${Math.round((1 - d.drift) * 100)}% (floor ${Math.round((1 - d.threshold) * 100)}%)`;
    if (a.alert_type === 'queue_backlog' && d.oldest_days !== undefined)
        return `— oldest flagged item ${d.oldest_days} day(s) awaiting supervisory review`;
    return '';
}

export async function renderSettingsObservabilityTab() {
    const container = document.getElementById('tab-observability');
    if (!container) return;
    stopObservabilityPolling();

    container.innerHTML = `
        <div class="settings-page-header flex flex-wrap items-start justify-between gap-3">
            <div>
                <h1>Observability &amp; Productivity</h1>
                <p>Live latency, R1-R4 risk enforcement, team productivity, and appliance health. Auto-refreshes every 30s.</p>
            </div>
            <div class="flex items-center gap-2">
                <div class="inline-flex rounded-lg border border-gray-200 dark:border-neutral-700 overflow-hidden text-xs">
                    <button type="button" data-obs-days="1" class="obs-range-btn px-2.5 py-1.5 font-medium transition-colors">24h</button>
                    <button type="button" data-obs-days="7" class="obs-range-btn px-2.5 py-1.5 font-medium transition-colors">7d</button>
                    <button type="button" data-obs-days="30" class="obs-range-btn px-2.5 py-1.5 font-medium transition-colors">30d</button>
                </div>
                <button type="button" id="obs-refresh-btn" class="px-2.5 py-1.5 text-xs font-medium rounded-lg border border-gray-200 dark:border-neutral-700 text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-neutral-800 transition-colors">Refresh</button>
            </div>
        </div>
        <p id="obs-updated" class="text-xs text-gray-400 dark:text-gray-500 mb-4"></p>
        <div class="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-4" id="obs-kpis">
            <div class="settings-card">${spinner()}</div>
            <div class="settings-card">${spinner()}</div>
            <div class="settings-card">${spinner()}</div>
            <div class="settings-card">${spinner()}</div>
        </div>
        <div class="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-4">
            <div class="settings-card" id="obs-risk">${spinner()}</div>
            <div class="settings-card" id="obs-productivity">${spinner()}</div>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-4 mb-4">
            <div class="settings-card" id="obs-integrity">${spinner()}</div>
            <div class="settings-card" id="obs-model">${spinner()}</div>
        </div>
        <div class="settings-card mb-4" id="obs-activity">${spinner()}</div>
        <div class="settings-card mb-4" id="obs-alerts">${spinner()}</div>
        <div class="settings-card" id="obs-faculty">${spinner()}</div>
    `;

    const syncRangeButtons = () => {
        container.querySelectorAll('.obs-range-btn').forEach(btn => {
            const active = Number(btn.dataset.obsDays) === _windowDays;
            btn.className = active
                ? 'obs-range-btn px-2.5 py-1.5 font-medium bg-green-600 text-white transition-colors'
                : 'obs-range-btn px-2.5 py-1.5 font-medium bg-white dark:bg-neutral-900 text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-neutral-800 transition-colors';
        });
    };
    syncRangeButtons();
    container.querySelectorAll('.obs-range-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            _windowDays = Number(btn.dataset.obsDays) || 7;
            syncRangeButtons();
            refreshObservability();
        });
    });
    const refreshBtn = document.getElementById('obs-refresh-btn');
    if (refreshBtn) refreshBtn.addEventListener('click', () => refreshObservability());

    let org = null;
    try {
        const orgRes = await api.getMyOrganization();
        org = orgRes && (orgRes.organization || orgRes);
    } catch (e) { }
    if (!org || !org.id) {
        container.innerHTML = `
            <div class="settings-page-header"><h1>Observability</h1></div>
            <div class="settings-card">
                <p class="text-sm text-gray-500 dark:text-gray-400">
                    Monitoring is tracked per organization, and this account is not in one yet.
                </p>
            </div>`;
        return;
    }
    _orgId = org.id;
    await refreshObservability();
    _timer = setInterval(onTick, REFRESH_MS);
}

function onTick() {
    const panel = document.getElementById('tab-observability');
    if (!panel || panel.classList.contains('hidden')) {
        stopObservabilityPolling();
        return;
    }
    refreshObservability();
}

export function stopObservabilityPolling() {
    if (_timer) {
        clearInterval(_timer);
        _timer = null;
    }
    _orgId = null;
}

async function refreshObservability() {
    if (!_orgId) return;
    await Promise.allSettled([
        loadTelemetryAndProductivity(),
        loadIntegrity(),
        loadModelServer(),
        loadActivity(),
        loadAlerts(),
        loadFaculty(),
    ]);
    const upd = document.getElementById('obs-updated');
    if (upd) upd.textContent = `Last updated ${new Date().toLocaleTimeString()} (window: ${_windowDays === 1 ? '24h' : _windowDays + 'd'})`;
}

function fmtSec(v) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return '-';
    const n = Number(v);
    if (n < 60) return `${n.toFixed(1)}s`;
    const m = Math.floor(n / 60);
    const s = Math.round(n % 60);
    return `${m}m ${s}s`;
}

function fmtSaved(mins) {
    const m = Number(mins || 0);
    if (m < 60) return `${Math.round(m)}m`;
    const h = m / 60;
    return h >= 10 ? `${Math.round(h)}h` : `${h.toFixed(1)}h`;
}

async function loadTelemetryAndProductivity() {
    const kpiEl = document.getElementById('obs-kpis');
    try {
        const data = await api.getOrgObservability(_orgId, _windowDays);
        const lat = data.latency || {};
        const rc = data.risk_classes || {};
        const prod = data.productivity || {};
        const topTools = data.top_tools || [];

        const r4Blocked = (rc.R4 && rc.R4.blocked) || 0;
        const r4Total = (rc.R4 && rc.R4.total) || 0;
        const approvalStr = prod.approval_rate_pct != null ? `${prod.approval_rate_pct}%` : '-';
        const spiritStr = prod.avg_spirit_score != null ? `${prod.avg_spirit_score}/10` : '-';
        const src = prod.sources || { cli: 0, web: 0 };

        if (kpiEl) {
            kpiEl.innerHTML = `
                <div class="settings-card">
                    <div class="text-xs text-gray-500 dark:text-gray-400">Avg Run Latency</div>
                    <div class="text-2xl font-bold text-gray-900 dark:text-white mt-1">${fmtSec(lat.avg_sec)}</div>
                    <div class="text-xs text-gray-500 dark:text-gray-400 mt-1">p50 ${fmtSec(lat.p50_sec)} · p95 ${fmtSec(lat.p95_sec)}</div>
                </div>
                <div class="settings-card">
                    <div class="text-xs text-gray-500 dark:text-gray-400">Autonomous Actions</div>
                    <div class="text-2xl font-bold text-gray-900 dark:text-white mt-1">${Number(prod.total_tool_actions || 0).toLocaleString()}</div>
                    <div class="text-xs text-gray-500 dark:text-gray-400 mt-1">${Number(prod.total_runs || 0).toLocaleString()} runs · ${src.cli || 0} CLI / ${src.web || 0} Web</div>
                </div>
                <div class="settings-card">
                    <div class="text-xs text-gray-500 dark:text-gray-400">Policy Approval Rate</div>
                    <div class="text-2xl font-bold text-gray-900 dark:text-white mt-1">${approvalStr}</div>
                    <div class="text-xs text-gray-500 dark:text-gray-400 mt-1">
                        ${r4Blocked > 0
                            ? `<button type="button" data-obs-modal="policy:R4" class="text-red-500 font-medium underline hover:opacity-80 cursor-pointer">R4 blocked: ${r4Blocked}</button>`
                            : `<span>R4 blocked: 0</span>`}
                        · Alignment ${spiritStr}
                    </div>
                </div>
                <div class="settings-card">
                    <div class="text-xs text-gray-500 dark:text-gray-400">Est. Time Saved</div>
                    <div class="text-2xl font-bold text-green-600 dark:text-green-400 mt-1">${fmtSaved(prod.estimated_minutes_saved)}</div>
                    <div class="text-xs text-gray-500 dark:text-gray-400 mt-1">${prod.active_users || 0} active user(s) · ${prod.active_conversations || 0} sessions</div>
                </div>
            `;
        }

        const riskMeta = [
            { key: 'R1', label: 'R1 Read-Only', barStyle: 'background:#22c55e', pillStyle: 'background:rgba(34,197,94,0.16);color:#16a34a;border:1px solid rgba(34,197,94,0.35)' },
            { key: 'R2', label: 'R2 Reversible Change', barStyle: 'background:#3b82f6', pillStyle: 'background:rgba(59,130,246,0.16);color:#3b82f6;border:1px solid rgba(59,130,246,0.35)' },
            { key: 'R3', label: 'R3 Privileged / High-Impact', barStyle: 'background:#f59e0b', pillStyle: 'background:rgba(245,158,11,0.16);color:#d97706;border:1px solid rgba(245,158,11,0.35)' },
            { key: 'R4', label: 'R4 Destructive / Blocked', barStyle: 'background:#ef4444', pillStyle: 'background:rgba(239,68,68,0.16);color:#ef4444;border:1px solid rgba(239,68,68,0.35)' },
        ];
        const totalRisk = Math.max(1, riskMeta.reduce((acc, m) => acc + ((rc[m.key] && rc[m.key].total) || 0), 0));
        const hasAnyRisk = riskMeta.some(m => ((rc[m.key] && rc[m.key].total) || 0) > 0);

        const barsHtml = hasAnyRisk
            ? riskMeta.map(m => {
                const stat = rc[m.key] || { total: 0, approved: 0, blocked: 0 };
                const pct = Math.round((stat.total / totalRisk) * 100);
                return `
                    <div class="mb-2.5">
                        <div class="flex items-center justify-between text-xs mb-1">
                            <span class="px-2 py-0.5 rounded font-semibold" style="${m.pillStyle}">${m.label}</span>
                            <span class="text-gray-600 dark:text-gray-300">
                                <strong>${stat.total}</strong> (${pct}%)
                                ${stat.blocked > 0 ? `<button type="button" data-obs-modal="policy:${m.key}" class="text-red-500 ml-1 underline hover:opacity-80 cursor-pointer">· ${stat.blocked} policy blocked</button>` : ''}
                                ${stat.loop_stopped > 0 ? `<button type="button" data-obs-modal="loop:${m.key}" class="text-amber-500 ml-1 underline hover:opacity-80 cursor-pointer">· ${stat.loop_stopped} loop guard</button>` : ''}
                            </span>
                        </div>
                        <div class="w-full h-2 rounded-full bg-gray-100 dark:bg-neutral-800 overflow-hidden">
                            <div class="h-full rounded-full" style="width:${pct}%;${m.barStyle}"></div>
                        </div>
                    </div>`;
            }).join('')
            : `<p class="text-sm text-gray-500 dark:text-gray-400 mb-3">No governed tool calls recorded in this window.</p>`;

        const toolsHtml = topTools.length
            ? `<div class="mt-4 pt-3 border-t border-gray-100 dark:border-neutral-800">
                <div class="text-xs font-medium text-gray-500 dark:text-gray-400 mb-2">Top Tools</div>
                <div class="flex flex-wrap gap-1.5">
                    ${topTools.map(t => `
                        <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded text-xs bg-gray-100 dark:bg-neutral-800 text-gray-700 dark:text-gray-300">
                            <span class="font-mono">${esc(t.tool)}</span>
                            <span class="text-gray-400">${t.total}</span>
                            ${t.blocked > 0 ? `<span class="text-red-500">(${t.blocked} policy)</span>` : ''}
                            ${t.loop_stopped > 0 ? `<span class="text-amber-500">(${t.loop_stopped} loop)</span>` : ''}
                        </span>
                    `).join('')}
                </div>
               </div>`
            : '';

        const toolLatNote = lat.tool_avg_ms != null
            ? `<p class="text-xs text-gray-400 dark:text-gray-500 mt-2">Avg tool execution: ${(lat.tool_avg_ms / 1000).toFixed(2)}s (${lat.tool_samples} samples)</p>`
            : '';

        setSection('obs-risk', cardTitle('Risk Levels (R1-R4) & Tool Activity', barsHtml + toolsHtml + toolLatNote));

        const agents = prod.by_agent || [];
        const users = prod.by_user || [];
        const agentTable = agents.length
            ? `<div class="overflow-x-auto">
                <table class="w-full text-xs">
                    <thead>
                        <tr class="text-left text-gray-500 dark:text-gray-400 border-b border-gray-100 dark:border-neutral-800">
                            <th class="pb-1.5 font-medium">Agent</th>
                            <th class="pb-1.5 font-medium text-right">Runs</th>
                            <th class="pb-1.5 font-medium text-right">Tools</th>
                            <th class="pb-1.5 font-medium text-right">Avg Time</th>
                            <th class="pb-1.5 font-medium text-right">Alignment</th>
                        </tr>
                    </thead>
                    <tbody class="divide-y divide-gray-100 dark:divide-neutral-800">
                        ${agents.slice(0, 6).map(a => `
                            <tr>
                                <td class="py-1.5 font-medium text-gray-800 dark:text-gray-200">${esc(a.agent)}</td>
                                <td class="py-1.5 text-right text-gray-600 dark:text-gray-300">${a.runs}</td>
                                <td class="py-1.5 text-right text-gray-600 dark:text-gray-300">${a.tools}</td>
                                <td class="py-1.5 text-right text-gray-600 dark:text-gray-300">${fmtSec(a.avg_latency_sec)}</td>
                                <td class="py-1.5 text-right text-gray-600 dark:text-gray-300">${a.avg_spirit != null ? `${a.avg_spirit}/10` : '-'}</td>
                            </tr>
                        `).join('')}
                    </tbody>
                </table>
               </div>`
            : `<p class="text-sm text-gray-500 dark:text-gray-400">No agent runs recorded in this window.</p>`;

        const userTable = users.length
            ? `<div class="mt-4 pt-3 border-t border-gray-100 dark:border-neutral-800">
                <div class="text-xs font-medium text-gray-500 dark:text-gray-400 mb-2">Team Adoption</div>
                <div class="space-y-1.5">
                    ${users.slice(0, 5).map(u => `
                        <div class="flex items-center justify-between text-xs">
                            <span class="truncate text-gray-700 dark:text-gray-300 max-w-[60%]">${esc(u.user)}</span>
                            <span class="text-gray-500 dark:text-gray-400">${u.runs} runs · ${u.tools} tools${u.avg_spirit != null ? ` · ${u.avg_spirit}/10` : ''}</span>
                        </div>
                    `).join('')}
                </div>
               </div>`
            : '';

        const formulaNote = `<p class="text-[11px] text-gray-400 dark:text-gray-500 mt-3">Time saved estimate: 2 min per approved tool action + 3 min per approved run.</p>`;
        setSection('obs-productivity', cardTitle('Productivity Hub', agentTable + userTable + formulaNote));

        const recentBlocked = data.recent_blocked || [];
        const recentLoops = data.recent_loop_stops || [];
        const pillMap = Object.fromEntries(riskMeta.map(m => [m.key, m.pillStyle]));

        const openBlocksModal = (spec) => {
            const [mode, rcFilter] = String(spec || '').split(':');
            const isLoop = mode === 'loop';
            const source = isLoop ? recentLoops : recentBlocked;
            const filtered = rcFilter ? source.filter(b => (b.risk_class || '') === rcFilter) : source;
            const title = isLoop
                ? `${rcFilter ? rcFilter + ' ' : ''}Loop-Guard / Circuit-Breaker Stops (${filtered.length})`
                : `${rcFilter ? rcFilter + ' ' : ''}Policy Blocks (${filtered.length})`;

            const existing = document.getElementById('obs-blocks-modal');
            if (existing) existing.remove();

            const tableHtml = filtered.length
                ? `<div class="overflow-x-auto">
                    <table class="w-full text-xs text-left">
                        <thead>
                            <tr class="text-gray-500 dark:text-gray-400 border-b border-gray-200 dark:border-neutral-800">
                                <th class="pb-2 pr-3 font-medium">Time</th>
                                <th class="pb-2 pr-3 font-medium">User</th>
                                <th class="pb-2 pr-3 font-medium">Agent</th>
                                <th class="pb-2 pr-3 font-medium">Risk</th>
                                <th class="pb-2 pr-3 font-medium">Tool &amp; Target</th>
                                <th class="pb-2 font-medium">Reason</th>
                            </tr>
                        </thead>
                        <tbody class="divide-y divide-gray-100 dark:divide-neutral-800">
                            ${filtered.map(b => `
                                <tr>
                                    <td class="py-2 pr-3 whitespace-nowrap text-gray-500 dark:text-gray-400 font-mono">${fmtDate(b.timestamp)}</td>
                                    <td class="py-2 pr-3 whitespace-nowrap text-gray-700 dark:text-gray-300">${esc(b.user)}</td>
                                    <td class="py-2 pr-3 whitespace-nowrap text-gray-600 dark:text-gray-300">${esc(b.agent)}</td>
                                    <td class="py-2 pr-3 whitespace-nowrap"><span class="px-1.5 py-0.5 rounded font-semibold" style="${pillMap[b.risk_class] || pillMap.R4}">${esc(b.risk_class || 'R4')}</span></td>
                                    <td class="py-2 pr-3 font-mono text-gray-800 dark:text-gray-200 max-w-xs truncate" title="${esc(b.target || '')}"><strong>${esc(b.tool)}</strong>${b.target ? ` <span class="text-gray-500 dark:text-gray-400">${esc(b.target)}</span>` : ''}</td>
                                    <td class="py-2 ${isLoop ? 'text-amber-500 dark:text-amber-400' : 'text-red-500 dark:text-red-400'}">${esc(b.reason)}</td>
                                </tr>
                            `).join('')}
                        </tbody>
                    </table>
                   </div>`
                : `<p class="text-sm text-gray-500 dark:text-gray-400">No matching events found in the latest records.</p>`;

            const isDark = document.documentElement.classList.contains('dark');
            const bgSurface = isDark ? '#171717' : '#ffffff';
            const bgHeader = isDark ? '#1f1f1f' : '#f9fafb';
            const borderCol = isDark ? '#2e2e2e' : '#e5e7eb';
            const textMain = isDark ? '#f5f5f5' : '#111827';
            const textMuted = isDark ? '#a3a3a3' : '#6b7280';

            const modal = document.createElement('div');
            modal.id = 'obs-blocks-modal';
            modal.style.cssText = 'position:fixed;inset:0;z-index:9999;display:flex;align-items:center;justify-content:center;padding:24px;background:rgba(0,0,0,0.68);backdrop-filter:blur(3px);';
            modal.innerHTML = `
                <div style="background:${bgSurface};color:${textMain};border:1px solid ${borderCol};border-radius:12px;width:100%;max-width:980px;max-height:80vh;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 24px 60px rgba(0,0,0,0.45);">
                    <div style="background:${bgHeader};border-bottom:1px solid ${borderCol};padding:14px 20px;display:flex;align-items:center;justify-content:space-between;flex-shrink:0;">
                        <h3 style="margin:0;font-size:14px;font-weight:600;color:${textMain};">${esc(title)}</h3>
                        <button type="button" id="obs-blocks-modal-close" style="font-size:12px;padding:5px 12px;border-radius:6px;border:1px solid ${borderCol};background:${bgSurface};color:${textMuted};cursor:pointer;">Close</button>
                    </div>
                    <div style="padding:18px 20px;overflow-y:auto;overflow-x:auto;flex:1;min-height:0;">${tableHtml}</div>
                </div>
            `;
            const close = () => {
                modal.remove();
                document.removeEventListener('keydown', onKey);
            };
            const onKey = (ev) => {
                if (ev.key === 'Escape') close();
            };
            modal.addEventListener('click', (ev) => {
                if (ev.target === modal) close();
            });
            document.addEventListener('keydown', onKey);
            document.body.appendChild(modal);
            const closeBtn = document.getElementById('obs-blocks-modal-close');
            if (closeBtn) closeBtn.addEventListener('click', close);
        };

        const tabRoot = document.getElementById('tab-observability');
        if (tabRoot) {
            tabRoot.querySelectorAll('[data-obs-modal]').forEach(btn => {
                btn.addEventListener('click', () => openBlocksModal(btn.dataset.obsModal));
            });
        }
    } catch (e) {
        if (kpiEl) kpiEl.innerHTML = `<div class="settings-card col-span-full">${sectionError('observability telemetry', e)}</div>`;
        setSection('obs-risk', cardTitle('Risk Levels (R1-R4) & Tool Activity', sectionError('risk breakdown', e)));
        setSection('obs-productivity', cardTitle('Productivity Hub', sectionError('productivity metrics', e)));
    }
}

async function loadIntegrity() {
    try {
        const r = await api.getLastTcbVerify(_orgId);
        let body;
        if (r && r.found && r.verdict) {
            const banners = {
                authentic: GREEN, unreleased: AMBER,
                modified: RED, unverifiable: RED, offline: GRAY,
            };
            const titles = {
                authentic: 'Authentic official SAFi release',
                unreleased: 'Intact, but not an official release',
                modified: 'Modified installation',
                unverifiable: 'Installation could not be verified',
                offline: 'Official fingerprint list unreachable',
            };
            body = `
                <div class="border rounded-lg p-3 text-sm ${banners[r.verdict] || GRAY}">
                    <p class="font-semibold">${titles[r.verdict] || 'Check incomplete'}</p>
                    ${r.checked_at ? `<p class="text-xs mt-1 opacity-80">Checked ${fmtDate(r.checked_at)}</p>` : ''}
                </div>
                <p class="text-xs text-gray-500 dark:text-gray-400 mt-2">
                    Run a full verification from Organization settings if this looks wrong.
                </p>`;
        } else {
            body = `<p class="text-sm text-gray-500 dark:text-gray-400">
                No integrity check has been run yet. Start one from Organization settings.</p>`;
        }
        setSection('obs-integrity', cardTitle('Installation integrity', body));
    } catch (e) {
        setSection('obs-integrity', cardTitle('Installation integrity', sectionError('integrity status', e)));
    }
}

async function loadModelServer() {
    try {
        const res = await api.getLocalModelStatus();
        let body;
        if (res && res.ok && res.available) {
            body = `${badge('Online', GREEN)}
                <p class="text-sm mt-2">Serving <code class="font-mono text-xs">${esc(res.active || 'local model')}</code>.</p>`;
        } else if (res && res.ok) {
            body = `${badge('Not running', GRAY)}
                <p class="text-sm text-gray-500 dark:text-gray-400 mt-2">${esc(res.reason || 'No on-appliance model server configured.')}</p>`;
        } else {
            body = `${badge('Error', RED)}
                <p class="text-sm text-gray-500 dark:text-gray-400 mt-2">${esc((res && res.reason) || 'Status endpoint unavailable.')}</p>`;
        }
        setSection('obs-model', cardTitle('Local model server', body));
    } catch (e) {
        setSection('obs-model', cardTitle('Local model server', sectionError('model server status', e)));
    }
}

async function loadActivity() {
    try {
        const res = await api.listAuditEvents(_orgId, { limit: RECENT_WINDOW, offset: 0 });
        const items = res.items || [];
        if (!items.length) {
            setSection('obs-activity', cardTitle('Governance activity',
                '<p class="text-sm text-gray-500 dark:text-gray-400">No governed turns recorded yet.</p>'));
            return;
        }
        let approved = 0, redirected = 0, violations = 0, flagged = 0;
        for (const ev of items) {
            const d = String(ev.will_decision || '').toLowerCase();
            if (d.startsWith('approv')) approved++;
            else if (d.startsWith('redirect')) redirected++;
            else if (d.startsWith('violat')) violations++;
            if (isFlagged(ev)) flagged++;
        }
        const total = res.total ?? items.length;
        const stats = `
            <div class="grid grid-cols-2 md:grid-cols-5 gap-3 mb-4">
                ${stat('Ledger events (latest ' + items.length + ' of ' + total + ')', items.length)}
                ${stat('Approved', approved, 'text-green-600 dark:text-green-400')}
                ${stat('Redirected', redirected, 'text-green-600 dark:text-green-400')}
                ${stat('Violations', violations, violations ? 'text-red-600 dark:text-red-400' : 'text-gray-900 dark:text-white')}
                ${stat('Flagged (score/drift)', flagged, flagged ? 'text-amber-600 dark:text-amber-400' : 'text-gray-900 dark:text-white')}
            </div>`;
        const rows = items.slice(0, RECENT_ROWS).map(ev => {
            const stage = ev.will_stage ? esc(String(ev.will_stage).replace(/_/g, ' ')) : '—';
            const agent = esc((ev.profile_key || '—').replace(/_/g, ' '));
            const policy = ev.policy_id
                ? esc(String(ev.policy_id).replace(/_/g, ' ')) + (ev.policy_version ? ` (v${esc(ev.policy_version)})` : '')
                : '—';
            const reason = ev.will_reason
                ? `<span class="block max-w-[220px] truncate font-mono text-xs">${esc(ev.will_reason)}</span>`
                : '—';
            return `<tr class="border-t border-gray-100 dark:border-neutral-800">
                <td class="py-2 pr-3 whitespace-nowrap text-xs">${fmtDate(ev.created_at)}</td>
                <td class="py-2 pr-3">${agent}</td>
                <td class="py-2 pr-3">${decisionBadge(ev.will_decision)}</td>
                <td class="py-2 pr-3 text-xs">${stage}</td>
                <td class="py-2 pr-3">${reason}</td>
                <td class="py-2 text-xs">${policy}</td>
            </tr>`;
        }).join('');
        const table = `
            <div class="overflow-x-auto">
                <table class="w-full text-sm text-left">
                    <thead>
                        <tr class="text-xs uppercase tracking-wide text-gray-400 dark:text-gray-500">
                            <th class="pb-2 pr-3">When</th>
                            <th class="pb-2 pr-3">Agent</th>
                            <th class="pb-2 pr-3">Decision</th>
                            <th class="pb-2 pr-3">Gate stage</th>
                            <th class="pb-2 pr-3">Reason code</th>
                            <th class="pb-2">Policy</th>
                        </tr>
                    </thead>
                    <tbody>${rows}</tbody>
                </table>
            </div>
            <p class="text-xs text-gray-400 dark:text-gray-500 mt-3">
                Latest ${items.length} of ${total} ledger events shown. Full history and search in the Audit Hub.
            </p>`;
        setSection('obs-activity', cardTitle('Governance activity', stats + table));
    } catch (e) {
        setSection('obs-activity', cardTitle('Governance activity', sectionError('governance activity', e)));
    }
}

async function loadAlerts() {
    try {
        const res = await api.listReviewAlerts(_orgId, 10);
        const alerts = res.alerts || [];
        let body;
        if (!alerts.length) {
            body = `<p class="text-sm text-gray-500 dark:text-gray-400">
                No active monitoring alerts. Degradations in Alignment or Consistency, and review backlogs, will appear here.</p>`;
        } else {
            body = alerts.map(a => {
                const delivered = a.delivered?.webhook
                    ? ` · webhook: ${esc(a.delivered.webhook)}` : '';
                return `<div class="text-sm text-amber-800 dark:text-amber-200/90 py-1">
                    <span class="font-mono text-xs opacity-70">${fmtDate(a.created_at)}</span>
                    <span class="font-medium ml-2">${esc(ALERT_LABELS[a.alert_type] || a.alert_type)}</span>
                    <span class="opacity-80 ml-1">${esc(summariseAlert(a))}${delivered}</span>
                </div>`;
            }).join('');
        }
        setSection('obs-alerts', cardTitle('Monitoring alerts', body));
    } catch (e) {
        setSection('obs-alerts', cardTitle('Monitoring alerts', sectionError('alerts', e)));
    }
}

async function loadFaculty() {
    try {
        const res = await api.getOrgUsage(_orgId, _windowDays);
        const usage = (res && res.usage) || { by_route: [], by_day: [], days: _windowDays };
        let totCalls = 0, totIn = 0, totOut = 0, auditCalls = 0;
        for (const r of usage.by_route) {
            totCalls += r.calls || 0;
            totIn += r.tokens_in || 0;
            totOut += r.tokens_out || 0;
            if (r.route === 'conscience') auditCalls = r.calls || 0;
        }
        const auditPct = totCalls ? Math.round((auditCalls / totCalls) * 100) : 0;
        const winLabel = usage.days === 1 ? 'last 24h' : `last ${usage.days} days`;
        const stats = `
            <div class="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
                ${stat(`API calls (${winLabel})`, totCalls.toLocaleString())}
                ${stat('Input tokens', fmtTokens(totIn))}
                ${stat('Output tokens', fmtTokens(totOut))}
                ${stat('Policy audit share', auditPct + '%', 'text-indigo-600 dark:text-indigo-400')}
            </div>`;
        const rows = usage.by_route.map(r => `
            <tr class="border-t border-gray-100 dark:border-neutral-800">
                <td class="py-2 pr-3">${esc(ROUTE_LABELS[r.route] || r.route)}</td>
                <td class="py-2 pr-3 tabular-nums">${(r.calls || 0).toLocaleString()}</td>
                <td class="py-2 pr-3 tabular-nums">${fmtTokens(r.tokens_in)}</td>
                <td class="py-2 tabular-nums">${fmtTokens(r.tokens_out)}</td>
            </tr>`).join('');
        const table = usage.by_route.length ? `
            <table class="w-full text-sm text-left">
                <thead>
                    <tr class="text-xs uppercase tracking-wide text-gray-400 dark:text-gray-500">
                        <th class="pb-2 pr-3">Pipeline stage</th>
                        <th class="pb-2 pr-3">Calls</th>
                        <th class="pb-2 pr-3">Input tokens</th>
                        <th class="pb-2">Output tokens</th>
                    </tr>
                </thead>
                <tbody>${rows}</tbody>
            </table>` : '<p class="text-sm text-gray-500 dark:text-gray-400">No model traffic recorded in this window.</p>';
        setSection('obs-faculty', cardTitle('Inference & Policy Load', stats + table));
    } catch (e) {
        setSection('obs-faculty', cardTitle('Inference & Policy Load', sectionError('inference load', e)));
    }
}
