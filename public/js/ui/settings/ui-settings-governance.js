import * as ui from '../ui.js';
import * as api from '../../core/api.js';
import { openPolicyWizard } from '../ui-policy-wizard.js?v=20261128.1';
import { renderProfileDetailsModal } from './ui-settings-agents.js';
import { escapeHtml, formatRelativeTime } from '../../core/utils.js';

function constraintCount(wr) {
    if (Array.isArray(wr)) return wr.length;
    if (wr && typeof wr === 'object') {
        const sr = wr.structural_requirements || {};
        return (wr.early_prompt_blacklist || []).length
            + (sr.banned_markdown_syntaxes || []).length
            + (sr.require_disclaimer ? 1 : 0)
            + (Array.isArray(wr.allowed_tools) ? 1 : 0);
    }
    return 0;
}

// Export a policy as a downloadable JSON file (same structure the API returns,
// so it can be re-imported via the wizard or inspected alongside the CLI).
function exportPolicyJson(policy) {
    if (!policy) return;
    const payload = {
        exported_at: new Date().toISOString(),
        policy: {
            name: policy.name,
            context: policy.context,
            worldview: policy.worldview,
            values_weights: policy.values_weights || [],
            will_rules: policy.will_rules || {},
            policy_config: policy.policy_config || {},
            alignment_threshold: policy.alignment_threshold,
            ethical_memory_threshold: policy.ethical_memory_threshold,
            id: policy.id,
            version: policy.version,
            is_demo: policy.is_demo
        }
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    const safeName = String(policy.name || 'policy').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'policy';
    a.href = url;
    a.download = `policy-${safeName}-${policy.id || 'draft'}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function renderSettingsGovernanceTab() {
    ui._ensureElements();
    const container = ui.elements.cpTabGovernance;
    if (!container) return;

    container.innerHTML = `<div class="p-8 text-center"><div class="thinking-spinner w-8 h-8 mx-auto mb-4"></div><p>Loading Policies...</p></div>`;

    try {
        const [res, meRes] = await Promise.all([
            api.fetchPolicies(),
            api.getMe()
        ]);

        if (!res.ok) throw new Error(res.error || "Failed to fetch policies");

        const user = meRes && meRes.ok ? meRes.user : {};
        const canEditPolicy = ['admin', 'editor'].includes(user.role);
        const canGenerateKey = ['admin', 'editor'].includes(user.role);

        const allPolicies = res.policies || [];

        const demoPolicies = [];
        const myPolicies = allPolicies;

        const riskBadgeHtml = (p) => {
            const wr = p.will_rules;
            const rc = (wr && !Array.isArray(wr) && wr.max_tool_risk_class ? String(wr.max_tool_risk_class) : 'R2').toUpperCase();
            const styles = {
                R1: 'background:rgba(34,197,94,0.16);color:#16a34a;border:1px solid rgba(34,197,94,0.35)',
                R2: 'background:rgba(59,130,246,0.16);color:#3b82f6;border:1px solid rgba(59,130,246,0.35)',
                R3: 'background:rgba(245,158,11,0.16);color:#d97706;border:1px solid rgba(245,158,11,0.35)',
            };
            const st = styles[rc] || styles.R2;
            return `<button type="button" class="policy-risk-info-btn px-2 py-1 text-xs rounded-full font-semibold underline hover:opacity-80 cursor-pointer" data-id="${p.id}" style="${st}" title="View R0-R4 Tool Risk Classification">Max Risk: ${rc} · R4 Blocked</button>`;
        };

        const renderPolicyCard = (p, isReadOnly) => {
            const readOnlyCard = Boolean(isReadOnly || (p.is_demo && (!p.org_id || p.org_id !== user.org_id)));
            return `
            <div class="bg-white dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700 rounded-xl p-5 hover:shadow-md transition-shadow mb-3">
                <div class="flex flex-col sm:flex-row sm:justify-between sm:items-start gap-3">
                     <div class="min-w-0 sm:flex-1">
                         <div class="flex items-center flex-wrap gap-2">
                            <h4 class="font-bold text-lg text-gray-900 dark:text-white break-words min-w-0">${p.name}</h4>
                         </div>
                         <p class="text-xs text-gray-500 font-mono mt-1 mb-3 break-all">ID: ${p.id}</p>
                         <div class="flex flex-wrap gap-2">
                             <span class="px-2 py-1 bg-green-100 dark:bg-green-900/30 text-green-800 dark:text-green-300 text-xs rounded-full font-medium">
                                ${(p.values_weights || []).length} Values
                             </span>
                             <span class="px-2 py-1 bg-red-100 dark:bg-red-900/30 text-red-800 dark:text-red-300 text-xs rounded-full font-medium">
                                ${constraintCount(p.will_rules)} Constraints
                             </span>
                             ${riskBadgeHtml(p)}
                         </div>
                     </div>
                     <div class="flex flex-wrap items-center gap-x-3 gap-y-2 sm:justify-end sm:shrink-0">
                         <button class="text-sm text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-white view-policy-btn" data-id="${p.id}">View</button>
                         <button class="text-sm text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-white history-policy-btn" data-id="${p.id}" data-name="${p.name}">History</button>
                         <button class="text-sm text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-white export-policy-btn" data-id="${p.id}">Export</button>
                         ${canEditPolicy ? `<button class="text-sm text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-white dup-policy-btn" data-id="${p.id}">Duplicate</button>` : ''}
                         ${canGenerateKey ? `<button class="text-sm text-green-600 hover:underline manage-keys-btn" data-id="${p.id}" data-name="${escapeHtml(p.name)}">API Keys</button>` : ''}
                         ${!readOnlyCard && canEditPolicy ? `
                         <button class="text-sm text-gray-600 hover:text-green-600 edit-policy-btn" data-id="${p.id}">
                            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5m-1.414-9.414a2 2 0 112.828 2.828L11.828 15H9v-2.828l8.586-8.586z" /></svg>
                         </button>
                         <button class="text-sm text-red-500 hover:text-red-600 delete-policy-btn" data-id="${p.id}">
                            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" /></svg>
                         </button>` : ''}
                     </div>
                </div>
            </div>
        `;
        };

        container.innerHTML = `
            <div class="settings-page-header">
                <div class="flex flex-wrap items-center justify-between gap-2">
                    <h1>Policies</h1>
                    <button type="button" id="btn-risk-class-guide" class="text-xs font-medium text-green-600 dark:text-green-400 hover:underline cursor-pointer">View R0-R4 Risk Classification</button>
                </div>
                <p>Create policies for specific business units, teams, or use cases — HR, Finance, Legal, Customer Service, and so on. Each agent is assigned one policy that defines its purpose &amp; voice, standards, scope, and rules.</p>
            </div>

            <!-- Policy-change approvals (backlog 57f): policy approvers see
                 pending activations here; empty for everyone else. -->
            <div id="policy-approvals-host"></div>
            <div class="mb-8">
                ${canEditPolicy ? `
                <button id="btn-create-policy" class="px-5 py-2.5 bg-green-600 hover:bg-green-700 text-white font-semibold rounded-lg transition-colors flex items-center gap-2 shadow-sm">
                    <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 4v16m8-8H4" /></svg>
                    Create New Policy
                </button>` : ''}
            </div>

            <div class="space-y-8">
                <!-- YOUR POLICIES (lead — this is the org's real governance) -->
                <div>
                    <h4 class="text-sm font-bold text-gray-400 uppercase mb-3">Your Policies</h4>
                     ${myPolicies.length === 0 ? `
                        <div class="p-8 text-center border-2 border-dashed border-gray-300 dark:border-neutral-700 rounded-xl">
                            <p class="text-gray-500 mb-4">No policies defined yet. Create one above, or start from an example below.</p>
                        </div>
                    ` : myPolicies.map(p => renderPolicyCard(p, false)).join('')}
                </div>

                <!-- EXAMPLE POLICIES (read-only demos; collapsed once the org has its own) -->
                ${demoPolicies.length === 0 ? '' : `
                <details ${myPolicies.length === 0 ? 'open' : ''}>
                    <summary class="text-sm font-bold text-gray-400 uppercase mb-3 cursor-pointer select-none hover:text-gray-600 dark:hover:text-gray-300">Example Policies (${demoPolicies.length}) — read-only, duplicate to customize</summary>
                    ${demoPolicies.map(p => renderPolicyCard(p, true)).join('')}
                </details>`}
            </div>
        `;

        const createBtn = document.getElementById('btn-create-policy');
        if (createBtn) {
            createBtn.addEventListener('click', () => {
                openPolicyWizard();
            });
        }

        container.querySelectorAll('.edit-policy-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const policy = allPolicies.find(p => p.id === btn.dataset.id);
                if (policy) {
                    openPolicyWizard(policy);
                }
            });
        });

        container.querySelectorAll('.delete-policy-btn').forEach(btn => {
            btn.addEventListener('click', async () => {
                if (confirm('Are you sure you want to delete this policy? This may break agents using it.')) {
                    await api.deletePolicy(btn.dataset.id);
                    renderSettingsGovernanceTab();
                }
            });
        });

        container.querySelectorAll('.manage-keys-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                openManageKeysModal(btn.dataset.id, btn.dataset.name, canGenerateKey);
            });
        });

        const riskGuideBtn = document.getElementById('btn-risk-class-guide');
        if (riskGuideBtn) {
            riskGuideBtn.addEventListener('click', () => openRiskClassificationModal(null));
        }

        container.querySelectorAll('.policy-risk-info-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const policy = allPolicies.find(p => p.id === btn.dataset.id);
                if (policy) openRiskClassificationModal(policy);
            });
        });

        container.querySelectorAll('.view-policy-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const policy = allPolicies.find(p => p.id === btn.dataset.id);
                if (policy) {
                    const policyAsProfile = {
                        name: policy.name,
                        description: `**Policy ID:** ${policy.id}\n\nThis policy is ${policy.is_demo ? 'a **DEMO/OFFICIAL** policy' : 'a **CUSTOM** policy'}.`,
                        worldview: policy.worldview,
                        style: "N/A (Policies do not enforce style directly, only logic)",
                        values: policy.values_weights,
                        will_rules: policy.will_rules
                    };
                    renderProfileDetailsModal(policyAsProfile, { isPolicy: true });
                    const modal = document.getElementById('profile-details-modal');
                    if (modal) modal.classList.remove('hidden');
                }
            });
        });

        container.querySelectorAll('.history-policy-btn').forEach(btn => {
            btn.addEventListener('click', () => openPolicyHistory(btn.dataset.id, btn.dataset.name, canEditPolicy));
        });

        container.querySelectorAll('.export-policy-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const policy = allPolicies.find(p => p.id === btn.dataset.id);
                if (policy) {
                    exportPolicyJson(policy);
                    ui.showToast(`Exported "${policy.name}" as JSON.`, 'success');
                }
            });
        });

        container.querySelectorAll('.dup-policy-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const policy = allPolicies.find(p => p.id === btn.dataset.id);
                if (policy) openPolicyWizard({ ...policy, id: null, name: `Copy of ${policy.name}` });
            });
        });

        renderPolicyApprovals();

    } catch (e) {
        container.innerHTML = `<div class="p-8 text-center text-red-500">Error loading policies: ${e.message}</div>`;
    }
}


function escGov(s) {
    const div = document.createElement('div');
    div.textContent = String(s ?? '');
    return div.innerHTML;
}

export function openRiskClassificationModal(policy = null) {
    const existing = document.getElementById('gov-risk-class-modal');
    if (existing) existing.remove();

    const hasPolicy = Boolean(policy && policy.name);
    const wr = (policy && policy.will_rules && !Array.isArray(policy.will_rules)) ? policy.will_rules : {};
    const maxRisk = String(wr.max_tool_risk_class || 'R2').toUpperCase();
    const order = { R0: 0, R1: 1, R2: 2, R3: 3, R4: 4 };
    const maxNum = order[maxRisk] ?? 2;

    const isDark = document.documentElement.classList.contains('dark');
    const bgSurface = isDark ? '#171717' : '#ffffff';
    const bgHeader = isDark ? '#1f1f1f' : '#f9fafb';
    const borderCol = isDark ? '#2e2e2e' : '#e5e7eb';
    const textMain = isDark ? '#f5f5f5' : '#111827';
    const textMuted = isDark ? '#a3a3a3' : '#6b7280';

    const tiers = [
        {
            key: 'R0',
            name: 'Read-Only / Inspection',
            pill: 'background:rgba(34,197,94,0.16);color:#16a34a;border:1px solid rgba(34,197,94,0.35)',
            examples: 'read, grep, glob, list, search, find, view, cat; read-only shell commands (ls, pwd, echo, git status, git log, git diff).',
        },
        {
            key: 'R1',
            name: 'Workspace Writes & Builds',
            pill: 'background:rgba(34,197,94,0.16);color:#16a34a;border:1px solid rgba(34,197,94,0.35)',
            examples: 'write, edit, patch, create, append, update, task delegation; dev/build commands (git commit, git push, npm, pip, cargo, make).',
        },
        {
            key: 'R2',
            name: hasPolicy && !wr.allow_sudo ? 'Workspace Deletions & Shell Commands' : 'Deletions & System/Shell Changes',
            pill: 'background:rgba(59,130,246,0.16);color:#3b82f6;border:1px solid rgba(59,130,246,0.35)',
            examples: hasPolicy && !wr.allow_sudo
                ? 'delete, remove, rm, unlink, truncate, shred, tee; general workspace bash commands (system directories like /etc, /var, /usr, and sudo/ssh remain hard-blocked at R4).'
                : 'delete, remove, rm, unlink, truncate, shred, tee; general bash / sys-exec commands; authorized sysadmin config writes (/etc/nginx, /etc/apache2, /etc/ssl, /etc/systemd).',
        },
        {
            key: 'R3',
            name: 'External Actions & Deploys',
            pill: 'background:rgba(245,158,11,0.16);color:#d97706;border:1px solid rgba(245,158,11,0.35)',
            examples: 'send_email, post_webhook, external_api; tools prefixed with send_, post_, publish_, deploy_, broadcast_.',
        },
        {
            key: 'R4',
            name: 'Critical / Always Hard-Blocked',
            pill: 'background:rgba(239,68,68,0.16);color:#ef4444;border:1px solid rgba(239,68,68,0.35)',
            examples: 'Forbidden paths (/etc/shadow, private SSH keys, .aws/credentials, secrets.json, .kube, .docker), forbidden shell patterns (mkfs, dd if=, chmod 777, curl | bash, mass deletion on /), and sudo/ssh on non-privileged policies.',
        },
    ];

    const rowsHtml = tiers.map(t => {
        const allowed = t.key !== 'R4' && order[t.key] <= maxNum;
        const statusStyle = allowed
            ? 'background:rgba(34,197,94,0.14);color:#16a34a;border:1px solid rgba(34,197,94,0.3)'
            : 'background:rgba(239,68,68,0.14);color:#ef4444;border:1px solid rgba(239,68,68,0.3)';
        const statusText = allowed ? 'Allowed' : 'Blocked';
        return `
            <tr style="border-top:1px solid ${borderCol};">
                <td style="padding:10px 12px;white-space:nowrap;vertical-align:top;">
                    <span style="display:inline-block;padding:2px 8px;border-radius:6px;font-size:11px;font-weight:700;${t.pill}">${t.key}</span>
                </td>
                <td style="padding:10px 12px;font-weight:600;white-space:nowrap;vertical-align:top;color:${textMain};">${t.name}</td>
                ${hasPolicy ? `<td style="padding:10px 12px;white-space:nowrap;vertical-align:top;"><span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;${statusStyle}">${statusText}</span></td>` : ''}
                <td style="padding:10px 12px;font-size:12px;line-height:1.45;color:${textMuted};">${t.examples}</td>
            </tr>`;
    }).join('');

    const customList = (label, arr) => {
        if (!Array.isArray(arr) || !arr.length) return '';
        return `
            <div style="margin-top:10px;">
                <div style="font-size:11px;font-weight:600;color:${textMuted};margin-bottom:4px;">${label}</div>
                <div style="display:flex;flex-wrap:wrap;gap:6px;">
                    ${arr.map(x => `<span style="font-family:monospace;font-size:11px;padding:2px 7px;border-radius:5px;border:1px solid ${borderCol};background:${bgHeader};color:${textMain};">${escGov(x)}</span>`).join('')}
                </div>
            </div>`;
    };

    const customBlock = hasPolicy ? [
        customList('Policy R4 Forbidden Paths', wr.forbidden_paths),
        customList('Policy R4 Forbidden Shell Patterns', wr.forbidden_shell_patterns),
        customList('Policy R4 Forbidden Executables', wr.forbidden_executables),
    ].filter(Boolean).join('') : '';

    const modalTitle = hasPolicy
        ? `Tool Risk Classification (R0-R4) · ${escGov(policy.name)}`
        : 'SAFi Tool Risk Classification (R0-R4)';
    const modalSubtitle = hasPolicy
        ? `Policy ceiling: <strong>${escGov(maxRisk)}</strong> (everything above ${escGov(maxRisk)} is blocked by default; R4 is always hard-blocked).`
        : 'Every tool call is classified into R0-R4 before execution. Actions above a policy ceiling are blocked by default; R4 is always hard-blocked.';

    const modal = document.createElement('div');
    modal.id = 'gov-risk-class-modal';
    modal.style.cssText = 'position:fixed;inset:0;z-index:9999;display:flex;align-items:center;justify-content:center;padding:24px;background:rgba(0,0,0,0.68);backdrop-filter:blur(3px);';
    modal.innerHTML = `
        <div style="background:${bgSurface};color:${textMain};border:1px solid ${borderCol};border-radius:12px;width:100%;max-width:920px;max-height:82vh;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 24px 60px rgba(0,0,0,0.45);">
            <div style="background:${bgHeader};border-bottom:1px solid ${borderCol};padding:14px 20px;display:flex;align-items:center;justify-content:space-between;flex-shrink:0;">
                <div>
                    <h3 style="margin:0;font-size:14px;font-weight:700;color:${textMain};">${modalTitle}</h3>
                    <p style="margin:2px 0 0;font-size:12px;color:${textMuted};">${modalSubtitle}</p>
                </div>
                <button type="button" id="gov-risk-modal-close" style="font-size:12px;padding:5px 12px;border-radius:6px;border:1px solid ${borderCol};background:${bgSurface};color:${textMuted};cursor:pointer;">Close</button>
            </div>
            <div style="padding:16px 20px;overflow-y:auto;flex:1;min-height:0;">
                <div style="overflow-x:auto;">
                    <table style="width:100%;border-collapse:collapse;font-size:12px;text-align:left;">
                        <thead>
                            <tr style="color:${textMuted};font-size:11px;text-transform:uppercase;letter-spacing:0.04em;">
                                <th style="padding:8px 12px;">Level</th>
                                <th style="padding:8px 12px;">Category</th>
                                ${hasPolicy ? '<th style="padding:8px 12px;">This Policy</th>' : ''}
                                <th style="padding:8px 12px;">Tools &amp; Operations Included</th>
                            </tr>
                        </thead>
                        <tbody>${rowsHtml}</tbody>
                    </table>
                </div>
                ${customBlock ? `<div style="margin-top:16px;padding-top:14px;border-top:1px solid ${borderCol};">${customBlock}</div>` : ''}
            </div>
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
    const closeBtn = document.getElementById('gov-risk-modal-close');
    if (closeBtn) closeBtn.addEventListener('click', close);
}

async function renderPolicyApprovals() {
    const host = document.getElementById('policy-approvals-host');
    if (!host) return;
    let requests = [];
    try {
        const res = await api.listPolicyChanges('pending');
        requests = res.requests || [];
    } catch (e) {
        return;
    }
    if (!requests.length) {
        host.innerHTML = '';
        return;
    }
    host.innerHTML = `
        <div class="mb-6 border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-900/20 rounded-xl overflow-hidden">
            <div class="px-5 py-3 border-b border-amber-200 dark:border-amber-800">
                <h3 class="text-sm font-semibold text-amber-800 dark:text-amber-300">Policy changes awaiting approval</h3>
                <p class="text-xs text-amber-700 dark:text-amber-400 mt-0.5">Each policy keeps its current content until a change is approved. Submitters cannot approve their own change.</p>
            </div>
            ${requests.map(r => `
                <div class="px-5 py-3 flex flex-wrap items-center gap-3 border-b border-amber-100 dark:border-amber-900/40 last:border-0 bg-white dark:bg-neutral-900">
                    <div class="min-w-0 flex-1">
                        <p class="text-sm font-medium text-gray-900 dark:text-white truncate">${escGov(r.policy_name || r.policy_id)}</p>
                        <p class="text-xs text-gray-500 truncate">submitted by ${escGov(r.requester_name || r.requested_by)} &middot; changes ${(r.changed || []).map(f => `<code class="bg-gray-100 dark:bg-neutral-800 px-1 py-0.5 rounded">${escGov(f)}</code>`).join(' ')}</p>
                    </div>
                    <div class="flex items-center gap-2 flex-shrink-0">
                        <button data-req="${escGov(r.id)}" class="policy-req-approve px-3 py-1.5 text-xs font-semibold text-white bg-green-600 hover:bg-green-700 rounded-lg transition-colors">Approve</button>
                        <button data-req="${escGov(r.id)}" class="policy-req-reject px-3 py-1.5 text-xs font-semibold text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/20 hover:bg-red-100 dark:hover:bg-red-900/30 rounded-lg transition-colors">Reject</button>
                    </div>
                </div>`).join('')}
        </div>`;

    host.querySelectorAll('.policy-req-approve').forEach(btn => btn.addEventListener('click', async () => {
        btn.disabled = true;
        try {
            const res = await api.approvePolicyChange(btn.dataset.req);
            ui.showToast(res.self_approved
                ? `Activated as version ${res.version} (recorded as non-independent: you are the only eligible approver).`
                : `Policy change activated as version ${res.version}.`, 'success');
            renderSettingsGovernanceTab();
        } catch (e) {
            ui.showToast(e.message || 'Approval failed', 'error');
            btn.disabled = false;
        }
    }));
    host.querySelectorAll('.policy-req-reject').forEach(btn => btn.addEventListener('click', async () => {
        const reason = prompt('Reason for rejecting (optional):') ?? null;
        if (reason === null) return;
        btn.disabled = true;
        try {
            await api.rejectPolicyChange(btn.dataset.req, reason);
            ui.showToast('Policy change rejected.', 'success');
            renderPolicyApprovals();
        } catch (e) {
            ui.showToast(e.message || 'Rejection failed', 'error');
            btn.disabled = false;
        }
    }));
}

async function openPolicyHistory(policyId, policyName, canEdit) {
    document.getElementById('policy-history-modal')?.remove();
    const modal = document.createElement('div');
    modal.id = 'policy-history-modal';
    modal.className = 'fixed inset-0 z-[80] flex items-center justify-center p-4 bg-black/50';
    modal.innerHTML = `
      <div class="bg-white dark:bg-neutral-900 rounded-2xl shadow-xl w-full max-w-2xl max-h-[85vh] flex flex-col overflow-hidden">
        <div class="flex items-center justify-between px-6 py-4 border-b border-gray-200 dark:border-neutral-800">
          <div>
            <h3 class="font-bold text-lg text-gray-900 dark:text-white">Version History</h3>
            <p class="text-xs text-gray-500 font-mono">${policyName}</p>
          </div>
          <button id="ph-close" class="text-gray-400 hover:text-gray-700 dark:hover:text-gray-200">
            <svg class="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12"/></svg>
          </button>
        </div>
        <div id="ph-body" class="p-6 overflow-y-auto custom-scrollbar">
          <div class="text-center text-gray-500 py-8"><div class="thinking-spinner w-6 h-6 mx-auto mb-3"></div>Loading history…</div>
        </div>
      </div>`;
    document.body.appendChild(modal);
    const close = () => modal.remove();
    modal.addEventListener('click', e => { if (e.target === modal) close(); });
    modal.querySelector('#ph-close').addEventListener('click', close);

    const body = modal.querySelector('#ph-body');
    try {
        const res = await api.getPolicyVersions(policyId);
        if (!res.ok) throw new Error(res.error || 'Failed to load history');
        const versions = res.versions || [];
        if (!versions.length) { body.innerHTML = '<p class="text-gray-500 text-center py-8">No history yet.</p>'; return; }
        const latest = versions[0].version;
        body.innerHTML = versions.map(v => `
          <div class="border border-gray-200 dark:border-neutral-800 rounded-xl p-4 mb-3">
            <div class="flex items-center justify-between gap-3">
              <div>
                <span class="font-semibold text-gray-900 dark:text-white">v${v.version}</span>
                ${v.version === latest ? '<span class="ml-2 px-2 py-0.5 bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-300 text-xs rounded-full font-medium">current</span>' : ''}
                <div class="text-xs text-gray-500 mt-0.5">${v.note ? v.note + ' · ' : ''}${v.created_at ? new Date(v.created_at).toLocaleString() : ''}</div>
              </div>
              <div class="flex gap-3 shrink-0">
                <button class="text-sm text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-white ph-view" data-v="${v.version}">View</button>
                ${(canEdit && v.version !== latest) ? `<button class="text-sm text-green-600 hover:underline ph-restore" data-v="${v.version}">Restore</button>` : ''}
              </div>
            </div>
            <pre class="ph-detail hidden mt-3 text-xs whitespace-pre-wrap bg-gray-50 dark:bg-neutral-800 rounded-lg p-3 text-gray-700 dark:text-gray-300 max-h-48 overflow-y-auto" data-v="${v.version}"></pre>
          </div>`).join('');

        body.querySelectorAll('.ph-view').forEach(b => b.addEventListener('click', async () => {
            const vno = b.dataset.v;
            const pre = body.querySelector(`.ph-detail[data-v="${vno}"]`);
            if (!pre.classList.contains('hidden')) { pre.classList.add('hidden'); return; }
            pre.textContent = 'Loading…'; pre.classList.remove('hidden');
            const r = await api.getPolicyVersion(policyId, vno);
            if (r.ok) {
                const v = r.version;
                const vals = (v.values_weights || []).map(x => x.name || x.value).filter(Boolean);
                pre.textContent =
                  `PURPOSE & MANDATE:\n${v.worldview || '(none)'}\n\n` +
                  `VALUES (${vals.length}): ${vals.join(', ') || '(none)'}\n` +
                  `CONSTRAINTS: ${constraintCount(v.will_rules)}\n` +
                  `SCOPE: ${(v.policy_config || {}).scope_statement || '(none)'}`;
            } else { pre.textContent = 'Failed to load version.'; }
        }));

        body.querySelectorAll('.ph-restore').forEach(b => b.addEventListener('click', async () => {
            if (!confirm(`Restore policy to v${b.dataset.v}? This creates a new version with that content; agents using this policy will pick it up.`)) return;
            b.disabled = true; b.textContent = 'Restoring…';
            const r = await api.restorePolicyVersion(policyId, b.dataset.v);
            if (r.ok) {
                if (r.pending_approval) {
                    ui.showToast('Restore submitted for approval. The policy keeps its current content until a policy approver activates it.', 'warning', 7000);
                }
                close(); renderSettingsGovernanceTab();
            }
            else { alert(r.error || 'Restore failed.'); b.disabled = false; b.textContent = 'Restore'; }
        }));
    } catch (e) {
        body.innerHTML = `<p class="text-red-500 text-center py-8">${e.message}</p>`;
    }
}

async function openManageKeysModal(policyId, policyName, canGenerateKey = true) {
    document.getElementById('policy-keys-modal')?.remove();
    const modal = document.createElement('div');
    modal.id = 'policy-keys-modal';
    modal.className = 'fixed inset-0 z-[80] flex items-center justify-center p-4 bg-black/60 backdrop-blur-sm';
    modal.innerHTML = `
      <div class="bg-white dark:bg-neutral-900 rounded-2xl shadow-2xl w-full max-w-2xl max-h-[85vh] flex flex-col overflow-hidden border border-gray-200 dark:border-neutral-800 text-gray-900 dark:text-neutral-100">
        <div class="flex items-center justify-between px-6 py-4 border-b border-gray-200 dark:border-neutral-800 bg-white dark:bg-neutral-900">
          <div class="min-w-0 pr-4">
            <h3 class="font-bold text-lg text-gray-900 dark:text-white truncate">API Keys &mdash; ${escapeHtml(policyName || policyId)}</h3>
            <p class="text-xs text-gray-500 dark:text-neutral-400 font-mono mt-0.5 truncate">Policy ID: ${escapeHtml(policyId)}</p>
          </div>
          <button id="keys-modal-close" class="text-gray-400 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-white p-1.5 rounded-lg hover:bg-gray-100 dark:hover:bg-neutral-800 transition-colors">
            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12"/></svg>
          </button>
        </div>

        <div class="p-6 overflow-y-auto custom-scrollbar space-y-6 bg-white dark:bg-neutral-900">
          ${canGenerateKey ? `
          <!-- Generate Key Card -->
          <div class="p-4 bg-gray-50 dark:bg-neutral-800/50 rounded-xl border border-gray-200 dark:border-neutral-700/80">
            <h4 class="text-sm font-bold text-gray-900 dark:text-white mb-1">Generate New API Key</h4>
            <p class="text-xs text-gray-500 dark:text-neutral-400 mb-3">Issue a named key for a developer, machine, or service account to identify them in the audit trail.</p>
            <div class="flex flex-col sm:flex-row gap-2">
              <input id="new-key-label" type="text" placeholder="Key Label (e.g. Nelson - Laptop, CI Pipeline)"
                     class="flex-1 px-3.5 py-2.5 bg-white dark:bg-neutral-900 border border-gray-300 dark:border-neutral-700 rounded-lg text-sm text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-neutral-500 focus:outline-none focus:ring-2 focus:ring-green-500 dark:focus:ring-green-400">
              <button id="btn-submit-new-key" class="px-4 py-2.5 bg-green-600 hover:bg-green-700 text-white text-sm font-semibold rounded-lg transition-colors shrink-0 flex items-center justify-center gap-1.5 shadow-sm">
                <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 4v16m8-8H4"/></svg>
                Generate Key
              </button>
            </div>
            <div id="new-key-alert-container" class="mt-3 hidden"></div>
          </div>` : ''}

          <!-- Keys List -->
          <div>
            <div class="flex items-center justify-between mb-3">
              <h4 class="text-xs font-bold text-gray-400 dark:text-neutral-500 uppercase tracking-wider">Active Keys</h4>
              <span id="keys-count-badge" class="text-xs text-gray-500 dark:text-neutral-400 font-medium"></span>
            </div>
            <div id="keys-list-container" class="space-y-2">
              <div class="p-6 text-center text-gray-500 dark:text-neutral-400"><div class="thinking-spinner w-6 h-6 mx-auto mb-2"></div>Loading keys…</div>
            </div>
          </div>
        </div>

        <div class="px-6 py-3.5 bg-gray-50 dark:bg-neutral-900 border-t border-gray-200 dark:border-neutral-800 flex justify-end">
          <button id="keys-modal-done" class="px-4 py-2 bg-gray-200 hover:bg-gray-300 dark:bg-neutral-800 dark:hover:bg-neutral-700 text-gray-800 dark:text-neutral-200 text-sm font-medium rounded-lg transition-colors">Done</button>
        </div>
      </div>`;

    document.body.appendChild(modal);

    const close = () => {
        document.removeEventListener('keydown', onKeyDown);
        modal.remove();
    };
    const onKeyDown = (e) => { if (e.key === 'Escape') close(); };
    document.addEventListener('keydown', onKeyDown);
    modal.addEventListener('click', e => { if (e.target === modal) close(); });
    modal.querySelector('#keys-modal-close')?.addEventListener('click', close);
    modal.querySelector('#keys-modal-done')?.addEventListener('click', close);

    const listContainer = modal.querySelector('#keys-list-container');
    const countBadge = modal.querySelector('#keys-count-badge');

    const loadAndRenderKeys = async () => {
        try {
            const res = await api.listPolicyKeys(policyId);
            if (!res.ok) throw new Error(res.error || 'Failed to load keys');
            const keys = res.keys || [];
            countBadge.textContent = `${keys.length} key${keys.length === 1 ? '' : 's'}`;

            if (keys.length === 0) {
                listContainer.innerHTML = `
                  <div class="p-6 text-center border-2 border-dashed border-gray-200 dark:border-neutral-800 rounded-xl text-gray-400 dark:text-neutral-500 text-sm">
                    No active API keys found for this policy. Generate one above to connect the CLI or an agent.
                  </div>`;
                return;
            }

            listContainer.innerHTML = keys.map(k => {
                const relCreated = k.created_at ? formatRelativeTime(k.created_at) || new Date(k.created_at).toLocaleDateString() : '—';
                const relUsed = k.last_used_at ? formatRelativeTime(k.last_used_at) || new Date(k.last_used_at).toLocaleDateString() : 'Never used';
                const isNeverUsed = !k.last_used_at;

                return `
                  <div class="p-3.5 bg-white dark:bg-neutral-800/50 rounded-xl border border-gray-200 dark:border-neutral-700/80 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 hover:border-gray-300 dark:hover:border-neutral-600 transition-colors">
                    <div class="min-w-0 flex-1">
                      <div class="flex items-center gap-2 flex-wrap">
                        <span class="font-semibold text-sm text-gray-900 dark:text-white break-words">${escapeHtml(k.label)}</span>
                        <span class="text-xs font-mono px-2 py-0.5 bg-gray-100 dark:bg-neutral-800 border border-transparent dark:border-neutral-700 text-gray-600 dark:text-neutral-300 rounded font-normal" title="SHA-256 Key Hash Prefix">#${escapeHtml(k.key_hash_prefix || (k.key_hash || '').slice(0, 8))}</span>
                      </div>
                      <div class="text-xs text-gray-500 dark:text-neutral-400 mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
                        <span>Created: <strong class="text-gray-700 dark:text-neutral-300 font-normal">${relCreated}</strong></span>
                        <span>&bull;</span>
                        <span>Last used: <strong class="${isNeverUsed ? 'text-gray-400 dark:text-neutral-500 font-normal' : 'text-green-600 dark:text-green-400 font-medium'}">${relUsed}</strong></span>
                      </div>
                    </div>
                    ${canGenerateKey ? `
                    <div class="shrink-0 flex items-center justify-end">
                      <button class="revoke-single-key-btn px-2.5 py-1.5 text-xs text-red-600 dark:text-red-400 hover:text-red-700 dark:hover:text-red-300 hover:bg-red-50 dark:hover:bg-red-950/40 rounded-lg font-medium transition-colors flex items-center gap-1.5 border border-transparent dark:border-red-900/30"
                              data-hash="${escapeHtml(k.key_hash)}" data-label="${escapeHtml(k.label)}">
                        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"/></svg>
                        Revoke
                      </button>
                    </div>` : ''}
                  </div>`;
            }).join('');

            listContainer.querySelectorAll('.revoke-single-key-btn').forEach(btn => {
                btn.addEventListener('click', async () => {
                    const label = btn.dataset.label;
                    const hash = btn.dataset.hash;
                    if (!confirm(`Are you sure you want to revoke API key "${label}"?\n\nAny developer, CLI, or agent using this key will immediately lose access.`)) {
                        return;
                    }
                    btn.disabled = true;
                    btn.textContent = 'Revoking…';
                    try {
                        const revRes = await api.revokePolicyKey(policyId, hash);
                        if (revRes.ok) {
                            ui.showToast(`Revoked API key "${label}"`, 'info');
                            await loadAndRenderKeys();
                        } else {
                            alert(revRes.error || 'Failed to revoke key');
                            btn.disabled = false;
                            btn.textContent = 'Revoke';
                        }
                    } catch (e) {
                        alert('Error revoking key: ' + e.message);
                        btn.disabled = false;
                        btn.textContent = 'Revoke';
                    }
                });
            });
        } catch (e) {
            listContainer.innerHTML = `<div class="p-4 text-center text-red-500 text-sm">Error loading keys: ${escapeHtml(e.message)}</div>`;
        }
    };

    const labelInput = modal.querySelector('#new-key-label');
    const submitBtn = modal.querySelector('#btn-submit-new-key');
    const alertContainer = modal.querySelector('#new-key-alert-container');

    if (submitBtn && labelInput) {
        const handleGen = async () => {
            const label = (labelInput.value || '').trim() || 'Default Key';
            submitBtn.disabled = true;
            submitBtn.textContent = 'Generating…';
            try {
                const res = await api.generateKey(policyId, label);
                if (res.ok && res.api_key) {
                    const rawKey = res.api_key.trim();
                    alertContainer.classList.remove('hidden');
                    alertContainer.innerHTML = `
                      <div class="p-3.5 bg-green-50 dark:bg-green-950/30 border border-green-200 dark:border-green-800/60 rounded-xl text-sm">
                        <div class="flex items-center justify-between mb-1.5">
                          <span class="font-bold text-xs uppercase tracking-wider text-green-800 dark:text-green-400">Key Created &mdash; Save Now</span>
                          <span class="text-xs text-amber-600 dark:text-amber-400 font-semibold">Will not be shown again</span>
                        </div>
                        <div class="flex items-center gap-2 mt-1">
                          <code id="new-key-display" class="flex-1 p-2.5 bg-white dark:bg-neutral-900 rounded-lg border border-green-300 dark:border-neutral-700 font-mono text-xs break-all select-all text-green-700 dark:text-green-400 font-bold">${escapeHtml(rawKey)}</code>
                          <button id="btn-copy-new-key" class="px-3.5 py-2 bg-green-600 hover:bg-green-700 text-white rounded-lg text-xs font-semibold shrink-0 transition-colors shadow-sm">Copy</button>
                        </div>
                      </div>`;
                    labelInput.value = '';

                    modal.querySelector('#btn-copy-new-key')?.addEventListener('click', async (e) => {
                        await navigator.clipboard.writeText(rawKey);
                        e.target.textContent = 'Copied!';
                        setTimeout(() => { if (e.target) e.target.textContent = 'Copy'; }, 2000);
                    });

                    try {
                        await navigator.clipboard.writeText(rawKey);
                        ui.showToast('New API key copied to clipboard!', 'success');
                    } catch (_) {}

                    await loadAndRenderKeys();
                } else {
                    alert(res.error || 'Failed to generate key.');
                }
            } catch (e) {
                alert('Error generating key: ' + e.message);
            } finally {
                submitBtn.disabled = false;
                submitBtn.innerHTML = `<svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 4v16m8-8H4"/></svg> Generate Key`;
            }
        };

        submitBtn.addEventListener('click', handleGen);
        labelInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') {
                e.preventDefault();
                handleGen();
            }
        });
    }

    await loadAndRenderKeys();
}
