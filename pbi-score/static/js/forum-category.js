/**
 * Forum Category Page — PBI Score Community
 * Tabular post listing for a single category with sorting and pagination.
 */
(function () {
    'use strict';

    var category = '';
    var currentSort = 'newest';
    var currentPage = 1;

    function getCsrfToken() {
        var el = document.getElementById('csrf_token');
        return el ? el.value : '';
    }

    function escapeHtml(str) {
        var div = document.createElement('div');
        div.textContent = str;
        return div.innerHTML;
    }

    function escapeAttr(str) {
        return str.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/'/g, '&#39;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    function timeAgo(dateStr) {
        if (!dateStr) return '';
        var date = new Date(dateStr);
        var now = new Date();
        var diff = Math.floor((now - date) / 1000);
        if (diff < 60) return 'just now';
        if (diff < 3600) return Math.floor(diff / 60) + 'm ago';
        if (diff < 86400) return Math.floor(diff / 3600) + 'h ago';
        if (diff < 604800) return Math.floor(diff / 86400) + 'd ago';
        return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
    }

    function renderTableRow(post) {
        var indicators = '';
        if (post.pinned) {
            indicators += '<span class="forum-pinned-icon" title="Pinned"><i class="fas fa-thumbtack" aria-hidden="true"></i></span> ';
        }
        if (post.has_accepted_answer) {
            indicators += '<span class="forum-solved-icon" title="Solved"><i class="fas fa-check-circle" aria-hidden="true"></i></span> ';
        }

        var initials = escapeHtml(post.author_initials || '??');
        var displayName = escapeHtml(post.author_display_name || 'Anonymous');
        var avatarColor = escapeAttr(post.author_avatar_color || '#6B7280');
        var slug = escapeAttr(post.slug || '');
        var title = escapeHtml(post.title || '');
        var activity = post.last_activity_at ? 'Last post ' + timeAgo(post.last_activity_at) : timeAgo(post.created_at);

        var pinnedClass = post.pinned ? ' forum-table__row--pinned' : '';

        return '<tr class="forum-table__row' + pinnedClass + '" role="row">' +
            '<td class="forum-table__td--subject">' +
                '<div class="forum-table__subject-inner">' +
                    '<span class="avatar-circle avatar-circle--sm" style="background:' + avatarColor + ';" aria-hidden="true">' + initials + '</span>' +
                    '<div class="forum-table__subject-text">' +
                        '<a href="/community/' + slug + '" class="forum-table__title">' + indicators + title + '</a>' +
                        '<span class="forum-table__author">by ' + displayName + ' &middot; ' + timeAgo(post.created_at) + '</span>' +
                    '</div>' +
                '</div>' +
            '</td>' +
            '<td class="forum-table__td--replies">' + (post.comment_count || 0) + '</td>' +
            '<td class="forum-table__td--views">' + (post.view_count || 0) + '</td>' +
            '<td class="forum-table__td--activity">' + activity + '</td>' +
        '</tr>';
    }

    function renderPagination(data) {
        var container = document.getElementById('pagination');
        if (!container || data.pages <= 1) {
            if (container) container.innerHTML = '';
            return;
        }

        var html = '';
        if (data.page > 1) {
            html += '<a href="#" data-page="' + (data.page - 1) + '" aria-label="Previous page">&laquo;</a>';
        }

        var start = Math.max(1, data.page - 2);
        var end = Math.min(data.pages, data.page + 2);

        if (start > 1) {
            html += '<a href="#" data-page="1">1</a>';
            if (start > 2) html += '<span class="pagination-dots">&hellip;</span>';
        }

        for (var i = start; i <= end; i++) {
            if (i === data.page) {
                html += '<span class="active">' + i + '</span>';
            } else {
                html += '<a href="#" data-page="' + i + '">' + i + '</a>';
            }
        }

        if (end < data.pages) {
            if (end < data.pages - 1) html += '<span class="pagination-dots">&hellip;</span>';
            html += '<a href="#" data-page="' + data.pages + '">' + data.pages + '</a>';
        }

        if (data.page < data.pages) {
            html += '<a href="#" data-page="' + (data.page + 1) + '" aria-label="Next page">&raquo;</a>';
        }

        container.innerHTML = html;

        container.querySelectorAll('a[data-page]').forEach(function (a) {
            a.addEventListener('click', function (e) {
                e.preventDefault();
                currentPage = parseInt(this.getAttribute('data-page'), 10);
                loadPosts();
                window.scrollTo({ top: 0, behavior: 'smooth' });
            });
        });
    }

    function loadPosts() {
        var tbody = document.getElementById('postsTableBody');
        var empty = document.getElementById('postsEmpty');
        var tableWrap = document.querySelector('.forum-table-wrap');
        if (!tbody) return;

        var url = '/api/forum/posts?category=' + encodeURIComponent(category) +
                  '&sort=' + encodeURIComponent(currentSort) +
                  '&page=' + currentPage;

        // Show skeleton
        tbody.innerHTML = '';
        for (var s = 0; s < 5; s++) {
            tbody.innerHTML += '<tr class="skeleton-row"><td colspan="4"><div class="skeleton-block" style="height:48px;border-radius:6px;margin:4px 0;"></div></td></tr>';
        }

        fetch(url, { credentials: 'same-origin' })
            .then(function (r) { return r.json(); })
            .then(function (data) {
                tbody.innerHTML = '';

                if (!data.posts || data.posts.length === 0) {
                    if (tableWrap) tableWrap.style.display = 'none';
                    if (empty) { empty.classList.remove('forum-hidden'); empty.style.display = ''; }
                    renderPagination({ page: 1, pages: 1 });
                    return;
                }

                if (tableWrap) tableWrap.style.display = '';
                if (empty) empty.classList.add('forum-hidden');

                data.posts.forEach(function (post) {
                    tbody.innerHTML += renderTableRow(post);
                });

                renderPagination(data);

                // Announce to screen readers
                var live = document.getElementById('postsLive');
                if (live) live.textContent = 'Showing ' + data.posts.length + ' of ' + data.total + ' posts';
            })
            .catch(function (err) {
                console.error('Failed to load posts:', err);
                tbody.innerHTML = '<tr><td colspan="4" style="text-align:center;padding:2rem;color:var(--color-text-muted);">Failed to load posts.</td></tr>';
            });
    }

    // Init
    function init() {
        var catEl = document.getElementById('category');
        category = catEl ? catEl.value : '';
        if (!category) return;

        // Sort handler
        var sortEl = document.getElementById('forumSort');
        if (sortEl) {
            sortEl.addEventListener('change', function () {
                currentSort = this.value;
                currentPage = 1;
                loadPosts();
            });
        }

        loadPosts();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
