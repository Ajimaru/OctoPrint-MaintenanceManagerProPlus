// Tests for the note helpers; run with `node --test tests/js/*.test.js`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const notes = require(
    path.join(
        __dirname,
        "../../octoprint_MaintenanceManagerProPlus/static/js/MaintenanceManagerProPlus-notes.js"
    )
);

// A minimal Quill: the calls the helpers make, recorded.
function fakeQuill() {
    const linkFormat = {
        sanitize(url) {
            return /^javascript:/.test(url) ? "about:blank" : url;
        }
    };
    function Quill(element, options) {
        this.element = element;
        this.options = options;
        this.calls = [];
        this.text = "\n";
        this.contents = {ops: [{insert: "\n"}]};
        this.html = "<p></p>";
        this.scroll = {query: (name) => (name === "link" ? linkFormat : null)};
        this.history = {clear: () => this.calls.push(["clear"])};
    }
    Quill.prototype.setContents = function (delta, source) {
        this.calls.push(["setContents", delta, source]);
    };
    Quill.prototype.setText = function (text, source) {
        this.calls.push(["setText", text, source]);
    };
    Quill.prototype.getText = function () {
        return this.text;
    };
    Quill.prototype.getContents = function () {
        return this.contents;
    };
    Quill.prototype.getSemanticHTML = function () {
        return this.html;
    };
    Quill.linkFormat = linkFormat;
    return Quill;
}

test("a link without a scheme goes to another site", () => {
    assert.equal(notes.normalizeLinkUrl(" web.de "), "https://web.de");
    assert.equal(notes.normalizeLinkUrl("https://web.de"), "https://web.de");
    assert.equal(notes.normalizeLinkUrl("mailto:a@b.c"), "mailto:a@b.c");
    assert.equal(notes.normalizeLinkUrl("//host/x"), "//host/x");
    assert.equal(notes.normalizeLinkUrl("#top"), "#top");
    assert.equal(notes.normalizeLinkUrl(""), "");
    assert.equal(notes.normalizeLinkUrl(null), null);
});

test("a stored document is parsed only when it is one", () => {
    const delta = {ops: [{insert: "x\n"}]};
    assert.deepEqual(notes.parseDelta(JSON.stringify(delta)), delta);
    assert.deepEqual(notes.parseDelta(delta), delta);
    assert.equal(notes.parseDelta(""), null);
    assert.equal(notes.parseDelta("{"), null);
    assert.equal(notes.parseDelta('{"ops": 1}'), null);
    assert.equal(notes.parseDelta(null), null);
});

test("links of a stored document are repaired", () => {
    const delta = {
        ops: [{insert: "guide", attributes: {link: "web.de", bold: true}}, {insert: "\n"}]
    };
    assert.equal(notes.repairDeltaLinks(delta).ops[0].attributes.link, "https://web.de");
    assert.equal(notes.repairDeltaLinks(null), null);
});

test("a note is shown as its HTML, older notes as escaped text", () => {
    assert.equal(
        notes.displayHtml("x", "<p><strong>x</strong></p>"),
        "<p><strong>x</strong></p>"
    );
    assert.equal(
        notes.displayHtml('<b>"a" & b</b>\nnext', ""),
        "&lt;b&gt;&quot;a&quot; &amp; b&lt;/b&gt;<br>next"
    );
    assert.equal(notes.displayHtml("", ""), "");
    assert.equal(notes.displayHtml(null, null), "");
});

test("the editor gets the toolbar and a link check that adds the scheme", () => {
    const Quill = fakeQuill();
    const element = {};
    const bounds = {};
    const editor = notes.createEditor(Quill, element, bounds);

    assert.equal(editor.element, element);
    assert.equal(editor.options.bounds, bounds);
    assert.equal(editor.options.theme, "snow");
    assert.deepEqual(editor.options.modules.toolbar, notes.TOOLBAR);
    assert.equal(Quill.linkFormat.sanitize("web.de"), "https://web.de");
    assert.equal(Quill.linkFormat.sanitize("javascript:x"), "about:blank");

    // A second editor does not wrap the check again.
    notes.createEditor(Quill, {});
    assert.equal(Quill.linkFormat.sanitize("web.de"), "https://web.de");
});

test("a stored note loads as its document, an older one as text", () => {
    const Quill = fakeQuill();
    const editor = notes.createEditor(Quill, {});

    notes.load(editor, "x", '{"ops":[{"insert":"x","attributes":{"link":"web.de"}}]}');
    assert.deepEqual(editor.calls[0], [
        "setContents",
        {ops: [{insert: "x", attributes: {link: "https://web.de"}}]},
        "api"
    ]);

    editor.calls = [];
    notes.load(editor, "plain", "");
    assert.deepEqual(editor.calls, [["setText", "plain", "api"], ["clear"]]);

    editor.calls = [];
    notes.load(editor, null, null);
    assert.deepEqual(editor.calls[0], ["setText", "", "api"]);
});

test("the editor note is read as text, document and HTML", () => {
    const Quill = fakeQuill();
    const editor = notes.createEditor(Quill, {});

    assert.deepEqual(notes.read(editor), {text: "", delta: "", html: ""});

    editor.text = " brass \n";
    editor.contents = {ops: [{insert: "brass\n"}]};
    editor.html = "<p>brass</p>";
    assert.deepEqual(notes.read(editor), {
        text: "brass",
        delta: '{"ops":[{"insert":"brass\\n"}]}',
        html: "<p>brass</p>"
    });
});
