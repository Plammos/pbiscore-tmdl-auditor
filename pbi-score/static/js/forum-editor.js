/**
 * Forum Editor — PBI Score Community
 * Handles post creation/editing: Markdown preview, tag picker, image upload.
 */
(function () {
    'use strict';

    var isEditMode = !!document.getElementById('post_id');
    var existingTags = window._postTags || [];

    function getCsrfToken() {
        var el = document.getElementById('csrf_token');
        return el ? el.value : '';
    }

    // ── Tag Picker ──
    function loadTags() {
        fetch('/api/forum/tags')
            .then(function (r) { return r.json(); })
            .then(function (data) {
                var picker = document.getElementById('tagPicker');
                if (!picker || !data.tags) return;
                picker.innerHTML = data.tags.map(function (t) {
                    var selected = existingTags.indexOf(t.slug) !== -1 ? ' selected' : '';
                    return '<span class="tag-chip' + selected + '" data-slug="' + t.slug + '">' + t.name + '</span>';
                }).join('');

                picker.querySelectorAll('.tag-chip').forEach(function (chip) {
                    chip.addEventListener('click', function () {
                        var selected = picker.querySelectorAll('.tag-chip.selected');
                        if (!this.classList.contains('selected') && selected.length >= 5) return;
                        this.classList.toggle('selected');
                    });
                });
            })
            .catch(function () {});
    }

    function getSelectedTags() {
        var picker = document.getElementById('tagPicker');
        if (!picker) return [];
        return Array.from(picker.querySelectorAll('.tag-chip.selected')).map(function (c) {
            return c.getAttribute('data-slug');
        });
    }

    // ── Editor Tabs (Write / Preview) ──
    var bodyField = document.getElementById('postBody');
    var previewEl = document.getElementById('postPreview');

    document.querySelectorAll('.editor-tab').forEach(function (tab) {
        tab.addEventListener('click', function () {
            var mode = this.getAttribute('data-tab');
            document.querySelectorAll('.editor-tab').forEach(function (t) { t.classList.remove('active'); });
            this.classList.add('active');

            if (mode === 'preview') {
                if (bodyField) bodyField.style.display = 'none';
                if (previewEl) {
                    previewEl.classList.add('active');
                    // Simple client-side preview (basic Markdown)
                    previewEl.innerHTML = simpleMarkdownPreview(bodyField ? bodyField.value : '');
                }
            } else {
                if (bodyField) bodyField.style.display = '';
                if (previewEl) previewEl.classList.remove('active');
            }
        });
    });

    function simpleMarkdownPreview(raw) {
        if (!raw.trim()) return '<p style="color:var(--color-text-muted);">Nothing to preview</p>';
        // Basic markdown → HTML for live preview (server renders the real version)
        var html = raw
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/^### (.+)$/gm, '<h3>$1</h3>')
            .replace(/^## (.+)$/gm, '<h2>$1</h2>')
            .replace(/^# (.+)$/gm, '<h1>$1</h1>')
            .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
            .replace(/\*(.+?)\*/g, '<em>$1</em>')
            .replace(/`([^`]+)`/g, '<code>$1</code>')
            .replace(/\n/g, '<br>');
        return html;
    }

    // ── Image Upload ──
    var imageInput = document.getElementById('imageUpload');
    var imagePreview = document.getElementById('imagePreviewArea');

    if (imageInput) {
        imageInput.addEventListener('change', function () {
            var file = this.files[0];
            if (!file) return;
            uploadImage(file);
        });
    }

    function uploadImage(file) {
        var formData = new FormData();
        formData.append('file', file);

        if (imagePreview) {
            imagePreview.innerHTML = '<span style="font-size:0.8rem;color:var(--color-text-muted);"><i class="fas fa-spinner fa-spin"></i> Uploading...</span>';
        }

        fetch('/api/forum/images', {
            method: 'POST',
            headers: { 'X-CSRF-Token': getCsrfToken() },
            body: formData
        })
        .then(function (r) {
            if (!r.ok) return r.json().then(function (d) { throw new Error(d.detail || 'Upload failed'); });
            return r.json();
        })
        .then(function (data) {
            if (imagePreview) {
                imagePreview.innerHTML = '<img src="' + data.url + '" alt="Uploaded" style="max-width:200px;max-height:150px;border-radius:var(--radius-sm);border:1px solid var(--color-border);">';
            }
            // Insert markdown image at cursor
            if (bodyField) {
                var md = '\n![image](' + data.url + ')\n';
                var pos = bodyField.selectionStart;
                bodyField.value = bodyField.value.substring(0, pos) + md + bodyField.value.substring(pos);
                bodyField.focus();
            }
        })
        .catch(function (err) {
            if (imagePreview) {
                imagePreview.innerHTML = '<span style="font-size:0.8rem;color:var(--color-danger);">' + err.message + '</span>';
            }
        });
    }

    // ── Form Submit ──
    var form = document.getElementById('newPostForm') || document.getElementById('editPostForm');
    if (form) {
        form.addEventListener('submit', function (e) {
            e.preventDefault();

            var title = document.getElementById('postTitle').value.trim();
            var body = document.getElementById('postBody').value.trim();
            var honeypot = document.getElementById('honeypot');
            var tags = getSelectedTags();

            var payload = {
                title: title,
                body: body,
                tags: tags,
                website: honeypot ? honeypot.value : ''
            };

            if (!isEditMode) {
                var category = document.getElementById('postCategory');
                payload.category = category ? category.value : '';
            }

            var submitBtn = document.getElementById('submitPost') || document.getElementById('submitEdit');
            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Submitting...';
            }

            // Check if submitting article for review
            var reviewCheckbox = document.getElementById('submitForReview');
            var submitForReview = reviewCheckbox && reviewCheckbox.checked;

            var url, method;
            if (isEditMode) {
                var postId = document.getElementById('post_id').value;
                url = '/api/forum/posts/' + postId;
                method = 'PUT';
            } else {
                url = '/api/forum/posts';
                method = 'POST';
            }

            fetch(url, {
                method: method,
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRF-Token': getCsrfToken()
                },
                body: JSON.stringify(payload)
            })
            .then(function (r) {
                if (!r.ok) return r.json().then(function (d) { throw new Error(d.detail || 'Failed'); });
                return r.json();
            })
            .then(function (data) {
                if (submitForReview && isEditMode) {
                    // Submit for review via status change
                    return fetch('/api/forum/posts/' + data.post.id + '/status', {
                        method: 'POST',
                        headers: {
                            'Content-Type': 'application/json',
                            'X-CSRF-Token': getCsrfToken()
                        },
                        body: JSON.stringify({ status: 'pending_approval' })
                    }).then(function () { return data; });
                }
                return data;
            })
            .then(function (data) {
                var slug = data.post.slug || data.post.id;
                window.location.href = '/community/' + slug;
            })
            .catch(function (err) {
                alert(err.message);
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.innerHTML = isEditMode
                        ? '<i class="fas fa-save"></i> Save Changes'
                        : '<i class="fas fa-paper-plane"></i> Submit Post';
                }
            });
        });
    }

    // Init
    loadTags();
})();
