/**
 * Forum Post Detail — PBI Score Community
 * Handles comments, voting, accept answer, admin actions.
 */
(function () {
    'use strict';

    var postId = (document.getElementById('post_id') || {}).value || '';
    var postCategory = (document.getElementById('post_category') || {}).value || '';
    var postAuthorId = (document.getElementById('post_author_id') || {}).value || '';
    var currentUserId = (document.getElementById('current_user_id') || {}).value || '';
    var isAdmin = (document.getElementById('is_admin') || {}).value === 'true';

    function getCsrfToken() {
        var el = document.getElementById('csrf_token');
        return el ? el.value : '';
    }

    function apiCall(url, method, body) {
        return fetch(url, {
            method: method || 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRF-Token': getCsrfToken()
            },
            body: body ? JSON.stringify(body) : undefined
        }).then(function (r) {
            if (r.status === 401) { window.location.href = '/auth/login'; return null; }
            if (!r.ok) return r.json().then(function (d) { throw new Error(d.detail || 'Error'); });
            return r.json();
        });
    }

    // ── Post Voting ──
    var voteUpBtn = document.getElementById('postVoteUp');
    var voteDownBtn = document.getElementById('postVoteDown');
    var voteScoreEl = document.getElementById('postVoteScore');

    function handlePostVote(value) {
        apiCall('/api/forum/posts/' + postId + '/vote', 'POST', { value: value })
            .then(function (data) {
                if (!data) return;
                if (voteScoreEl) voteScoreEl.textContent = data.vote_score;
                if (voteUpBtn) voteUpBtn.classList.toggle('voted-up', value === 1);
                if (voteDownBtn) voteDownBtn.classList.toggle('voted-down', value === -1);
            })
            .catch(function (err) { alert(err.message); });
    }

    if (voteUpBtn) {
        voteUpBtn.addEventListener('click', function () {
            var value = this.classList.contains('voted-up') ? 0 : 1;
            handlePostVote(value);
        });
    }
    if (voteDownBtn) {
        voteDownBtn.addEventListener('click', function () {
            var value = this.classList.contains('voted-down') ? 0 : -1;
            handlePostVote(value);
        });
    }

    // ── Comment Voting ──
    document.querySelectorAll('.comment-vote-up, .comment-vote-down').forEach(function (btn) {
        btn.addEventListener('click', function () {
            var commentId = this.getAttribute('data-comment-id');
            var currentValue = parseInt(this.getAttribute('data-value'));
            var isVoted = this.classList.contains('voted-up') || this.classList.contains('voted-down');
            var value = isVoted ? 0 : currentValue;

            apiCall('/api/forum/comments/' + commentId + '/vote', 'POST', { value: value })
                .then(function (data) {
                    if (!data) return;
                    var scoreEl = document.querySelector('.comment-vote-score[data-comment-id="' + commentId + '"]');
                    if (scoreEl) scoreEl.textContent = data.vote_score;

                    var upBtn = document.querySelector('.comment-vote-up[data-comment-id="' + commentId + '"]');
                    var downBtn = document.querySelector('.comment-vote-down[data-comment-id="' + commentId + '"]');
                    if (upBtn) upBtn.classList.toggle('voted-up', value === 1);
                    if (downBtn) downBtn.classList.toggle('voted-down', value === -1);
                })
                .catch(function () {});
        });
    });

    // ── Accept Answer ──
    document.querySelectorAll('.accept-btn').forEach(function (btn) {
        btn.addEventListener('click', function () {
            var commentId = this.getAttribute('data-comment-id');
            apiCall('/api/forum/comments/' + commentId + '/accept', 'POST')
                .then(function (data) {
                    if (!data) return;
                    // Reload to reflect changes
                    window.location.reload();
                })
                .catch(function (err) { alert(err.message); });
        });
    });

    // ── Reply to Comment ──
    var replyToIdEl = document.getElementById('replyToId');
    var replyIndicator = document.getElementById('replyIndicator');
    var replyToAuthor = document.getElementById('replyToAuthor');
    var cancelReplyBtn = document.getElementById('cancelReply');
    var commentBody = document.getElementById('commentBody');

    document.querySelectorAll('.reply-btn').forEach(function (btn) {
        btn.addEventListener('click', function () {
            var commentId = this.getAttribute('data-comment-id');
            var thread = this.closest('.comment-thread');
            var authorEl = thread ? thread.querySelector('.comment__author') : null;
            var authorName = authorEl ? authorEl.textContent : 'comment';

            if (replyToIdEl) replyToIdEl.value = commentId;
            if (replyIndicator) replyIndicator.classList.add('active');
            if (replyToAuthor) replyToAuthor.textContent = authorName;
            if (commentBody) {
                commentBody.focus();
                commentBody.scrollIntoView({ behavior: 'smooth', block: 'center' });
            }
        });
    });

    if (cancelReplyBtn) {
        cancelReplyBtn.addEventListener('click', function () {
            if (replyToIdEl) replyToIdEl.value = '';
            if (replyIndicator) replyIndicator.classList.remove('active');
        });
    }

    // ── Submit Comment ──
    var submitCommentBtn = document.getElementById('submitComment');
    if (submitCommentBtn) {
        submitCommentBtn.addEventListener('click', function () {
            var body = commentBody ? commentBody.value.trim() : '';
            if (!body) return;

            var honeypot = document.getElementById('commentHoneypot');
            var parentId = replyToIdEl ? replyToIdEl.value : null;

            var payload = {
                body: body,
                website: honeypot ? honeypot.value : ''
            };
            if (parentId) payload.parent_id = parentId;

            submitCommentBtn.disabled = true;
            submitCommentBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Posting...';

            apiCall('/api/forum/posts/' + postId + '/comments', 'POST', payload)
                .then(function (data) {
                    if (!data) return;
                    // Reload to show new comment with proper rendering
                    window.location.reload();
                })
                .catch(function (err) {
                    alert(err.message);
                    submitCommentBtn.disabled = false;
                    submitCommentBtn.innerHTML = '<i class="fas fa-paper-plane"></i> Post Comment';
                });
        });
    }

    // ── Admin Actions ──
    var btnPin = document.getElementById('btnPin');
    if (btnPin) {
        btnPin.addEventListener('click', function () {
            apiCall('/api/forum/posts/' + postId + '/pin', 'POST')
                .then(function () { window.location.reload(); })
                .catch(function (err) { alert(err.message); });
        });
    }

    var btnLock = document.getElementById('btnLock');
    if (btnLock) {
        btnLock.addEventListener('click', function () {
            apiCall('/api/forum/posts/' + postId + '/lock', 'POST')
                .then(function () { window.location.reload(); })
                .catch(function (err) { alert(err.message); });
        });
    }

    var btnDelete = document.getElementById('btnDelete');
    if (btnDelete) {
        btnDelete.addEventListener('click', function () {
            if (!confirm('Are you sure you want to delete this post?')) return;
            apiCall('/api/forum/posts/' + postId, 'DELETE')
                .then(function () { window.location.href = '/community'; })
                .catch(function (err) { alert(err.message); });
        });
    }
})();
