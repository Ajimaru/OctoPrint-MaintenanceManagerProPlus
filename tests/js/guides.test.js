// Tests for the Guides sub-tab; run with `node --test tests/js/*.test.js`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const js = path.join(__dirname, "../../octoprint_MaintenanceManagerProPlus/static/js/");
const guidesModule = require(js + "MaintenanceManagerProPlus-guides.js");
const rowsModule = require(js + "MaintenanceManagerProPlus-rows.js");

// A minimal Knockout: observables, arrays and computeds.
const ko = {
    observable(value) {
        const observable = function (next) {
            if (arguments.length) {
                value = next;
                return undefined;
            }
            return value;
        };
        observable.peek = () => value;
        observable.subscribe = () => undefined;
        return observable;
    },
    observableArray(value) {
        return ko.observable(value || []);
    },
    pureComputed(read) {
        return () => read();
    }
};

const GUIDES = [
    {id: 1, title: "Manual", url: "https://example.com/m.pdf", kind: "manual"},
    {id: 2, title: "Belt video", url: "https://example.com/v", kind: "video"},
    {id: 3, title: "Bad", url: "javascript:alert(1)", kind: "other"}
];
const TASKS = [
    {id: 1, name: "Belts", guides: [2, 1]},
    {id: 2, name: "Done once", guides: [1], completed: 5}
];
const PARTS = [{id: 4, name: "Nozzle", guides: [1]}];

function answered(data) {
    return {then: (done) => Promise.resolve(done(data))};
}

function failed(error) {
    return {then: (done, fail) => Promise.resolve(fail(error))};
}

function make(api) {
    const calls = [];
    const modals = [];
    const confirms = [];
    let changed = 0;
    const guides = guidesModule.createGuides(ko, {
        gettext: (text) => text,
        rows: rowsModule,
        tasks: () => TASKS,
        parts: () => PARTS,
        errorMessages: (error) => [error.message],
        notifyError: () => undefined,
        confirm: (options) => confirms.push(options),
        modal: (name, action) => modals.push([name, action]),
        notes: {
            load: () => undefined,
            read: () => ({text: "n", delta: "d", html: "h"})
        },
        changed: () => {
            changed += 1;
        },
        api: Object.assign(
            {
                list: () => answered({guides: GUIDES}),
                create: (data) => {
                    calls.push(["create", data]);
                    return answered({guides: GUIDES});
                },
                update: (id, data) => {
                    calls.push(["update", id, data]);
                    return answered({guides: GUIDES});
                },
                remove: (id) => {
                    calls.push(["remove", id]);
                    return answered({guides: GUIDES.slice(1)});
                }
            },
            api || {}
        )
    });
    return {guides, calls, modals, confirms, changed: () => changed};
}

test("only web and mail addresses are links", () => {
    assert.equal(guidesModule.safeUrl(" https://a.b "), "https://a.b");
    assert.equal(guidesModule.safeUrl("mailto:x@a.b"), "mailto:x@a.b");
    assert.equal(guidesModule.safeUrl("javascript:alert(1)"), null);
    assert.equal(guidesModule.safeUrl("example.com"), null);
    assert.equal(guidesModule.safeUrl(null), null);
});

test("links follow the ids and skip missing or unsafe guides", () => {
    const links = guidesModule.guideLinks(GUIDES, [2, 9, 3, 1]);
    assert.deepEqual(
        links.map((link) => [link.id, link.kindText, link.icon]),
        [
            [2, "Video", "fa-circle-play"],
            [1, "Manual", "fa-book"]
        ]
    );
    assert.deepEqual(guidesModule.guideLinks(GUIDES, undefined), []);
});

test("the usage names open tasks and parts", () => {
    assert.deepEqual(guidesModule.guideUsage(1, TASKS, PARTS), {
        tasks: ["Belts"],
        parts: ["#4 Nozzle"]
    });
});

test("rows are sorted by title and filtered by kind", async () => {
    const {guides} = make();
    await guides.load();

    assert.deepEqual(
        guides.rows().map((row) => row.title),
        ["Bad", "Belt video", "Manual"]
    );
    assert.equal(guides.rows()[0].url, null);
    guides.filter("manual");
    assert.deepEqual(guides.rows(), [
        {
            id: 1,
            guide: GUIDES[0],
            title: "Manual",
            url: "https://example.com/m.pdf",
            kindText: "Manual",
            icon: "fa-book",
            notes: "",
            tasksText: "Belts",
            partsText: "#4 Nozzle"
        }
    ]);
    assert.deepEqual(
        guides.choices().map((choice) => choice.value),
        [3, 2, 1]
    );
});

test("a new guide is saved and the dialog closes", async () => {
    const {guides, calls, modals, changed} = make();

    guides.showEditor(null);
    assert.deepEqual(modals.pop(), ["editor", "show"]);
    assert.equal(guides.editor.heading(), "Add guide");
    guides.editor.title("Manual");
    guides.editor.url("example.com");
    await guides.saveEditor();

    assert.deepEqual(calls, [
        [
            "create",
            {
                title: "Manual",
                url: "example.com",
                kind: "manual",
                notes: "n",
                notesDelta: "d",
                notesHtml: "h"
            }
        ]
    ]);
    assert.deepEqual(modals.pop(), ["editor", "hide"]);
    assert.equal(changed(), 1);
});

test("an edited guide keeps its id; errors stay in the dialog", async () => {
    const {guides, calls, modals} = make({
        update: () => failed({message: "A title is required"})
    });

    guides.showEditor({guide: GUIDES[1]});
    assert.equal(guides.editor.heading(), "Edit guide");
    assert.equal(guides.editor.kind(), "video");
    await guides.saveEditor();

    assert.deepEqual(calls, []);
    assert.deepEqual(guides.editor.errors(), ["A title is required"]);
    assert.deepEqual(modals, [["editor", "show"]]);
});

test("deleting asks first and names who links to it", async () => {
    const {guides, calls, confirms} = make();
    await guides.load();

    guides.deleteGuide(guides.rows()[2]);
    assert.equal(
        confirms[0].message,
        "Manual will be deleted and taken off the tasks and parts that link to it: Belts, #4 Nozzle."
    );
    confirms[0].onproceed();
    await Promise.resolve();

    assert.deepEqual(calls, [["remove", 1]]);
    guides.deleteGuide({guide: GUIDES[2]});
    assert.equal(confirms[1].message, "Bad will be deleted.");
});

test("links for HTML are escaped", () => {
    const links = guidesModule.guideLinks(
        [{id: 1, title: "<b>", url: 'https://a.b/?x="', kind: "manual"}],
        [1]
    );
    const escape = (text) =>
        String(text).replace(/[&<>"]/g, (c) => "&#" + c.charCodeAt(0) + ";");
    assert.equal(
        guidesModule.linksHtml(links, escape),
        '<a class="mmpp-guide-link" target="_blank" rel="noopener noreferrer" href="https://a.b/?x=&#34;"><i class="fas fa-book"></i> &#60;b&#62;</a>'
    );
});

test("the delete confirmation escapes titles and names", () => {
    const {guides, confirms} = make();

    guides.deleteGuide({guide: {id: 7, title: "<b>x</b>", url: "https://a.b"}});

    assert.equal(confirms[0].message, "&#60;b&#62;x&#60;/b&#62; will be deleted.");
});

test("the search narrows down the guides the kind filter shows", async () => {
    const {guides} = make({
        list: () =>
            answered({
                guides: GUIDES.map((guide) =>
                    guide.id === 3 ? Object.assign({notes: "Call first"}, guide) : guide
                )
            })
    });
    await guides.load();
    const found = (query) => {
        guides.query(query);
        return guides.rows().map((row) => row.id);
    };

    assert.deepEqual(found(" belt "), [2, 1]);
    assert.deepEqual(found("example.com/M"), [1]);
    assert.deepEqual(found("#4 nozzle"), [1]);
    assert.deepEqual(found("call"), [3]);
    assert.deepEqual(found("fan"), []);
    guides.filter("video");
    assert.deepEqual(found("belt"), [2]);
    assert.deepEqual(found(""), [2]);
});
