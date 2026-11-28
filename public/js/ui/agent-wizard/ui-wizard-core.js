import * as api from '../../core/api.js';
import * as ui from '../ui.js';

import {
    renderIdentityStep, validateIdentityStep
} from './ui-wizard-step1.js';
import {
    renderToolsStep, validateToolsStep
} from './ui-wizard-step2.js';
import {
    renderIntellectStep, validateIntellectStep
} from './ui-wizard-step3.js';
import {
    renderSafetyStep, validateSafetyStep
} from './ui-wizard-step4.js';
import {
    renderReviewStep
} from './ui-wizard-review.js';

let currentStep = 1;
const TOTAL_STEPS = 5;
let _renderToken = 0;
let _initialSnapshot = "";

const DEFAULT_WILL_RULES = () => ({
    structural_requirements: {
        require_disclaimer: false,
        mandatory_disclaimer_substring: "",
        banned_markdown_syntaxes: []
    },
    early_prompt_blacklist: []
});

function defaultAgentData() {
    return {
        key: "",
        name: "",
        description: "",
        avatar: "",
        instructions: "",
        style: "",
        values: [],
        policy_id: "standalone",
        is_update_mode: false,
        visibility: "private",
        grants: [],
        shared_groups: [],
        rag_knowledge_base: "",
        rag_format_string: "",
        tools: [],
        scope_statement: "",
        will_rules: DEFAULT_WILL_RULES(),
        max_agent_turns: null,
        track_work_context: true,
        history_turns: null,
        history_max_chars: null
    };
}

function serializeAgentState(data) {
    const clean = Object.fromEntries(
        Object.entries(data || {}).filter(([k]) => !k.startsWith('_'))
    );
    return JSON.stringify(clean);
}

export let agentData = defaultAgentData();

export function openAgentWizard(existingAgent = null) {
    currentStep = 1;

    if (existingAgent) {
        const isUpdate = !!existingAgent.key;
        agentData = {
            ...defaultAgentData(),
            key: existingAgent.key || "",
            name: existingAgent.name || "",
            description: existingAgent.description || "",
            avatar: existingAgent.avatar || "",
            instructions: (existingAgent.worldview || "").replace("--- Organizational Policy ---\n", "").split("--- SPECIFIC ROLE ---\n").pop() || "",
            style: existingAgent.style || "",
            values: existingAgent.values || [],
            policy_id: existingAgent.policy_id || "standalone",
            visibility: existingAgent.visibility || "private",
            grants: existingAgent.grants ? [...existingAgent.grants] : [],
            shared_groups: existingAgent.shared_groups ? [...existingAgent.shared_groups] : [],
            is_update_mode: isUpdate,
            rag_knowledge_base: existingAgent.rag_knowledge_base || "",
            rag_format_string: existingAgent.rag_format_string || "",
            tools: existingAgent.tools ? [...existingAgent.tools] : [],
            scope_statement: existingAgent.scope_statement || "",
            will_rules: (existingAgent.will_rules && !Array.isArray(existingAgent.will_rules))
                ? existingAgent.will_rules
                : DEFAULT_WILL_RULES(),
            max_agent_turns: existingAgent.max_agent_turns || null,
            track_work_context: existingAgent.track_work_context !== false,
            history_turns: existingAgent.history_turns ?? null,
            history_max_chars: existingAgent.history_max_chars ?? null
        };
        if (existingAgent.worldview && !agentData.instructions) {
            agentData.instructions = existingAgent.worldview;
        }
    } else {
        agentData = defaultAgentData();
    }
    _initialSnapshot = serializeAgentState(agentData);

    ensureWizardInlineExists();

    const activeTab = document.querySelector('.tab-content:not(.hidden):not(#agent-wizard-view)');
    if (activeTab) {
        document.body.dataset.wizardPreviousTab = activeTab.id;
        activeTab.classList.add('hidden');
    }

    const title = document.getElementById('wizard-title');
    if (title) title.innerText = agentData.is_update_mode ? "Edit Agent" : "Create New Agent";

    renderStep(1);

    document.getElementById('agent-wizard-view').classList.remove('hidden');
    document.getElementById('agent-wizard-view').classList.add('flex');
}

export function closeWizard() {
    const wizardView = document.getElementById('agent-wizard-view');
    wizardView.classList.add('hidden');
    wizardView.classList.remove('flex');

    const prevTabId = document.body.dataset.wizardPreviousTab;
    if (prevTabId) {
        const prevTab = document.getElementById(prevTabId);
        if (prevTab) prevTab.classList.remove('hidden');
        delete document.body.dataset.wizardPreviousTab;
    } else {
        const agentsTab = document.getElementById('tab-agents');
        if (agentsTab) agentsTab.classList.remove('hidden');
    }
}


function ensureWizardInlineExists() {
    if (document.getElementById('wizard-progress-track')) return;

    const container = document.getElementById('agent-wizard-view');
    if (!container) return;

    const html = `
        <div class="w-full h-full flex flex-col bg-white dark:bg-black">
            
            <!-- Header -->
            <div class="bg-gray-50 dark:bg-neutral-950 px-6 py-4 border-b border-neutral-200 dark:border-neutral-800 flex justify-between items-center shrink-0">
                <div>
                    <h3 class="text-xl font-bold text-gray-900 dark:text-white" id="wizard-title">Create New Agent</h3>
                    <p class="text-sm text-gray-500 dark:text-gray-400">Step <span id="wizard-step-num">1</span> of ${TOTAL_STEPS}</p>
                </div>
                <button id="close-wizard-btn" class="text-gray-400 hover:text-gray-500 dark:hover:text-gray-300 p-2 rounded-full hover:bg-neutral-200 dark:hover:bg-neutral-800 transition-colors">
                    <svg class="h-6 w-6" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12" /></svg>
                </button>
            </div>

            <!-- Progress Bar -->
            <div class="w-full bg-gray-200 dark:bg-neutral-800 h-1 shrink-0 flex">
                <div id="wizard-progress-track" class="h-full bg-green-600 transition-all duration-300" style="width: 0%"></div>
            </div>
            
            <!-- Step Labels (highlighted by updateProgress) -->
            <div id="wizard-step-labels" class="flex justify-between px-6 py-2 text-xs text-gray-400 uppercase font-bold tracking-wider border-b border-neutral-100 dark:border-neutral-800 bg-white dark:bg-neutral-950 overflow-x-auto">
                <span>Identity</span>
                <span>Tools</span>
                <span>Role</span>
                <span>Settings</span>
                <span>Review</span>
            </div>

            <!-- Content Area - Scrollable -->
            <div id="wizard-content" class="flex-1 overflow-y-auto custom-scrollbar p-6 md:p-12 max-w-7xl mx-auto w-full"></div>

            <!-- Footer -->
            <div class="bg-gray-50 dark:bg-neutral-950 px-6 py-4 border-t border-neutral-200 dark:border-neutral-800 flex justify-between shrink-0">
                <button id="wizard-back-btn" class="px-6 py-2.5 rounded-lg text-sm font-medium text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-neutral-800 disabled:opacity-50 transition-colors">Back</button>
                <div class="flex items-center gap-3">
                    <!-- Edit mode only: save from any step without walking to
                         Review. Runs the same finishWizard path as the final
                         step, after validating the step on screen. -->
                    <button id="wizard-save-btn" class="hidden px-6 py-2.5 rounded-lg text-sm font-semibold text-green-700 dark:text-green-300 border border-green-300 dark:border-green-700 hover:bg-green-50 dark:hover:bg-green-900/20 disabled:opacity-50 transition-colors">Save Changes</button>
                    <button id="wizard-next-btn" class="px-8 py-2.5 rounded-lg text-sm font-semibold text-white bg-green-600 hover:bg-green-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors shadow-sm">Next</button>
                </div>
            </div>
        </div>
    `;
    container.innerHTML = html;

    document.getElementById('close-wizard-btn').addEventListener('click', () => {
        if (_initialSnapshot && serializeAgentState(agentData) !== _initialSnapshot) {
            if (!window.confirm("Discard unsaved changes to this agent?")) {
                return;
            }
        }
        closeWizard();
    });
    document.getElementById('wizard-back-btn').addEventListener('click', prevStep);
    document.getElementById('wizard-next-btn').addEventListener('click', nextStep);
    document.getElementById('wizard-save-btn').addEventListener('click', () => {
        if (!validateCurrentStep()) return;
        finishWizard(document.getElementById('wizard-save-btn'));
    });
}

function updateProgress() {
    document.getElementById('wizard-step-num').innerText = currentStep;
    document.getElementById('wizard-progress-track').style.width = `${(currentStep / TOTAL_STEPS) * 100}%`;

    const backBtn = document.getElementById('wizard-back-btn');
    const nextBtn = document.getElementById('wizard-next-btn');
    const labels = document.querySelectorAll('#wizard-step-labels span');

    backBtn.disabled = currentStep === 1;

    labels.forEach((el, idx) => {
        if (idx + 1 <= currentStep) el.classList.add('text-green-600', 'dark:text-green-400');
        else el.classList.remove('text-green-600', 'dark:text-green-400');
    });

    const isEdit = !!agentData.is_update_mode;
    nextBtn.innerText = currentStep === TOTAL_STEPS
        ? (isEdit ? 'Save Changes' : 'Create Agent')
        : 'Next';

    const saveBtn = document.getElementById('wizard-save-btn');
    if (saveBtn) {
        if (isEdit && currentStep < TOTAL_STEPS) saveBtn.classList.remove('hidden');
        else saveBtn.classList.add('hidden');
    }
}

async function renderStep(step) {
    const myToken = ++_renderToken;
    updateProgress();
    const container = document.getElementById('wizard-content');
    container.innerHTML = '';

    try {
        switch (step) {
            case 1: await renderIdentityStep(container, agentData); break;
            case 2: await renderToolsStep(container, agentData); break;
            case 3: renderIntellectStep(container, agentData); break;
            case 4: renderSafetyStep(container, agentData); break;
            case 5:
                if (!agentData.is_update_mode && agentData.name) {
                    const generatedKey = await generateAgentKey(agentData.name);
                    if (myToken !== _renderToken) return;
                    agentData.key = generatedKey;
                }
                renderReviewStep(container, agentData);
                break;
        }
    } catch (e) {
        console.error("Render Step Failed", e);
        if (myToken === _renderToken) {
            container.innerHTML = `<div class="text-red-500">Error rendering step ${step}: ${e.message}</div>`;
        }
    }
}

async function generateAgentKey(name) {
    let prefix = "org";
    try {
        const res = await api.getMyOrganization();
        const org = res ? res.organization : null;

        if (org) {
            if (org.domain_verified && org.domain_to_verify) {
                prefix = org.domain_to_verify.replace(/\./g, '_').toLowerCase();
            } else if (org.id) {
                prefix = `org_${org.id.substring(0, 4)}`;
            }
        }
    } catch (e) { console.warn("Naming fetch failed", e); }

    const normalized = String(name || "")
        .normalize("NFKD")
        .replace(/[\u0300-\u036f]/g, "")
        .toLowerCase()
        .trim()
        .replace(/\s+/g, "_")
        .replace(/[^a-z0-9_]/g, "")
        .replace(/^_+|_+$/g, "");
    const nameSlug = normalized || `agent_${Math.random().toString(36).substring(2, 6)}`;
    return `${prefix}_${nameSlug}`;
}

function nextStep() {
    if (!validateCurrentStep()) return;

    if (currentStep < TOTAL_STEPS) {
        currentStep++;
        renderStep(currentStep);
    } else {
        finishWizard();
    }
}

function prevStep() {
    if (currentStep > 1) {
        currentStep--;
        renderStep(currentStep);
    }
}

function validateCurrentStep() {
    switch (currentStep) {
        case 1: return validateIdentityStep(agentData);
        case 2: return validateToolsStep(agentData);
        case 3: return validateIntellectStep(agentData);
        case 4: return validateSafetyStep(agentData);
        case 5: return true;
        default: return true;
    }
}

async function finishWizard(btn = null) {
    btn = btn || document.getElementById('wizard-next-btn');
    const originalText = btn.innerText;
    btn.innerHTML = `<span class="thinking-spinner w-4 h-4 inline-block"></span> Saving...`;
    btn.disabled = true;

    try {
        if (!agentData.is_update_mode && agentData.name) {
            agentData.key = await generateAgentKey(agentData.name);
        }

        const payload = Object.fromEntries(
            Object.entries(agentData).filter(([k]) => !k.startsWith('_'))
        );
        payload.worldview = agentData.instructions;

        const res = await api.saveAgent(payload);

        if (res && (res === 'QUEUED' || res.ok)) {
            const pending = (res && Array.isArray(res.tools_pending_approval)) ? res.tools_pending_approval : [];
            if (pending.length) {
                ui.showToast(`Saved. ${pending.length} tool grant${pending.length === 1 ? '' : 's'} (${pending.join(', ')}) awaits approval by an admin or auditor.`, 'warning', 6000);
            } else {
                ui.showToast(agentData.is_update_mode ? "Agent Updated!" : "Agent Created!", "success");
            }
            closeWizard();
            setTimeout(() => {
                window.location.reload();
            }, pending.length ? 2600 : 500);
        } else {
            throw new Error(res.error || "Save failed");
        }
    } catch (e) {
        console.error("Save Agent Error:", e);
        let msg = e.message;

        try {
            if (msg.includes("{")) {
                const json = JSON.parse(msg);
                if (json.error) msg = json.error;
            }
        } catch (parseErr) {   }

        if (msg.includes("already exists") || msg.includes("Agent exists")) {
            ui.showToast("An agent with this name already exists. Please choose a different name.", "error");
        } else {
            ui.showToast(`Error: ${msg}`, "error");
        }
    } finally {
        btn.innerHTML = originalText;
        btn.disabled = false;
    }
}
