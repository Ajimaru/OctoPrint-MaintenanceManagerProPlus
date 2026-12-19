/**
 * Formatted notes of tasks and done tasks: the Quill editor and the read-only display.
 * The helpers without an editor are pure, so they also run under Node for the tests;
 * exported as `MaintenanceManagerProPlusNotes` in the browser and as a CommonJS module.
 *
 * Author: Ajimaru
 * License: AGPLv3
 */
(function (root) {
    "use strict";

    var TOOLBAR = [
        ["bold", "italic", "underline"],
        [{color: []}, {background: []}],
        [{list: "ordered"}, {list: "bullet"}],
        ["link"]
    ];

    /**
     * A link without a scheme points to another site; the browser would otherwise
     * resolve it against the OctoPrint page.
     */
    function normalizeLinkUrl(url) {
        if (url === null || url === undefined) {
            return url;
        }
        var trimmed = String(url).trim();
        if (
            trimmed === "" ||
            /^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(trimmed) ||
            /^\/\//.test(trimmed) ||
            trimmed.charAt(0) === "#" ||
            trimmed.charAt(0) === "/"
        ) {
            return trimmed;
        }
        return "https://" + trimmed;
    }

    /** The stored editor document, or null if there is none or it is not valid. */
    function parseDelta(delta) {
        if (!delta) {
            return null;
        }
        var parsed = delta;
        if (typeof delta === "string") {
            try {
                parsed = JSON.parse(delta);
            } catch (e) {
                return null;
            }
        }
        return parsed && Array.isArray(parsed.ops) ? parsed : null;
    }

    /** Link addresses of a stored document, normalized: loading it skips the editor's check. */
    function repairDeltaLinks(delta) {
        if (!delta || !Array.isArray(delta.ops)) {
            return delta;
        }
        delta.ops.forEach(function (op) {
            if (op && op.attributes && typeof op.attributes.link === "string") {
                op.attributes.link = normalizeLinkUrl(op.attributes.link);
            }
        });
        return delta;
    }

    /**
     * Escape text for use in HTML.
     *
     * @param {string} text - Text.
     * @returns {string} Escaped text.
     */
    function escapeHtml(text) {
        return String(text)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    /**
     * HTML to show for a note: the sanitized HTML from the server, or the plain text of
     * notes written before formatting existed.
     */
    function displayHtml(text, html) {
        if (html) {
            return html;
        }
        if (!text) {
            return "";
        }
        return escapeHtml(text).replace(/\r?\n/g, "<br>");
    }

    /**
     * Creates the editor in an element. Each plugin with Quill ships its own build under
     * the same global, so the link check is patched on this editor's own registry.
     *
     * @param {Function} Quill - The Quill constructor.
     * @param {Element} element - Element to turn into the editor.
     * @param {Element} [bounds] - Element the link popup stays within.
     */
    function createEditor(Quill, element, bounds) {
        var editor = new Quill(element, {
            bounds: bounds || element,
            modules: {toolbar: TOOLBAR},
            theme: "snow"
        });
        var link = editor.scroll.query("link");
        if (link && !link.__mmppPatched) {
            var sanitize = link.sanitize;
            /**
             * Normalize a link URL, then run the original sanitizer on it.
             *
             * @param {string} url - Entered URL.
             * @returns {string} Sanitized URL.
             */
            link.sanitize = function (url) {
                // The original still runs, so javascript: and data: stay blocked.
                return sanitize.call(this, normalizeLinkUrl(url));
            };
            link.__mmppPatched = true;
        }
        return editor;
    }

    /** Puts a stored note into the editor; notes without a document load as text. */
    function load(editor, text, delta) {
        var parsed = repairDeltaLinks(parseDelta(delta));
        if (parsed) {
            editor.setContents(parsed, "api");
        } else {
            editor.setText(text || "", "api");
        }
        editor.history.clear();
    }

    /** The note of the editor as plain text, document (JSON) and HTML; empty if blank. */
    function read(editor) {
        var text = editor.getText().trim();
        if (!text) {
            return {text: "", delta: "", html: ""};
        }
        return {
            text: text,
            delta: JSON.stringify(editor.getContents()),
            // Real <ul>/<ol>, so lists show right without the editor's stylesheet.
            html: editor.getSemanticHTML()
        };
    }

    var api = {
        TOOLBAR: TOOLBAR,
        normalizeLinkUrl: normalizeLinkUrl,
        parseDelta: parseDelta,
        repairDeltaLinks: repairDeltaLinks,
        escapeHtml: escapeHtml,
        displayHtml: displayHtml,
        createEditor: createEditor,
        load: load,
        read: read
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    if (root) {
        root.MaintenanceManagerProPlusNotes = api;
    }
})(typeof window !== "undefined" ? window : null);
