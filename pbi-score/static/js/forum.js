/**
 * Forum Home Page — PBI Score Community
 * Category index with announcements and top authors sidebar.
 */
(function () {
    'use strict';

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

    var CATEGORIES = [
        { key: 'questions', icon: 'fa-question-circle', title: 'Questions', desc: 'Ask questions about Power BI modeling, DAX, and audit best practices.' },
        { key: 'ideas', icon: 'fa-lightbulb', title: 'Ideas', desc: 'Suggest features and improvements for PBI Score.' },
        { key: 'bugs', icon: 'fa-bug', title: 'Bugs', desc: 'Report issues you\'ve found in PBI Score.' },
        { key: 'articles', icon: 'fa-newspaper', title: 'Best Practices', desc: 'Tutorials, guides, and knowledge sharing.' }
    ];

    function renderCategoryCards(counts) {
        var container = document.getElementById('categoryCards');
        if (!container) return;

        container.innerHTML = CATEGORIES.map(function (cat) {
            var count = counts[cat.key] || 0;
            return '<a href="/community/' + cat.key + '" class="category-card category-card--' + cat.key + '">' +
                '<div class="category-card__icon"><i class="fas ' + cat.icon + '" aria-hidden="true"></i></div>' +
                '<div class="category-card__body">' +
                    '<div class="category-card__title">' + escapeHtml(cat.title) + '</div>' +
                    '<p class="category-card__desc">' + escapeHtml(cat.desc) + '</p>' +
                '</div>' +
                '<div class="category-card__count">' +
                    '<span class="category-card__count-number">' + count + '</span>' +
                    '<span class="category-card__count-label">Posts</span>' +
                '</div>' +
            '</a>';
        }).join('');
    }

    function loadCategoryStats() {
        var container = document.getElementById('categoryCards');
        if (!container) return;

        // Skeleton
        container.innerHTML = '';
        for (var i = 0; i < 4; i++) {
            container.innerHTML += '<div class="category-card skeleton-card" aria-hidden="true"><div class="skeleton-block" style="width:48px;height:48px;border-radius:8px;"></div><div style="flex:1;"><div class="skeleton-block" style="width:40%;height:16px;margin-bottom:6px;border-radius:4px;"></div><div class="skeleton-block" style="width:70%;height:12px;border-radius:4px;"></div></div></div>';
        }

        fetch('/api/forum/categories/stats')
            .then(function (r) { return r.json(); })
            .then(function (data) {
                renderCategoryCards(data.categories || {});
            })
            .catch(function (err) {
                console.error('Failed to load category stats:', err);
                renderCategoryCards({});
            });
    }

    function loadAnnouncements() {
        var container = document.getElementById('announcementsList');
        var emptyEl = document.getElementById('announcementsEmpty');
        if (!container) return;

        fetch('/api/forum/announcements')
            .then(function (r) { return r.json(); })
            .then(function (data) {
                if (!data.announcements || data.announcements.length === 0) {
                    container.innerHTML = '';
                    if (emptyEl) emptyEl.style.display = '';
                    return;
                }
                if (emptyEl) emptyEl.style.display = 'none';
                container.innerHTML = data.announcements.map(function (a) {
                    return '<li>' +
                        '<a href="/community/' + escapeAttr(a.slug) + '">' + escapeHtml(a.title) + '</a>' +
                        '<div class="sidebar-announcement-date">' + timeAgo(a.created_at) + '</div>' +
                    '</li>';
                }).join('');
            })
            .catch(function () {});
    }

    function loadTopAuthors() {
        var container = document.getElementById('topAuthorsList');
        var emptyEl = document.getElementById('topAuthorsEmpty');
        if (!container) return;

        fetch('/api/forum/authors/top')
            .then(function (r) { return r.json(); })
            .then(function (data) {
                if (!data.authors || data.authors.length === 0) {
                    container.innerHTML = '';
                    if (emptyEl) emptyEl.style.display = '';
                    return;
                }
                if (emptyEl) emptyEl.style.display = 'none';
                container.innerHTML = data.authors.map(function (a) {
                    return '<div class="sidebar-author">' +
                        '<span class="avatar-circle avatar-circle--xs" style="background:' + escapeAttr(a.avatar_color) + ';" aria-hidden="true">' + escapeHtml(a.initials) + '</span>' +
                        '<div class="sidebar-author__info">' +
                            '<span class="sidebar-author__name">' + escapeHtml(a.display_name) + '</span>' +
                        '</div>' +
                        '<span class="sidebar-author__votes">' + (a.total_votes || 0) + '</span>' +
                    '</div>';
                }).join('');
            })
            .catch(function () {});
    }

    // Search handler
    function initSearch() {
        var searchInput = document.getElementById('forumSearch');
        var searchScope = document.getElementById('searchScope');
        if (!searchInput) return;

        searchInput.addEventListener('keydown', function (e) {
            if (e.key !== 'Enter') return;
            var q = this.value.trim();
            if (!q) return;

            var scope = searchScope ? searchScope.value : 'all';
            if (scope && scope !== 'all') {
                window.location.href = '/community/' + encodeURIComponent(scope) + '?q=' + encodeURIComponent(q);
            } else {
                // Search across all — go to questions by default with search
                window.location.href = '/community/questions?q=' + encodeURIComponent(q);
            }
        });
    }

    // Init
    function init() {
        loadCategoryStats();
        loadAnnouncements();
        loadTopAuthors();
        initSearch();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
