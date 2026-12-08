/**
 * settings.js — PBI Score Settings Page
 * Profile CRUD, category toggles, prefix editor, export/import.
 */
(function () {
    "use strict";

    // ─── Focus Trap (A11y) ───
    function trapFocus(container) {
        const focusable = container.querySelectorAll(
            'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'
        );
        const first = focusable[0];
        const last = focusable[focusable.length - 1];

        function handler(e) {
            if (e.key !== "Tab") return;
            if (e.shiftKey) {
                if (document.activeElement === first) { e.preventDefault(); last.focus(); }
            } else {
                if (document.activeElement === last) { e.preventDefault(); first.focus(); }
            }
        }
        container.addEventListener("keydown", handler);
        return () => container.removeEventListener("keydown", handler);
    }

    function escapeHtml(str) {
        const div = document.createElement('div');
        div.textContent = str;
        return div.innerHTML;
    }

    const API = "/api/settings";
    let profiles = [];
    let currentProfile = null;
    let isDirty = false;

    // DOM refs
    const profileSelect = document.getElementById("profileSelect");
    const btnNew = document.getElementById("btnNewProfile");
    const btnRename = document.getElementById("btnRename");
    const btnDelete = document.getElementById("btnDeleteProfile");
    const btnSetDefault = document.getElementById("btnSetDefault");
    const btnExport = document.getElementById("btnExport");
    const btnImport = document.getElementById("btnImport");
    const btnReset = document.getElementById("btnReset");
    const importInput = document.getElementById("importFileInput");
    const saveBar = document.getElementById("saveBar");
    const btnSave = document.getElementById("btnSave");
    const btnDiscard = document.getElementById("btnDiscard");
    const depBadge = document.getElementById("depBadge");
    const prefixGrid = document.getElementById("prefixGrid");

    // Modal DOM refs
    const modalOverlay = document.getElementById("profileModal");
    const modalTitle = document.getElementById("modalTitle");
    const modalInput = document.getElementById("modalInput");
    const modalConfirm = document.getElementById("modalConfirm");
    const modalCancel = document.getElementById("modalCancel");

    // Confirm Dialog DOM refs
    const confirmOverlay = document.getElementById("confirmDialog");
    const confirmCard = confirmOverlay.querySelector(".confirm-card");
    const confirmTitle = document.getElementById("confirmTitle");
    const confirmMessage = document.getElementById("confirmMessage");
    const confirmOk = document.getElementById("confirmOk");
    const confirmCancel = document.getElementById("confirmCancel");

    // Prefix key-to-i18n mapping
    var PREFIX_KEYS = {
        cd_: "settings.prefixCd",
        nm_: "settings.prefixNm",
        ds_: "settings.prefixDs",
        id_: "settings.prefixId",
        dt_: "settings.prefixDt",
        hr_: "settings.prefixHr",
        ts_: "settings.prefixTs",
        fl_: "settings.prefixFl",
        qt_: "settings.prefixQt",
        nu_: "settings.prefixNu",
        vl_: "settings.prefixVl",
        pc_: "settings.prefixPc",
        c_: "settings.prefixC",
        cg_: "settings.prefixCg",
    };

    function getPrefixLabel(key) {
        return t(PREFIX_KEYS[key] || key);
    }

    // ─── CSRF helper ───
    function getCsrfToken() {
        const m = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]*)/);
        return m ? decodeURIComponent(m[1]) : '';
    }

    // ─── API helpers ───
    async function api(path, opts = {}) {
        const headers = { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken(), ...opts.headers };
        let res;
        try {
            res = await fetch(`${API}${path}`, { ...opts, headers });
        } catch (e) {
            throw new Error(t('common.networkError'));
        }
        if (!res.ok) {
            const err = await res.json().catch(() => ({ detail: t('common.requestFailed') }));
            throw new Error(err.detail || t('common.requestFailed'));
        }
        return res;
    }

    // ─── Toast ───
    function toast(msg, type = "success") {
        const el = document.getElementById("settingsToast");
        el.setAttribute('role', 'status');
        el.setAttribute('aria-live', 'polite');
        el.textContent = msg;
        el.className = `settings-toast ${type} show`;
        setTimeout(() => el.classList.remove("show"), 2800);
    }

    // ─── Load profiles ───
    async function loadProfiles() {
        try {
            const res = await api("/profiles");
            profiles = await res.json();
            renderProfileSelect();
            if (profiles.length > 0) {
                const def = profiles.find((p) => p.is_default) || profiles[0];
                selectProfile(def.id);
            } else {
                // No profiles, create one
                await createProfile("Default");
            }
        } catch (e) {
            toast(e.message, "error");
        }
    }

    function renderProfileSelect() {
        profileSelect.textContent = "";
        profiles.forEach((p) => {
            const opt = document.createElement("option");
            opt.value = p.id;
            opt.textContent = p.name + (p.is_default ? " \u2605" : "");
            profileSelect.appendChild(opt);
        });
        btnNew.disabled = profiles.length >= 5;
        if (profiles.length >= 5) btnNew.title = t('settings.profileMaxReached', { count: 5 });
        if (profileSelect._csRebuild) profileSelect._csRebuild();
    }

    function selectProfile(id) {
        const p = profiles.find((x) => x.id === id);
        if (!p) return;
        currentProfile = JSON.parse(JSON.stringify(p)); // deep clone
        profileSelect.value = id;
        renderCategories();
        renderPrefixes();
        renderQualityGate();
        setDirty(false);
        // Disable delete for default profile
        const isDefault = currentProfile.is_default;
        btnDelete.disabled = isDefault;
        btnDelete.title = isDefault ? t('settings.profileCannotDeleteDefault') : t('settings.profileDelete');
        btnSetDefault.disabled = isDefault;
    }

    // ─── Categories ───
    function renderCategories() {
        const cats = currentProfile.config.categories;
        Object.keys(cats).forEach((key) => {
            const cb = document.getElementById(`cat_${key}`);
            const card = document.getElementById(`card_${key}`);
            if (cb) cb.checked = cats[key];
            if (card) card.classList.toggle("selected", cats[key]);
        });
        updateDependency();
    }

    function updateDependency() {
        const daxOn = document.getElementById("cat_dax").checked;
        const govCard = document.getElementById("card_governance");
        const govCb = document.getElementById("cat_governance");
        if (!daxOn) {
            govCb.checked = false;
            govCard.classList.remove("selected");
            govCard.classList.add("locked");
            depBadge.classList.remove("hidden");
        } else {
            govCard.classList.remove("locked");
            depBadge.classList.add("hidden");
        }
    }

    function toggleCategoryCard(card) {
        const cat = card.dataset.cat;
        const cb = document.getElementById(`cat_${cat}`);
        if (!cb || !currentProfile) return;
        const newVal = !cb.checked;
        cb.checked = newVal;
        card.classList.toggle("selected", newVal);
        currentProfile.config.categories[cat] = newVal;
        if (cat === "dax") {
            if (!newVal) currentProfile.config.categories.governance = false;
            updateDependency();
        }
        setDirty(true);
    }

    document.querySelectorAll(".category-card").forEach((card) => {
        card.addEventListener("click", (e) => {
            if (e.target.closest("input")) return;
            toggleCategoryCard(card);
        });
    });

    // ─── Prefixes ───
    function renderPrefixes() {
        prefixGrid.textContent = "";
        const prefixes = currentProfile.config.naming_prefixes;
        Object.keys(PREFIX_KEYS).forEach((key) => {
            const label = getPrefixLabel(key);
            const val = prefixes[key] || key;
            const item = document.createElement("div");
            item.className = "prefix-item";

            const keySpan = document.createElement("span");
            keySpan.className = "prefix-key";
            keySpan.textContent = label;
            item.appendChild(keySpan);

            const arrow = document.createElement("span");
            arrow.className = "prefix-arrow";
            arrow.textContent = "\u2192";
            item.appendChild(arrow);

            const input = document.createElement("input");
            input.type = "text";
            input.value = val;
            input.dataset.prefix = key;
            input.placeholder = key;
            input.maxLength = 10;
            input.title = t('settings.prefixDefault', { prefix: key });
            item.appendChild(input);

            prefixGrid.appendChild(item);
        });
        prefixGrid.querySelectorAll("input").forEach((inp) => {
            inp.addEventListener("input", () => {
                const key = inp.dataset.prefix;
                const val = inp.value.trim();
                currentProfile.config.naming_prefixes[key] = val || key;
                setDirty(true);
            });
        });
    }

    // ─── Quality Gate ───
    function renderQualityGate() {
        const qg = (currentProfile.config && currentProfile.config.quality_gate) || {};
        const enabled = document.getElementById("qgEnabled");
        const fields = document.getElementById("qgFields");
        if (!enabled || !fields) return;

        enabled.checked = !!qg.enabled;
        fields.style.display = qg.enabled ? "" : "none";

        const minScore = document.getElementById("qgMinScore");
        const maxCritical = document.getElementById("qgMaxCritical");
        const maxHigh = document.getElementById("qgMaxHigh");

        if (minScore) minScore.value = qg.min_overall_score != null ? qg.min_overall_score : 75;
        if (maxCritical) maxCritical.value = qg.max_critical_violations != null ? qg.max_critical_violations : 0;
        if (maxHigh) maxHigh.value = qg.max_high_violations != null ? qg.max_high_violations : "";
    }

    function updateQualityGateConfig() {
        if (!currentProfile) return;
        const enabled = document.getElementById("qgEnabled");
        const fields = document.getElementById("qgFields");
        if (!enabled) return;

        fields.style.display = enabled.checked ? "" : "none";

        const minScore = document.getElementById("qgMinScore");
        const maxCritical = document.getElementById("qgMaxCritical");
        const maxHigh = document.getElementById("qgMaxHigh");

        currentProfile.config.quality_gate = {
            enabled: enabled.checked,
            min_overall_score: minScore && minScore.value !== "" ? Number(minScore.value) : null,
            max_critical_violations: maxCritical && maxCritical.value !== "" ? Number(maxCritical.value) : null,
            max_high_violations: maxHigh && maxHigh.value !== "" ? Number(maxHigh.value) : null,
        };
        setDirty(true);
    }

    // Bind quality gate change listeners
    ["qgEnabled", "qgMinScore", "qgMaxCritical", "qgMaxHigh"].forEach((id) => {
        const el = document.getElementById(id);
        if (el) el.addEventListener("change", updateQualityGateConfig);
        if (el && el.type === "number") el.addEventListener("input", updateQualityGateConfig);
    });

    // ─── Dirty state ───
    function setDirty(val) {
        isDirty = val;
        saveBar.classList.toggle("visible", val);
        // Warn user before navigating away with unsaved changes
        if (val) {
            window.onbeforeunload = () => "";
        } else {
            window.onbeforeunload = null;
        }
    }

    // ─── Profile Name Modal ───
    function openModal(title, defaultValue = "") {
        return new Promise((resolve) => {
            const triggerEl = document.activeElement;
            modalTitle.textContent = title;
            modalInput.value = defaultValue;
            modalOverlay.classList.add("active");
            const releaseTrap = trapFocus(modalOverlay.querySelector(".modal-card"));
            setTimeout(() => modalInput.focus(), 50);

            function cleanup() {
                releaseTrap();
                modalOverlay.classList.remove("active");
                modalConfirm.removeEventListener("click", onConfirm);
                modalCancel.removeEventListener("click", onCancel);
                modalInput.removeEventListener("keydown", onKey);
                modalOverlay.removeEventListener("click", onOverlay);
                if (triggerEl) triggerEl.focus();
            }
            function onConfirm() { cleanup(); resolve(modalInput.value.trim()); }
            function onCancel() { cleanup(); resolve(null); }
            function onKey(e) {
                if (e.key === "Enter") onConfirm();
                if (e.key === "Escape") onCancel();
            }
            function onOverlay(e) { if (e.target === modalOverlay) onCancel(); }

            modalConfirm.addEventListener("click", onConfirm);
            modalCancel.addEventListener("click", onCancel);
            modalInput.addEventListener("keydown", onKey);
            modalOverlay.addEventListener("click", onOverlay);
        });
    }

    // ─── Confirm Dialog (replaces native confirm()) ───
    function openConfirm(title, message, variant = "warning") {
        return new Promise((resolve) => {
            const triggerEl = document.activeElement;
            confirmTitle.textContent = title;
            confirmMessage.textContent = message;
            confirmCard.classList.remove("danger", "warning");
            confirmCard.classList.add(variant);
            confirmOk.textContent = variant === "danger" ? t('common.delete') : t('common.confirm');
            confirmOverlay.classList.add("active");
            const releaseTrap = trapFocus(confirmCard);

            function cleanup() {
                releaseTrap();
                confirmOverlay.classList.remove("active");
                confirmOk.removeEventListener("click", onOk);
                confirmCancel.removeEventListener("click", onNo);
                document.removeEventListener("keydown", onKey);
                confirmOverlay.removeEventListener("click", onOverlay);
                if (triggerEl) triggerEl.focus();
            }
            function onOk() { cleanup(); resolve(true); }
            function onNo() { cleanup(); resolve(false); }
            function onKey(e) {
                if (e.key === "Enter") onOk();
                if (e.key === "Escape") onNo();
            }
            function onOverlay(e) { if (e.target === confirmOverlay) onNo(); }

            confirmOk.addEventListener("click", onOk);
            confirmCancel.addEventListener("click", onNo);
            document.addEventListener("keydown", onKey);
            confirmOverlay.addEventListener("click", onOverlay);
        });
    }

    // ─── CRUD ───
    async function createProfile(name) {
        if (btnNew) btnNew.disabled = true;
        try {
            const res = await api("/profiles", {
                method: "POST",
                body: JSON.stringify({ name, is_default: profiles.length === 0 }),
            });
            const p = await res.json();
            profiles.push(p);
            renderProfileSelect();
            selectProfile(p.id);
            toast(t('settings.profileCreated', { name: name }));
        } catch (e) {
            toast(e.message, "error");
        } finally {
            if (btnNew) btnNew.disabled = profiles.length >= 5;
        }
    }

    async function saveProfile() {
        if (!currentProfile) return;
        if (btnSave) btnSave.disabled = true;
        try {
            await api(`/profiles/${currentProfile.id}`, {
                method: "PUT",
                body: JSON.stringify({
                    name: currentProfile.name,
                    config: currentProfile.config,
                }),
            });
            // Update local state
            const idx = profiles.findIndex((p) => p.id === currentProfile.id);
            if (idx >= 0) profiles[idx] = { ...profiles[idx], config: currentProfile.config };
            setDirty(false);
            toast(t('settings.settingsSaved'));
        } catch (e) {
            toast(e.message, "error");
        } finally {
            if (btnSave) btnSave.disabled = false;
        }
    }

    async function deleteProfile() {
        if (!currentProfile) return;
        if (currentProfile.is_default) {
            toast(t('settings.profileCannotDeleteDefault'), "error");
            return;
        }
        if (profiles.length <= 1) {
            toast(t('settings.profileCannotDeleteOnly'), "error");
            return;
        }
        const ok = await openConfirm(t('settings.confirmDeleteTitle'), t('settings.confirmDeleteMessage', { name: currentProfile.name }), "danger");
        if (!ok) return;
        if (btnDelete) btnDelete.disabled = true;
        try {
            await api(`/profiles/${currentProfile.id}`, { method: "DELETE" });
            profiles = profiles.filter((p) => p.id !== currentProfile.id);
            renderProfileSelect();
            if (profiles.length) selectProfile(profiles[0].id);
            toast(t('settings.profileDeleted'));
        } catch (e) {
            toast(e.message, "error");
        } finally {
            if (btnDelete) btnDelete.disabled = false;
        }
    }

    // ─── Event listeners ───
    profileSelect.addEventListener("change", async () => {
        if (isDirty) {
            const ok = await openConfirm(t('settings.confirmUnsavedTitle'), t('settings.confirmUnsavedMessage'), "warning");
            if (!ok) {
                profileSelect.value = currentProfile.id;
                return;
            }
        }
        selectProfile(profileSelect.value);
    });

    btnNew.addEventListener("click", async () => {
        const name = await openModal(t('settings.profileNewModal'), `Profile ${profiles.length + 1}`);
        if (name) createProfile(name);
    });

    btnRename.addEventListener("click", async () => {
        if (!currentProfile) return;
        const name = await openModal(t('settings.profileRenameModal'), currentProfile.name);
        if (!name || name === currentProfile.name) return;
        btnRename.disabled = true;
        try {
            await api(`/profiles/${currentProfile.id}`, {
                method: "PUT",
                body: JSON.stringify({ name }),
            });
            currentProfile.name = name;
            const idx = profiles.findIndex((p) => p.id === currentProfile.id);
            if (idx >= 0) profiles[idx].name = name;
            renderProfileSelect();
            profileSelect.value = currentProfile.id;
            toast(t('settings.profileRenamed'));
        } catch (e) {
            toast(e.message, "error");
        } finally {
            btnRename.disabled = false;
        }
    });

    btnDelete.addEventListener("click", deleteProfile);

    btnSetDefault.addEventListener("click", async () => {
        if (!currentProfile) return;
        btnSetDefault.disabled = true;
        try {
            await api(`/profiles/${currentProfile.id}/default`, { method: "POST" });
            profiles.forEach((p) => (p.is_default = p.id === currentProfile.id));
            renderProfileSelect();
            profileSelect.value = currentProfile.id;
            toast(t('settings.profileDefaultSet'));
        } catch (e) {
            toast(e.message, "error");
        } finally {
            btnSetDefault.disabled = false;
        }
    });

    btnSave.addEventListener("click", saveProfile);
    btnDiscard.addEventListener("click", () => {
        selectProfile(currentProfile.id);
        setDirty(false);
    });

    // ─── Export / Import ───
    btnExport.addEventListener("click", () => {
        if (!currentProfile) return;
        window.location.href = `${API}/profiles/${currentProfile.id}/export`;
    });

    btnImport.addEventListener("click", () => importInput.click());
    importInput.addEventListener("change", async (e) => {
        const file = e.target.files[0];
        if (!file) return;
        if (btnImport) btnImport.disabled = true;
        try {
            const formData = new FormData();
            formData.append("file", file);
            const res = await fetch(`${API}/profiles/import`, {
                method: "POST",
                headers: { "X-CSRF-Token": getCsrfToken() },
                body: formData,
            });
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                throw new Error(err.detail || t('settings.importFailed'));
            }
            const p = await res.json();
            profiles.push(p);
            renderProfileSelect();
            selectProfile(p.id);
            toast(t('settings.importSuccess', { name: p.name }));
        } catch (e) {
            toast(e.message, "error");
        } finally {
            if (btnImport) btnImport.disabled = false;
        }
        importInput.value = "";
    });

    btnReset.addEventListener("click", async () => {
        if (!currentProfile) return;
        const ok = await openConfirm(t('settings.confirmResetTitle'), t('settings.confirmResetMessage'), "warning");
        if (!ok) return;
        if (btnReset) btnReset.disabled = true;
        try {
            const res = await api(`/profiles/${currentProfile.id}/reset`, {
                method: "POST",
            });
            const updated = await res.json();
            const idx = profiles.findIndex((p) => p.id === currentProfile.id);
            if (idx >= 0) profiles[idx] = updated;
            selectProfile(updated.id);
            setDirty(false);
            toast(t('settings.profileResetDone'));
        } catch (e) {
            toast(e.message, "error");
        } finally {
            if (btnReset) btnReset.disabled = false;
        }
    });

    // ─── Subscription & Usage ───
    async function loadUsage() {
        const planBadge = document.getElementById("planBadge");
        const planName = document.getElementById("planName");
        const usageText = document.getElementById("usageText");
        const usageBar = document.getElementById("usageBar");
        const btnUpgrade = document.getElementById("btnUpgrade");
        const btnManageBilling = document.getElementById("btnManageBilling");
        const btnViewPricing = document.getElementById("btnViewPricing");

        if (!planName) return;

        try {
            const res = await fetch("/api/usage");
            if (!res.ok) return;
            const data = await res.json();

            planName.textContent = data.plan.charAt(0).toUpperCase() + data.plan.slice(1);

            if (data.plan === "enterprise") {
                usageText.textContent = t('settings.usageUnlimited');
                usageBar.style.width = "0%";
            } else {
                usageText.textContent = t('settings.usageRemaining', { remaining: data.remaining, limit: data.limit });
                const pct = data.limit > 0 ? Math.min((data.used / data.limit) * 100, 100) : 0;
                usageBar.style.width = (100 - pct) + "%";
                if (data.remaining <= Math.ceil(data.limit * 0.1)) usageBar.style.background = "var(--color-danger)";
                else if (data.remaining <= Math.ceil(data.limit * 0.3)) usageBar.style.background = "var(--color-warning)";
            }

            // Show upgrade button for free users
            if (data.plan === "free") {
                if (btnUpgrade) btnUpgrade.classList.remove("d-none");
                if (btnViewPricing) btnViewPricing.classList.remove("d-none");
            } else if (data.plan === "pro" || data.plan === "enterprise") {
                if (btnManageBilling) btnManageBilling.classList.remove("d-none");
                if (btnViewPricing) btnViewPricing.classList.add("d-none");
            }

            // Update profile limit display
            const maxProfiles = data.plan === "enterprise" ? 50 : (data.plan === "pro" ? 5 : 1);
            btnNew.disabled = profiles.length >= maxProfiles;
            if (profiles.length >= maxProfiles) btnNew.title = t('settings.profileMaxReached', { count: maxProfiles });
        } catch (e) {
            usageText.textContent = t('settings.usageLoadFailed');
        }
    }

    // Wire upgrade button
    const btnUpgradeEl = document.getElementById("btnUpgrade");
    if (btnUpgradeEl) {
        btnUpgradeEl.addEventListener("click", async () => {
            btnUpgradeEl.disabled = true;
            btnUpgradeEl.textContent = t('common.redirecting');
            try {
                const res = await fetch("/api/checkout-session", { method: "POST" });
                if (!res.ok) {
                    const err = await res.json().catch(() => ({}));
                    throw new Error(err.detail || t('settings.checkoutFailed'));
                }
                const data = await res.json();
                if (!data.url || !data.url.startsWith('https://')) {
                    throw new Error(t('settings.invalidRedirectUrl'));
                }
                window.location.href = data.url;
            } catch (e) {
                toast(e.message, "error");
                btnUpgradeEl.disabled = false;
                btnUpgradeEl.textContent = '';
                const icon = document.createElement('i');
                icon.className = 'fas fa-arrow-up';
                btnUpgradeEl.appendChild(icon);
                btnUpgradeEl.appendChild(document.createTextNode(' ' + t('settings.upgradePlan')));
            }
        });
    }

    // Wire manage billing button
    const btnManageBillingEl = document.getElementById("btnManageBilling");
    if (btnManageBillingEl) {
        btnManageBillingEl.addEventListener("click", async () => {
            btnManageBillingEl.disabled = true;
            try {
                const res = await fetch("/api/customer-portal", { method: "POST" });
                if (!res.ok) {
                    const err = await res.json().catch(() => ({}));
                    throw new Error(err.detail || t('settings.billingPortalFailed'));
                }
                const data = await res.json();
                if (!data.url || !data.url.startsWith('https://')) {
                    throw new Error(t('settings.invalidRedirectUrl'));
                }
                window.location.href = data.url;
            } catch (e) {
                toast(e.message, "error");
                btnManageBillingEl.disabled = false;
            }
        });
    }

    // ─── Language change listener ───
    document.addEventListener('languageChanged', function () {
        renderPrefixes();
        loadUsage();
    });

    // ─── Init ───
    if (window.upgradeSelect) upgradeSelect(profileSelect);
    loadProfiles();
    loadUsage();
})();
