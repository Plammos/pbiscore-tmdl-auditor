/**
 * custom-select.js — Styled dropdown replacement for native <select>.
 * Wraps a native <select> in a custom UI while keeping it in sync.
 * Usage: upgradeSelect(document.getElementById("mySelect"))
 */
(function () {
    "use strict";

    function upgradeSelect(select) {
        if (!select || select.dataset.csUpgraded) return;
        select.dataset.csUpgraded = "true";
        select.style.display = "none";
        select.tabIndex = -1;

        // ── Build DOM ──
        var wrapper = document.createElement("div");
        wrapper.className = "cs-wrap";

        select.parentNode.insertBefore(wrapper, select);
        wrapper.appendChild(select);

        var trigger = document.createElement("button");
        trigger.type = "button";
        trigger.className = "cs-trigger";
        trigger.setAttribute("aria-haspopup", "listbox");
        trigger.setAttribute("aria-expanded", "false");
        trigger.innerHTML =
            '<span class="cs-label"></span>' +
            '<svg class="cs-arrow" width="10" height="10" viewBox="0 0 10 10" fill="none">' +
            '<path d="M2.5 4L5 6.5L7.5 4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>' +
            '</svg>';
        wrapper.appendChild(trigger);

        var panel = document.createElement("div");
        panel.className = "cs-panel";
        panel.setAttribute("role", "listbox");
        var panelId = 'cs-panel-' + Math.random().toString(36).substr(2, 9);
        panel.id = panelId;
        trigger.setAttribute("aria-controls", panelId);
        wrapper.appendChild(panel);

        var label = trigger.querySelector(".cs-label");
        var isOpen = false;
        var focusIdx = -1;

        // ── Sync from native select ──
        function rebuild() {
            panel.textContent = "";
            var opts = select.options;
            for (var i = 0; i < opts.length; i++) {
                var item = document.createElement("div");
                item.className = "cs-item" + (i === select.selectedIndex ? " cs-selected" : "");
                item.id = panelId + '-item-' + i;
                item.textContent = opts[i].textContent;
                item.dataset.idx = i;
                item.setAttribute("role", "option");
                item.setAttribute("aria-selected", i === select.selectedIndex ? "true" : "false");
                panel.appendChild(item);
            }
            syncLabel();
        }

        function syncLabel() {
            var opt = select.options[select.selectedIndex];
            label.textContent = opt ? opt.textContent : "";
        }

        // ── Open / Close ──
        function open() {
            if (isOpen) return;
            isOpen = true;
            wrapper.classList.add("cs-open");
            trigger.setAttribute("aria-expanded", "true");
            focusIdx = select.selectedIndex;
            highlightItem(focusIdx);
            var sel = panel.querySelector(".cs-selected");
            if (sel) sel.scrollIntoView({ block: "nearest" });
        }

        function close() {
            if (!isOpen) return;
            isOpen = false;
            wrapper.classList.remove("cs-open");
            trigger.setAttribute("aria-expanded", "false");
            focusIdx = -1;
            clearHighlight();
        }

        function pick(idx) {
            if (idx < 0 || idx >= select.options.length) return;
            select.selectedIndex = idx;
            select.dispatchEvent(new Event("change", { bubbles: true }));
            panel.querySelectorAll(".cs-item").forEach(function (el, i) {
                el.classList.toggle("cs-selected", i === idx);
                el.setAttribute("aria-selected", i === idx ? "true" : "false");
            });
            syncLabel();
            close();
        }

        function highlightItem(idx) {
            panel.querySelectorAll(".cs-item").forEach(function (el, i) {
                el.classList.toggle("cs-focus", i === idx);
            });
            if (idx >= 0) {
                trigger.setAttribute("aria-activedescendant", panelId + '-item-' + idx);
            } else {
                trigger.removeAttribute("aria-activedescendant");
            }
        }

        function clearHighlight() {
            panel.querySelectorAll(".cs-focus").forEach(function (el) {
                el.classList.remove("cs-focus");
            });
            trigger.removeAttribute("aria-activedescendant");
        }

        // ── Events ──
        trigger.addEventListener("click", function (e) {
            e.stopPropagation();
            isOpen ? close() : open();
        });

        panel.addEventListener("click", function (e) {
            var item = e.target.closest(".cs-item");
            if (item) pick(parseInt(item.dataset.idx, 10));
        });

        document.addEventListener("click", function (e) {
            if (!wrapper.contains(e.target)) close();
        });

        trigger.addEventListener("keydown", function (e) {
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault();
                if (!isOpen) { open(); return; }
                var dir = e.key === "ArrowDown" ? 1 : -1;
                focusIdx = Math.max(0, Math.min(select.options.length - 1, focusIdx + dir));
                highlightItem(focusIdx);
                var focused = panel.children[focusIdx];
                if (focused) focused.scrollIntoView({ block: "nearest" });
            } else if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                if (isOpen && focusIdx >= 0) pick(focusIdx);
                else open();
            } else if (e.key === "Escape") {
                close();
            }
        });

        // ── Observe select mutations (external .innerHTML / .value changes) ──
        var observer = new MutationObserver(function () { rebuild(); });
        observer.observe(select, { childList: true, subtree: true });

        // Intercept programmatic .value set
        var proto = Object.getPrototypeOf(select);
        var desc = Object.getOwnPropertyDescriptor(proto, "value") ||
                   Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
        if (desc && desc.set) {
            Object.defineProperty(select, "value", {
                get: function () { return desc.get.call(select); },
                set: function (v) {
                    desc.set.call(select, v);
                    syncLabel();
                    panel.querySelectorAll(".cs-item").forEach(function (el, i) {
                        var isSel = i === select.selectedIndex;
                        el.classList.toggle("cs-selected", isSel);
                        el.setAttribute("aria-selected", isSel ? "true" : "false");
                    });
                },
                configurable: true
            });
        }

        rebuild();

        // Expose refresh for explicit sync (don't rely solely on MutationObserver)
        select._csRebuild = rebuild;
    }

    window.upgradeSelect = upgradeSelect;
})();
