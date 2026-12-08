/**
 * PBI Score — Upload Handler
 * Manages folder upload via webkitdirectory, drag & drop, and API submission.
 * Includes file validation: allowlist, blocklist, and per-file size guard.
 */
(function () {
    'use strict';

    // ── Validation Constants ──
    const ALLOWED_EXTENSIONS = new Set(['.tmdl', '.tmd', '.json', '.pbip', '.pbism', '.platform']);
    const BLOCKED_EXTENSIONS = new Set([
        '.pbix', '.xlsx', '.xls', '.csv', '.tsv',
        '.abf', '.parquet', '.pbit',
        '.bak', '.zip', '.rar', '.7z',
    ]);
    const MAX_FILE_SIZE = 5 * 1024 * 1024; // 5 MB per file

    // ── DOM References ──
    const uploadZone = document.getElementById('uploadZone');
    const fileInput = document.getElementById('fileInput');
    const fileInfo = document.getElementById('fileInfo');
    const fileCount = document.getElementById('fileCount');
    const auditBtn = document.getElementById('auditBtn');
    const processingOverlay = document.getElementById('processingOverlay');
    const progressBar = document.getElementById('progressBar');
    const errorToast = document.getElementById('errorToast');
    const uploadWarnings = document.getElementById('uploadWarnings');
    const warningContent = document.getElementById('warningContent');

    let selectedFiles = [];
    let rejectedFiles = [];
    let progressInterval = null;

    // ── Aria-live region for screen reader announcements ──
    const srAnnouncer = document.createElement('div');
    srAnnouncer.setAttribute('aria-live', 'polite');
    srAnnouncer.setAttribute('role', 'status');
    srAnnouncer.className = 'sr-only';
    srAnnouncer.style.cssText = 'position:absolute;left:-9999px;width:1px;height:1px;overflow:hidden;';
    document.body.appendChild(srAnnouncer);

    // ── File Classification ──
    function getExtension(filename) {
        const dot = filename.lastIndexOf('.');
        return dot !== -1 ? filename.slice(dot).toLowerCase() : '';
    }

    function classifyFile(file) {
        const ext = getExtension(file.name);

        if (BLOCKED_EXTENSIONS.has(ext)) {
            return { status: 'blocked_ext', reason: t('upload.warningBlockedExt', { ext: ext.slice(1) }) };
        }

        if (file.size > MAX_FILE_SIZE) {
            return { status: 'blocked_size', reason: t('upload.warningBlockedSize') };
        }

        if (ALLOWED_EXTENSIONS.has(ext)) {
            return { status: 'accept' };
        }

        // Unknown extension — skip silently (.DS_Store, .gitignore, etc.)
        return { status: 'skip' };
    }

    function resetState() {
        selectedFiles = [];
        rejectedFiles = [];
    }

    // ── Drag & Drop ──
    uploadZone.addEventListener('dragover', (e) => {
        e.preventDefault();
        e.stopPropagation();
        uploadZone.classList.add('drag-over');
    });

    uploadZone.addEventListener('dragleave', (e) => {
        e.preventDefault();
        e.stopPropagation();
        uploadZone.classList.remove('drag-over');
    });

    uploadZone.addEventListener('drop', (e) => {
        e.preventDefault();
        e.stopPropagation();
        uploadZone.classList.remove('drag-over');
        resetState();

        const items = e.dataTransfer.items;
        if (items) {
            const filePromises = [];
            for (const item of items) {
                if (item.kind === 'file') {
                    const entry = item.webkitGetAsEntry ? item.webkitGetAsEntry() : null;
                    if (entry && entry.isDirectory) {
                        filePromises.push(traverseDirectory(entry, ''));
                    } else {
                        const file = item.getAsFile();
                        if (file) processFile(file);
                    }
                }
            }
            Promise.all(filePromises).then(() => {
                updateFileInfo();
            });
        }
    });

    // ── Click to browse ──
    uploadZone.addEventListener('click', () => {
        fileInput.click();
    });

    uploadZone.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            fileInput.click();
        }
    });

    fileInput.addEventListener('change', () => {
        resetState();
        for (const file of fileInput.files) {
            processFile(file);
        }
        updateFileInfo();
    });

    // ── Process a single file through classification ──
    function processFile(file) {
        const result = classifyFile(file);
        if (result.status === 'accept') {
            selectedFiles.push(file);
        } else if (result.status === 'blocked_ext' || result.status === 'blocked_size') {
            rejectedFiles.push({ name: file.name, reason: result.reason });
        }
        // 'skip' → silently ignored
    }

    // ── Traverse directory recursively ──
    function traverseDirectory(entry, basePath) {
        return new Promise((resolve) => {
            if (entry.isFile) {
                entry.file((file) => {
                    const result = classifyFile(file);
                    if (result.status === 'accept') {
                        const relativePath = basePath ? basePath + '/' + file.name : file.name;
                        const newFile = new File([file], relativePath, { type: file.type });
                        selectedFiles.push(newFile);
                    } else if (result.status === 'blocked_ext' || result.status === 'blocked_size') {
                        rejectedFiles.push({ name: file.name, reason: result.reason });
                    }
                    resolve();
                });
            } else if (entry.isDirectory) {
                const reader = entry.createReader();
                reader.readEntries((entries) => {
                    const promises = entries.map(e =>
                        traverseDirectory(e, basePath ? basePath + '/' + entry.name : entry.name)
                    );
                    Promise.all(promises).then(resolve);
                });
            } else {
                resolve();
            }
        });
    }

    // ── Detect model name from file paths ──
    function detectModelName(files) {
        for (const f of files) {
            const path = f.webkitRelativePath || f.name;
            const smMatch = path.match(/([^\/\\]+)\.SemanticModel/i);
            if (smMatch) return smMatch[1];
        }
        for (const f of files) {
            const path = f.webkitRelativePath || f.name;
            if (path.endsWith('.pbip')) {
                const name = path.split(/[\/\\]/).pop().replace('.pbip', '');
                if (name) return name;
            }
        }
        for (const f of files) {
            if (f.webkitRelativePath) {
                const root = f.webkitRelativePath.split(/[\/\\]/)[0];
                if (root && !root.includes('.')) return root;
            }
        }
        return null;
    }

    // ── Update UI state ──
    function updateFileInfo() {
        const count = selectedFiles.length;
        if (count > 0) {
            fileCount.textContent = count !== 1
                ? t('upload.filesPlural', { count: count })
                : t('upload.filesSingular', { count: count });
            fileInfo.classList.add('visible');
            auditBtn.disabled = false;
            srAnnouncer.textContent = count + ' files selected';
            auditBtn.style.opacity = '1';
            auditBtn.style.cursor = 'pointer';
        } else {
            fileInfo.classList.remove('visible');
            auditBtn.disabled = true;
            auditBtn.style.opacity = '0.5';
            auditBtn.style.cursor = 'not-allowed';
        }

        // Show/hide warnings
        if (rejectedFiles.length > 0 && uploadWarnings) {
            const maxShow = 5;
            const shown = rejectedFiles.slice(0, maxShow);
            const remaining = rejectedFiles.length - maxShow;

            warningContent.textContent = '';

            const title = document.createElement('p');
            const strong = document.createElement('strong');
            strong.textContent = '\u26a0\ufe0f ' + t('upload.warningIgnoredFiles');
            title.appendChild(strong);
            warningContent.appendChild(title);

            const ul = document.createElement('ul');
            for (const r of shown) {
                const li = document.createElement('li');
                const code = document.createElement('code');
                code.textContent = r.name;
                li.appendChild(code);
                li.appendChild(document.createTextNode(' — ' + r.reason));
                ul.appendChild(li);
            }
            if (remaining > 0) {
                const li = document.createElement('li');
                li.textContent = remaining !== 1
                    ? t('upload.warningMoreFiles', { count: remaining })
                    : t('upload.warningMoreFile', { count: remaining });
                ul.appendChild(li);
            }
            warningContent.appendChild(ul);

            const hint = document.createElement('p');
            hint.style.cssText = 'margin-top:8px;font-size:0.8rem;opacity:0.8;';
            hint.textContent = t('upload.warningHint');
            warningContent.appendChild(hint);
            uploadWarnings.style.display = 'block';
        } else if (uploadWarnings) {
            uploadWarnings.style.display = 'none';
        }
    }

    function escapeHtml(str) {
        const div = document.createElement('div');
        div.textContent = str;
        return div.innerHTML;
    }

    // ── Submit Audit ──
    auditBtn.addEventListener('click', async () => {
        if (selectedFiles.length === 0) return;

        auditBtn.disabled = true;
        srAnnouncer.textContent = 'Processing audit...';

        // Pre-open window on direct user gesture to avoid popup blocker
        const reportWindow = window.open('', '_blank');
        if (reportWindow) {
            reportWindow.document.write(
                '<!DOCTYPE html><html><head><title>' + escapeHtml(t('upload.generatingReport')) + '</title>' +
                '<style>body{margin:0;display:flex;align-items:center;justify-content:center;' +
                'min-height:100vh;background:#0a0a0a;color:#e0e0e0;font-family:system-ui,sans-serif}' +
                '.loader{text-align:center}.spinner{width:48px;height:48px;border:4px solid #333;' +
                'border-top-color:#00e1c8;border-radius:50%;animation:spin .8s linear infinite;' +
                'margin:0 auto 16px}@keyframes spin{to{transform:rotate(360deg)}}</style></head>' +
                '<body><div class="loader"><div class="spinner"></div>' +
                '<p>' + escapeHtml(t('upload.generatingReport')) + '</p></div></body></html>'
            );
        }

        processingOverlay.classList.add('active');
        animateProgress();

        const formData = new FormData();
        const modelName = detectModelName(selectedFiles);
        if (modelName) {
            formData.append('model_name', modelName);
        }
        const selectedProfile = document.getElementById("profileDropdown")?.value;
        if (selectedProfile) {
            formData.append('profile_id', selectedProfile);
        }
        for (const file of selectedFiles) {
            const filename = file.webkitRelativePath || file.name;
            formData.append('files', file, filename);
        }

        let response;
        try {
            const csrfToken = document.getElementById('csrf_token')?.value;
            const headers = {};
            if (csrfToken) headers['X-CSRF-Token'] = csrfToken;
            response = await fetch('/api/audit/report', {
                method: 'POST',
                headers: headers,
                body: formData,
            });
        } catch (networkError) {
            if (reportWindow) reportWindow.close();
            clearInterval(progressInterval);
            processingOverlay.classList.remove('active');
            progressBar.style.width = '0%';
            auditBtn.disabled = false;
            srAnnouncer.textContent = 'Error: ' + t('upload.errorNetwork');
            showError(t('upload.errorNetwork'));
            return;
        }

        try {
            if (!response.ok) {
                let errorMsg;
                const data = await response.json().catch(() => ({}));
                if (response.status === 400) {
                    errorMsg = data.detail || t('upload.errorInvalidFiles');
                } else if (response.status === 402) {
                    errorMsg = data.detail || t('upload.errorAuditLimit');
                } else if (response.status === 429) {
                    errorMsg = t('upload.errorRateLimit');
                } else if (response.status >= 500) {
                    errorMsg = t('upload.errorServer');
                } else {
                    errorMsg = data.detail || t('upload.errorGeneric');
                }
                const error = new Error(errorMsg);
                error.statusCode = response.status;
                throw error;
            }

            const reportHtml = await response.text();

            clearInterval(progressInterval);
            progressBar.style.width = '100%';
            srAnnouncer.textContent = 'Audit complete. Report ready.';
            setTimeout(() => {
                if (reportWindow && !reportWindow.closed) {
                    reportWindow.document.open();
                    reportWindow.document.write(reportHtml);
                    reportWindow.document.close();
                } else {
                    // Fallback: download as file if popup was closed/blocked
                    const blob = new Blob([reportHtml], { type: 'text/html' });
                    const a = document.createElement('a');
                    a.href = URL.createObjectURL(blob);
                    a.download = 'pbi-score-report.html';
                    a.click();
                    URL.revokeObjectURL(a.href);
                }
                processingOverlay.classList.remove('active');
                progressBar.style.width = '0%';
                auditBtn.disabled = false;
            }, 500);

        } catch (err) {
            if (reportWindow) reportWindow.close();
            clearInterval(progressInterval);
            processingOverlay.classList.remove('active');
            progressBar.style.width = '0%';
            auditBtn.disabled = false;
            srAnnouncer.textContent = 'Error: ' + err.message;
            showError(err.message, err.statusCode);
        }
    });

    function animateProgress() {
        let width = 0;
        progressInterval = setInterval(() => {
            width += Math.random() * 15;
            if (width >= 85) {
                clearInterval(progressInterval);
                width = 85;
            }
            progressBar.style.width = width + '%';
        }, 300);
    }

    function showError(message, statusCode) {
        errorToast.textContent = '';
        errorToast.setAttribute('role', 'alert');
        errorToast.setAttribute('aria-live', 'assertive');
        errorToast.style.display = 'flex';
        errorToast.style.alignItems = 'center';
        errorToast.style.justifyContent = 'space-between';
        errorToast.style.gap = '12px';

        const msgSpan = document.createElement('span');
        msgSpan.textContent = '\u274c ' + message;
        errorToast.appendChild(msgSpan);

        const dismissBtn = document.createElement('button');
        dismissBtn.textContent = '\u2715';
        dismissBtn.style.cssText = 'background:none;border:none;color:inherit;font-size:1.1rem;cursor:pointer;padding:0 4px;opacity:0.8;flex-shrink:0;';
        dismissBtn.onclick = function () { errorToast.style.display = 'none'; };
        errorToast.appendChild(dismissBtn);

        // Don't auto-dismiss on critical errors (402 = audit limit reached)
        if (statusCode !== 402) {
            setTimeout(function () {
                errorToast.style.display = 'none';
            }, 8000);
        }
    }

    // ── Upgrade profile dropdown to custom select ──
    var profileDd = document.getElementById("profileDropdown");
    if (window.upgradeSelect && profileDd) upgradeSelect(profileDd);

    // ── Load profiles into selector ──
    (async function loadProfiles() {
        const dropdown = document.getElementById("profileDropdown");
        if (!dropdown) return;
        try {
            const res = await fetch('/api/settings/profiles');
            if (!res.ok) {
                dropdown.textContent = '';
                const fallback = document.createElement('option');
                fallback.value = '';
                fallback.textContent = t('common.default');
                dropdown.appendChild(fallback);
                return;
            }
            const profiles = await res.json();
            dropdown.textContent = '';
            if (!profiles.length) {
                dropdown.textContent = '';
                const def = document.createElement('option');
                def.value = '';
                def.textContent = t('common.default');
                dropdown.appendChild(def);
                return;
            }
            profiles.forEach(p => {
                const opt = document.createElement("option");
                opt.value = p.id;
                opt.textContent = p.name + (p.is_default ? " \u2605" : "");
                if (p.is_default) opt.selected = true;
                dropdown.appendChild(opt);
            });
            if (dropdown._csRebuild) dropdown._csRebuild();
        } catch {
            dropdown.textContent = '';
            const def = document.createElement('option');
            def.value = '';
            def.textContent = t('common.default');
            dropdown.appendChild(def);
            if (dropdown._csRebuild) dropdown._csRebuild();
        }
    })();

    // ── Re-render dynamic content on language change ──
    document.addEventListener('languageChanged', function() {
        updateFileInfo();
    });

})();
