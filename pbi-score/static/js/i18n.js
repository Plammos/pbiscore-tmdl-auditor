/**
 * i18n.js — Client-side internationalization engine for PBI Score.
 * Reads `lang` cookie, loads JSON locale file, applies translations to [data-i18n] elements.
 */
(function () {
    "use strict";

    var SUPPORTED = ["en", "pt-BR", "es"];
    var DEFAULT_LANG = "en";
    var CACHE = {};

    function getCookie(name) {
        var match = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
        return match ? decodeURIComponent(match[1]) : null;
    }

    function setCookie(name, value) {
        document.cookie = name + "=" + encodeURIComponent(value) + "; path=/; max-age=31536000; SameSite=Lax";
    }

    function getCurrentLang() {
        var lang = getCookie("lang");
        return SUPPORTED.indexOf(lang) !== -1 ? lang : DEFAULT_LANG;
    }

    function loadLocale(lang, callback) {
        if (CACHE[lang]) { callback(CACHE[lang]); return; }
        var xhr = new XMLHttpRequest();
        xhr.open("GET", "/static/locales/" + lang + ".json?v=" + Date.now(), true);
        xhr.onload = function () {
            if (xhr.status === 200) {
                try {
                    CACHE[lang] = JSON.parse(xhr.responseText);
                } catch (e) {
                    CACHE[lang] = {};
                }
            } else {
                CACHE[lang] = {};
            }
            callback(CACHE[lang]);
        };
        xhr.onerror = function () { CACHE[lang] = {}; callback(CACHE[lang]); };
        xhr.send();
    }

    function applyTranslations(translations) {
        // Text content
        var els = document.querySelectorAll("[data-i18n]");
        for (var i = 0; i < els.length; i++) {
            var key = els[i].getAttribute("data-i18n");
            if (translations[key]) els[i].innerHTML = translations[key];
        }
        // Attributes: placeholder, aria-label, title
        var attrs = ["placeholder", "aria-label", "title"];
        for (var a = 0; a < attrs.length; a++) {
            var selector = "[data-i18n-" + attrs[a] + "]";
            var nodes = document.querySelectorAll(selector);
            for (var j = 0; j < nodes.length; j++) {
                var attrKey = nodes[j].getAttribute("data-i18n-" + attrs[a]);
                if (translations[attrKey]) nodes[j].setAttribute(attrs[a], translations[attrKey]);
            }
        }
        // Update html lang attribute
        document.documentElement.lang = getCurrentLang() === "pt-BR" ? "pt-BR" : getCurrentLang();
    }

    function updateSelector(lang) {
        var items = document.querySelectorAll(".lang-option");
        for (var i = 0; i < items.length; i++) {
            var isActive = items[i].getAttribute("data-lang") === lang;
            items[i].classList.toggle("active", isActive);
        }
    }

    // Translate a key from JS (for dynamic strings)
    function t(key, replacements) {
        var lang = getCurrentLang();
        var dict = CACHE[lang] || CACHE[DEFAULT_LANG] || {};
        var str = dict[key] || key;
        if (replacements) {
            Object.keys(replacements).forEach(function (k) {
                str = str.replace(new RegExp("\\{" + k + "\\}", "g"), replacements[k]);
            });
        }
        return str;
    }

    function setLanguage(lang) {
        if (SUPPORTED.indexOf(lang) === -1) return;
        setCookie("lang", lang);
        loadLocale(lang, function (translations) {
            applyTranslations(translations);
            updateSelector(lang);
            document.dispatchEvent(new CustomEvent("languageChanged", { detail: { lang: lang } }));
        });
    }

    // Expose globally
    window.t = t;
    window.setLanguage = setLanguage;
    window.getCurrentLang = getCurrentLang;

    // Auto-init on DOM ready
    document.addEventListener("DOMContentLoaded", function () {
        var lang = getCurrentLang();
        // Always load locale (including EN) so t() works for JS-rendered content
        loadLocale(lang, function (translations) {
            if (lang !== DEFAULT_LANG) {
                applyTranslations(translations);
            }
            updateSelector(lang);
            // Notify scripts that translations are ready (for dynamic JS content)
            document.dispatchEvent(new CustomEvent("languageChanged", { detail: { lang: lang } }));
        });
    });
})();
