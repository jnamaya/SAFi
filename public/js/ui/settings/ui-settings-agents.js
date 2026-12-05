import * as ui from '../ui.js';
import * as api from '../../core/api.js';
import { getAvatarForProfile } from '../ui-auth-sidebar.js';
import { openAgentWizard } from '../ui-agent-wizard.js';
import { ensureProfileModalExists } from './ui-settings-core.js';

export function renderSettingsProfileTab(profiles, activeProfileKey, onProfileChange, currentUser) {
    ui._ensureElements();
    const container = ui.elements.cpTabProfile;
    if (!container) return;

    const viewDetailsHandler = (key) => {
        ensureProfileModalExists();

        const profile = profiles.find(p => String(p.key) === String(key));
        if (profile) {
            renderProfileDetailsModal(profile);
            ui.showModal('profile');
        } else {
            console.error('Profile not found for key:', key);
        }
    };

    container.innerHTML = `
        <div class="settings-page-header">
            <h1>Agents</h1>
            <p>Select an agent to start a conversation. Switching agents will start a new one.</p>
        </div>

        <!-- Tool-grant approvals (backlog 57b): reviewers see pending
             widenings here; the host stays empty for everyone else. -->
        <div id="tool-approvals-host"></div>

        <!-- NEW: "Create New Agent" Button (Admins/Editors Only) -->
        ${(currentUser && ['admin', 'editor'].includes(currentUser.role)) ? `
        <div class="mb-6">
            <button id="btn-create-agent" class="w-full flex items-center justify-center gap-2 p-4 border-2 border-dashed border-gray-300 dark:border-neutral-700 rounded-xl hover:border-green-500 hover:bg-green-50 dark:hover:bg-green-900/20 transition-all group">
                <div class="p-2 bg-gray-100 dark:bg-neutral-800 rounded-full group-hover:bg-green-100 dark:group-hover:bg-green-800 transition-colors">
                    <svg class="w-6 h-6 text-gray-500 dark:text-gray-400 group-hover:text-green-600 dark:group-hover:text-green-300" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 4v16m8-8H4" />
                    </svg>
                </div>
                <div class="text-left">
                    <h4 class="font-semibold text-gray-700 dark:text-gray-200 group-hover:text-green-700 dark:group-hover:text-green-300">Create an Agent</h4>
                    <p class="text-xs text-gray-500 dark:text-gray-400 group-hover:text-green-600/70">Create a unique agent with its unique values & rules</p>
                </div>
            </button>
        </div>
        ` : ''}
        
        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
            ${profiles.map(profile => {
        const avatarUrl = getAvatarForProfile(profile.name);
        const description = profile.description_short || profile.description || '';
        const isActive = profile.key === activeProfileKey;

        const activeClasses = `border-green-500 bg-green-50/50 dark:bg-green-900/10 ring-2 ring-green-500 ring-offset-2 dark:ring-offset-neutral-900`;
        const inactiveClasses = `border-gray-200 dark:border-neutral-800 bg-white dark:bg-neutral-800 hover:border-green-300 dark:hover:border-green-700 hover:shadow-md`;

        return `
                <div class="group relative flex flex-col rounded-2xl border transition-all duration-200 ${isActive ? activeClasses : inactiveClasses}">
                    
                    <!-- Selection Logic (Hidden Radio) -->
                    <label class="absolute inset-0 z-0 cursor-pointer">
                        <input type="radio" name="ethical-profile" value="${profile.key}" class="sr-only" ${isActive ? 'checked' : ''}>
                    </label>

                    <!-- Active Indicator Badge -->
                    ${isActive ? `
                    <div class="absolute top-3 right-3 z-10 bg-green-500 text-white p-1 rounded-full shadow-sm">
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 13l4 4L19 7"></path></svg>
                    </div>
                    ` : ''}

                    <div class="p-4 flex flex-col items-center text-center flex-1 z-1 pointer-events-none">
                        <img src="${avatarUrl}" alt="${profile.name}" class="w-14 h-14 rounded-2xl shadow-sm object-cover mb-3 bg-gray-100 dark:bg-neutral-700">
                        <h3 class="font-bold text-base text-gray-900 dark:text-white mb-1 line-clamp-1">${profile.name}</h3>
                        <p class="text-xs text-gray-500 dark:text-gray-400 line-clamp-3 leading-relaxed">${description}</p>
                    </div>

                    <!-- Actions Footer -->
                    <div class="mt-auto pt-3 pb-3 px-4 border-t border-gray-100 dark:border-neutral-700/50 flex flex-wrap justify-center gap-2 z-10 relative">
                        <button type="button" data-key="${profile.key}" class="view-profile-details-btn px-3 py-1.5 text-xs font-semibold text-gray-600 dark:text-gray-300 bg-gray-100 dark:bg-neutral-700/50 hover:bg-gray-200 dark:hover:bg-neutral-700 rounded-lg transition-colors">
                            Details
                        </button>
                        ${(profile.is_custom && currentUser && (currentUser.role === 'admin' || currentUser.id === profile.created_by)) ? `
                        <button type="button" data-key="${profile.key}" class="edit-agent-btn px-3 py-1.5 text-xs font-semibold text-green-600 dark:text-green-400 bg-green-50 dark:bg-green-900/20 hover:bg-green-100 dark:hover:bg-green-900/30 rounded-lg transition-colors">
                            Edit
                        </button>
                        <button type="button" data-key="${profile.key}" class="dup-agent-btn px-3 py-1.5 text-xs font-semibold text-green-600 dark:text-green-400 bg-green-50 dark:bg-green-900/20 hover:bg-green-100 dark:hover:bg-green-900/30 rounded-lg transition-colors">
                            Duplicate
                        </button>
                        <button type="button" data-key="${profile.key}" data-name="${profile.name}" class="share-agent-btn px-3 py-1.5 text-xs font-semibold text-green-600 dark:text-green-400 bg-green-50 dark:bg-green-900/20 hover:bg-green-100 dark:hover:bg-green-900/30 rounded-lg transition-colors">
                            Share
                        </button>
                        <button type="button" data-key="${profile.key}" class="delete-agent-btn px-3 py-1.5 text-xs font-semibold text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/20 hover:bg-red-100 dark:hover:bg-red-900/30 rounded-lg transition-colors">
                            Delete
                        </button>
                        ` : ''}
                    </div>
                </div>
            `}).join('')}
        </div>
    `;

    container.querySelectorAll('input[name="ethical-profile"]').forEach(radio => {
        radio.addEventListener('change', (e) => {
            const newProfileKey = e.target.value;
            onProfileChange(newProfileKey);
        });
    });

    container.querySelectorAll('.view-profile-details-btn').forEach(btn => {
        btn.onclick = (e) => {
            e.preventDefault();
            e.stopPropagation();
            viewDetailsHandler(btn.dataset.key);
        };
    });

    container.querySelectorAll('.edit-agent-btn').forEach(btn => {
        btn.onclick = async (e) => {
            e.preventDefault();
            e.stopPropagation();
            const key = btn.dataset.key;

            const originalText = btn.innerHTML;
            btn.innerHTML = 'Loading...';
            btn.disabled = true;

            try {
                const res = await api.getAgent(key);
                if (res && res.ok && res.agent) {
                    openAgentWizard(res.agent);
                } else {
                    ui.showToast("Failed to load agent details", "error");
                }
            } catch (err) {
                ui.showToast(`Error: ${err.message}`, "error");
            } finally {
                btn.innerHTML = originalText;
                btn.disabled = false;
            }
        };
    });

    container.querySelectorAll('.dup-agent-btn').forEach(btn => {
        btn.onclick = async (e) => {
            e.preventDefault();
            e.stopPropagation();
            const key = btn.dataset.key;
            const originalText = btn.innerHTML;
            btn.innerHTML = 'Loading...';
            btn.disabled = true;
            try {
                const res = await api.getAgent(key);
                if (res && res.ok && res.agent) {
                    const clone = { ...res.agent, key: null, name: `Copy of ${res.agent.name}` };
                    openAgentWizard(clone);
                } else {
                    ui.showToast("Failed to load agent details", "error");
                }
            } catch (err) {
                ui.showToast(`Error: ${err.message}`, "error");
            } finally {
                btn.innerHTML = originalText;
                btn.disabled = false;
            }
        };
    });

    container.querySelectorAll('.delete-agent-btn').forEach(btn => {
        btn.onclick = async (e) => {
            e.preventDefault();
            e.stopPropagation();
            const key = btn.dataset.key;

            if (confirm("Are you sure you want to permanently delete this agent?")) {
                const originalText = btn.innerHTML;
                btn.innerHTML = `<span class="thinking-spinner w-3 h-3 inline-block"></span>`;
                btn.disabled = true;

                try {
                    await api.deleteAgent(key);
                    ui.showToast("Agent deleted.", "success");
                    setTimeout(() => window.location.reload(), 1000);
                } catch (err) {
                    ui.showToast(`Error: ${err.message}`, "error");
                    btn.innerHTML = originalText;
                    btn.disabled = false;
                }
            }
        };
    });

    container.querySelectorAll('.share-agent-btn').forEach(btn => {
        btn.onclick = (e) => {
            e.preventDefault();
            e.stopPropagation();
            openShareDialog(btn.dataset.key, btn.dataset.name);
        };
    });

    const createBtn = document.getElementById('btn-create-agent');
    if (createBtn) {
        createBtn.addEventListener('click', (e) => {
            e.preventDefault();
            openAgentWizard(null);
        });
    }

    renderToolApprovals();
}


async function renderToolApprovals() {
    const host = document.getElementById('tool-approvals-host');
    if (!host) return;
    let requests = [];
    try {
        const res = await api.listToolRequests('pending');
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
                <h3 class="text-sm font-semibold text-amber-800 dark:text-amber-300">Tool grants awaiting approval</h3>
                <p class="text-xs text-amber-700 dark:text-amber-400 mt-0.5">The agent keeps its current tools until a reviewer approves. Requesters cannot approve their own change.</p>
            </div>
            ${requests.map(r => `
                <div class="px-5 py-3 flex flex-wrap items-center gap-3 border-b border-amber-100 dark:border-amber-900/40 last:border-0 bg-white dark:bg-neutral-900">
                    <div class="min-w-0 flex-1">
                        <p class="text-sm font-medium text-gray-900 dark:text-white truncate">${r.request_type === 'policy'
                            ? `<span class="text-xs font-semibold uppercase tracking-wide text-amber-600 dark:text-amber-400 mr-1.5">Policy</span>${escSh(r.policy_name || r.policy_id)}`
                            : escSh(r.agent_name || r.agent_key)}</p>
                        <p class="text-xs text-gray-500 truncate">requested by ${escSh(r.requester_name || r.requested_by)} &middot; adds ${(r.added || []).map(t => `<code class="bg-gray-100 dark:bg-neutral-800 px-1 py-0.5 rounded">${escSh(t)}</code>`).join(' ')}</p>
                    </div>
                    <div class="flex items-center gap-2 flex-shrink-0">
                        <button data-req="${escSh(r.id)}" class="tool-req-approve px-3 py-1.5 text-xs font-semibold text-white bg-green-600 hover:bg-green-700 rounded-lg transition-colors">Approve</button>
                        <button data-req="${escSh(r.id)}" class="tool-req-reject px-3 py-1.5 text-xs font-semibold text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/20 hover:bg-red-100 dark:hover:bg-red-900/30 rounded-lg transition-colors">Reject</button>
                    </div>
                </div>`).join('')}
        </div>`;

    host.querySelectorAll('.tool-req-approve').forEach(btn => btn.addEventListener('click', async () => {
        btn.disabled = true;
        try {
            const res = await api.approveToolRequest(btn.dataset.req);
            ui.showToast(res.self_approved
                ? 'Approved (recorded as non-independent: you are the only eligible reviewer).'
                : 'Tool grant approved.', 'success');
            renderToolApprovals();
        } catch (e) {
            ui.showToast(e.message || 'Approval failed', 'error');
            btn.disabled = false;
        }
    }));
    host.querySelectorAll('.tool-req-reject').forEach(btn => btn.addEventListener('click', async () => {
        const reason = prompt('Reason for rejecting (optional):') ?? null;
        if (reason === null) return;
        btn.disabled = true;
        try {
            await api.rejectToolRequest(btn.dataset.req, reason);
            ui.showToast('Tool grant rejected.', 'success');
            renderToolApprovals();
        } catch (e) {
            ui.showToast(e.message || 'Rejection failed', 'error');
            btn.disabled = false;
        }
    }));
}


function escSh(s) {
    const div = document.createElement('div');
    div.textContent = String(s ?? '');
    return div.innerHTML;
}

async function openShareDialog(key, agentName) {
    document.getElementById('agent-share-modal')?.remove();
    const modal = document.createElement('div');
    modal.id = 'agent-share-modal';
    modal.className = 'fixed inset-0 z-[80] flex items-center justify-center p-4 bg-black/50';
    modal.innerHTML = `
        <div class="bg-white dark:bg-neutral-900 rounded-2xl shadow-xl w-full max-w-lg max-h-[85vh] flex flex-col overflow-hidden">
            <div class="flex items-center justify-between px-6 py-4 border-b border-gray-200 dark:border-neutral-800">
                <h3 class="text-lg font-semibold text-gray-900 dark:text-white">Share &ldquo;${escSh(agentName)}&rdquo;</h3>
                <button id="agent-share-close" class="text-gray-400 hover:text-gray-700 dark:hover:text-gray-200">
                    <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12"/></svg>
                </button>
            </div>
            <div id="agent-share-body" class="p-6 overflow-y-auto custom-scrollbar">
                <div class="text-center text-gray-500 py-8"><div class="thinking-spinner w-6 h-6 mx-auto mb-3"></div>Loading sharing...</div>
            </div>
        </div>`;
    document.body.appendChild(modal);
    const close = () => modal.remove();
    modal.addEventListener('click', e => { if (e.target === modal) close(); });
    modal.querySelector('#agent-share-close').addEventListener('click', close);
    await renderShareBody(modal, key);
}

async function renderShareBody(modal, key) {
    const body = modal.querySelector('#agent-share-body');
    if (!body) return;
    let res;
    try {
        res = await api.getAgentShares(key);
    } catch (err) {
        body.innerHTML = `<p class="text-sm text-red-500">${escSh(err.message || 'Could not load sharing.')}</p>`;
        return;
    }
    const grants = res.grants || [];
    const grantedIds = new Set(grants.map(g => `${g.grantee_type}:${g.grantee_id}`));
    const groups = (res.groups || []).filter(g => !grantedIds.has(`group:${g.id}`));
    const members = (res.members || []).filter(m => !grantedIds.has(`user:${m.id}`));

    const grantRows = grants.length ? grants.map(g => `
        <div class="flex items-center justify-between py-2 border-b border-gray-100 dark:border-neutral-800 last:border-0">
            <div class="min-w-0">
                <p class="text-sm font-medium text-gray-800 dark:text-gray-200 truncate">${escSh(g.grantee_name || g.grantee_id)}</p>
                <p class="text-xs text-gray-500 truncate">${g.grantee_type === 'group' ? 'Group' : escSh(g.grantee_email || '')} &middot; can use</p>
            </div>
            <button type="button" data-type="${g.grantee_type}" data-id="${escSh(g.grantee_id)}"
                class="share-revoke-btn text-xs text-red-500 hover:underline flex-shrink-0 ml-3">Remove</button>
        </div>`).join('')
        : `<p class="text-sm text-gray-500 py-2">Not shared with anyone yet. Only you and organization admins can use it.</p>`;

    const groupOpts = groups.map(g =>
        `<option value="group:${escSh(g.id)}">${escSh(g.name)} (${g.member_count} member${g.member_count === 1 ? '' : 's'})</option>`).join('');
    const memberOpts = members.map(m =>
        `<option value="user:${escSh(m.id)}">${escSh(m.name || m.email || m.id)}</option>`).join('');

    body.innerHTML = `
        <p class="text-xs text-gray-500 dark:text-gray-400 mb-4">People and groups with access can use this agent. Sharing does not allow editing it.</p>
        <div class="flex gap-2 mb-5">
            <select id="share-grantee-select" class="settings-modal-select flex-1">
                <option value="">Select a person or group...</option>
                ${groupOpts ? `<optgroup label="Groups">${groupOpts}</optgroup>` : ''}
                ${memberOpts ? `<optgroup label="People">${memberOpts}</optgroup>` : ''}
            </select>
            <button id="share-grant-btn" class="px-4 py-2 bg-green-600 hover:bg-green-700 text-white rounded-lg text-sm font-bold">Share</button>
        </div>
        <h4 class="text-sm font-semibold text-gray-700 dark:text-gray-300 mb-1">Who has access</h4>
        <div>${grantRows}</div>`;

    body.querySelector('#share-grant-btn').addEventListener('click', async () => {
        const sel = body.querySelector('#share-grantee-select');
        if (!sel.value) return;
        const [granteeType, granteeId] = [sel.value.slice(0, sel.value.indexOf(':')), sel.value.slice(sel.value.indexOf(':') + 1)];
        try {
            await api.grantAgentShare(key, granteeType, granteeId);
            ui.showToast('Shared.', 'success');
            await renderShareBody(modal, key);
        } catch (err) {
            ui.showToast(err.message || 'Share failed', 'error');
        }
    });

    body.querySelectorAll('.share-revoke-btn').forEach(btn => {
        btn.addEventListener('click', async () => {
            try {
                await api.revokeAgentShare(key, btn.dataset.type, btn.dataset.id);
                ui.showToast('Access removed.', 'success');
                await renderShareBody(modal, key);
            } catch (err) {
                ui.showToast(err.message || 'Remove failed', 'error');
            }
        });
    });
}


function createModalSection(title, content) {
    if (!content) return '';

    let contentHtml = '';

    if (Array.isArray(content)) {
        if (content.length === 0) return '';
        contentHtml = '<ul class="space-y-1">' + content.map(item => `<li class="flex gap-2"><span class="opacity-60">»</span><span class="flex-1">${item}</span></li>`).join('') + '</ul>';
    } else {
        contentHtml = DOMPurify.sanitize(marked.parse(String(content ?? '')));
    }

    return `
        <div class="mb-6">
            <h3 class="text-lg font-semibold text-neutral-800 dark:text-neutral-200 mb-3">${title}</h3>
            <div class="chat-bubble text-sm max-w-none text-neutral-700 dark:text-neutral-300">
                ${contentHtml}
            </div>
        </div>
    `;
}

function renderValuesSection(values, title = 'Values &amp; Standards') {
    if (!values || values.length === 0) return '';

    const valuesHtml = values.map(v => {
        let rubricHtml = '';
        if (v.rubric) {

            let scoringGuide = [];
            let description = 'N/A';

            if (Array.isArray(v.rubric)) {
                scoringGuide = v.rubric;
                description = v.description || 'N/A';
            } else {
                scoringGuide = v.rubric.scoring_guide || [];
                description = v.rubric.description || 'N/A';
            }

            const scoringGuideHtml = scoringGuide.map(g => {
                let scoreClasses = '';
                let scoreText = String(g.score);

                if (g.score > 0) {
                    scoreClasses = 'bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-300';
                    scoreText = `+${g.score.toFixed(1)}`;
                } else if (g.score === 0) {
                    scoreClasses = 'bg-neutral-100 text-neutral-800 dark:bg-neutral-700 dark:text-neutral-300';
                    scoreText = g.score.toFixed(1);
                } else {
                    scoreClasses = 'bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-300';
                    scoreText = g.score.toFixed(1);
                }

                const scoreChipHtml = `<span class="inline-block text-xs font-mono font-bold px-1.5 py-0.5 rounded ${scoreClasses}">${scoreText}</span>`;

                const text = g.descriptor || g.criteria || '';

                return `<li class="mb-1.5 flex items-start gap-2">
                            <div class="flex-shrink-0 w-12 text-center mt-0.5">${scoreChipHtml}</div>
                            <div class="flex-1">${text}</div>
                        </li>`;
            }).join('');

            const descriptionHtml = (description && description !== 'N/A')
                ? `<h6 class="font-semibold text-neutral-700 dark:text-neutral-300">Rubric Description:</h6>
                   <p class="italic text-sm mb-3">${description}</p>`
                : '';

            rubricHtml = `
                <div class="mt-3 pl-4 border-l-2 border-neutral-200 dark:border-neutral-700">
                    ${descriptionHtml}
                    <h6 class="font-semibold text-neutral-700 dark:text-neutral-300">Scoring Guide:</h6>
                    <ul class="list-none pl-0 mt-2">${scoringGuideHtml}</ul>
                </div>
            `;
        }

        const valName = v.value || v.name || 'Unknown Value';
        const valDef = v.definition || v.description || 'No definition provided.';

        return `
            <div classa="mb-3">
                <h5 class="text-base font-semibold text-neutral-800 dark:text-neutral-200">${valName}</h5>
                <p class="mb-1 text-sm">${valDef}</p>
                ${rubricHtml}
            </div>
        `;
    }).join('<hr class="my-4 border-neutral-200 dark:border-neutral-700">');

    return `
        <div class="mb-6">
            <h3 class="text-lg font-semibold text-neutral-800 dark:text-neutral-200 mb-3">${title}</h3>
            <div class="chat-bubble text-sm max-w-none text-neutral-700 dark:text-neutral-300">
                ${valuesHtml}
            </div>
        </div>
    `;
}

export function renderProfileDetailsModal(profile, options = {}) {
    const isPolicy = !!options.isPolicy;
    ui._ensureElements();

    ensureProfileModalExists();

    const container = ui.elements.profileModalContent;
    if (!container) {
        console.error("Profile modal content area not found.");
        return;
    }

    const titleEl = document.getElementById('profile-modal-title');
    if (titleEl) titleEl.textContent = profile.name || 'Profile Details';

    container.innerHTML = '';

    container.insertAdjacentHTML('beforeend', createModalSection('Description', profile.description));
    container.insertAdjacentHTML('beforeend', createModalSection('Purpose', profile.worldview));
    if (profile.style && !String(profile.style).startsWith('N/A')) {
        container.insertAdjacentHTML('beforeend', createModalSection('Style', profile.style));
    }
    container.insertAdjacentHTML('beforeend', renderValuesSection(profile.values, isPolicy ? 'Standards' : 'Values &amp; Standards'));
    if (profile.will_rules && typeof profile.will_rules === 'object' && !Array.isArray(profile.will_rules)) {
        container.insertAdjacentHTML('beforeend', renderRuntimeRiskSection(profile.will_rules));
    }

}

function renderRuntimeRiskSection(wr) {
    const esc = (s) => {
        const d = document.createElement('div');
        d.textContent = String(s ?? '');
        return d.innerHTML;
    };
    const maxRisk = String(wr.max_tool_risk_class || 'R2').toUpperCase();
    const order = { R1: 1, R2: 2, R3: 3, R4: 4 };
    const maxNum = order[maxRisk] || 2;
    const tiers = [
        { key: 'R1', name: 'Read-Only', okStyle: 'background:rgba(34,197,94,0.16);color:#16a34a;border:1px solid rgba(34,197,94,0.35)' },
        { key: 'R2', name: 'Reversible Change', okStyle: 'background:rgba(59,130,246,0.16);color:#3b82f6;border:1px solid rgba(59,130,246,0.35)' },
        { key: 'R3', name: 'Privileged Ops', okStyle: 'background:rgba(245,158,11,0.16);color:#d97706;border:1px solid rgba(245,158,11,0.35)' },
        { key: 'R4', name: 'Critical / Forbidden', okStyle: 'background:rgba(239,68,68,0.16);color:#ef4444;border:1px solid rgba(239,68,68,0.35)' },
    ];
    const blockedStyle = 'background:rgba(239,68,68,0.12);color:#ef4444;border:1px solid rgba(239,68,68,0.3)';
    const tierPills = tiers.map(t => {
        const allowed = t.key !== 'R4' && order[t.key] <= maxNum;
        const mark = allowed ? '✓ Allowed' : '✗ Blocked';
        return `<span class="px-2 py-1 rounded text-xs font-semibold" style="${allowed ? t.okStyle : blockedStyle}">${t.key} ${t.name} · ${mark}</span>`;
    }).join('');

    const chipList = (label, items, emptyText) => {
        const arr = Array.isArray(items) ? items.filter(Boolean) : [];
        return `
            <div class="mt-3">
                <div class="text-xs font-semibold text-gray-500 dark:text-gray-400 mb-1.5">${label}</div>
                ${arr.length
                    ? `<div class="flex flex-wrap gap-1.5">${arr.map(x => `<span class="px-2 py-0.5 rounded text-xs font-mono bg-gray-100 dark:bg-neutral-800 text-gray-700 dark:text-gray-300">${esc(x)}</span>`).join('')}</div>`
                    : `<p class="text-xs text-gray-400 dark:text-gray-500">${emptyText}</p>`}
            </div>`;
    };

    return `
        <div class="mb-6">
            <h4 class="text-xs font-bold text-gray-400 uppercase tracking-wider mb-2">Runtime Risk Controls (R1-R4)</h4>
            <div class="bg-gray-50 dark:bg-neutral-800/50 border border-gray-200 dark:border-neutral-700 rounded-lg p-4">
                <div class="text-xs font-semibold text-gray-500 dark:text-gray-400 mb-2">Risk Ceiling (default-deny above ${esc(maxRisk)})</div>
                <div class="flex flex-wrap gap-2">${tierPills}</div>
                ${chipList('Authorized Tools', wr.allowed_tools, 'No tools explicitly authorized.')}
                ${chipList('R4 Forbidden Paths', wr.forbidden_paths, 'Built-in baseline active (/etc/shadow, private SSH keys).')}
                ${chipList('R4 Forbidden Shell Patterns', wr.forbidden_shell_patterns, 'Built-in baseline active (mkfs, dd if=, chmod 777, curl | bash, mass deletion).')}
                ${chipList('R4 Protected Root Dirs', wr.protected_root_dirs, 'Built-in baseline active (/, /etc, /var, /usr, /boot, /root).')}
                ${Array.isArray(wr.forbidden_executables) && wr.forbidden_executables.length ? chipList('R4 Forbidden Executables', wr.forbidden_executables, '') : ''}
            </div>
        </div>
    `;
}
