// Tests for the shared MQTT settings module; run with `node --test tests/js/*.test.js`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const mqtt = require(
    path.join(
        __dirname,
        "../../octoprint_MaintenanceManagerProPlus/static/js/MaintenanceManagerProPlus-mqtt.js"
    )
);

const t = (text) => text;

// A minimal Knockout: observables and computeds without dependency tracking.
const ko = {
    observable(value) {
        const observable = function (next) {
            if (arguments.length) {
                value = next;
                return undefined;
            }
            return value;
        };
        return observable;
    },
    pureComputed(spec) {
        const read = typeof spec === "function" ? spec : spec.read;
        const computed = function (value) {
            if (arguments.length) {
                spec.write(value);
                return undefined;
            }
            return read();
        };
        return computed;
    }
};

test("slugify matches the Python slugify", () => {
    assert.equal(mqtt.slugify("K9"), "k9");
    assert.equal(mqtt.slugify("A1 mini"), "a1_mini");
    assert.equal(mqtt.slugify("U1/Box+#"), "u1_box");
    assert.equal(mqtt.slugify("  "), "octoprint");
    assert.equal(mqtt.slugify(null), "octoprint");
    assert.equal(mqtt.slugify("Küche"), "k_che");
    assert.equal(mqtt.slugify("__x__"), "x");
});

test("cleanTopic matches the Python cleanTopic", () => {
    assert.equal(mqtt.cleanTopic(" /a/b/ ", "d"), "a/b");
    assert.equal(mqtt.cleanTopic("a/+/#", "d"), "a");
    assert.equal(mqtt.cleanTopic("", "d"), "d");
});

test("the topic list follows the instance switch", () => {
    const entries = [
        {suffix: "", note: "state"},
        {suffix: "status", note: "status"}
    ];
    assert.deepEqual(mqtt.topicList("base", "K9", true, entries), [
        {topic: "base/k9", note: "state"},
        {topic: "base/k9/status", note: "status"}
    ]);
    assert.deepEqual(mqtt.topicList("base", "K9", false, entries)[1], {
        topic: "base/status",
        note: "status"
    });
});

test("the device name matches Identity.device()", () => {
    assert.equal(mqtt.deviceName("Product", "K9"), "Product (K9)");
    assert.equal(mqtt.deviceName("Product", ""), "Product (octoprint)");
});

test("ages read like the mockup", () => {
    assert.equal(mqtt.ageText(1, t), "just now");
    assert.equal(mqtt.ageText(14.4, t), "14 s ago");
    assert.equal(mqtt.ageText(600, t), "10 min ago");
    assert.equal(mqtt.ageText(7200, t), "2 h ago");
    assert.equal(mqtt.ageText(null, t), "");
});

test("the status line before the first answer", () => {
    const view = mqtt.statusView(null, t);
    assert.equal(view.plugin.text, "checking…");
    assert.equal(view.broker.state, "off");
});

test("the status line while connected", () => {
    const view = mqtt.statusView(
        {
            pluginInstalled: true,
            enabled: true,
            connected: true,
            lastPublishAge: 14,
            discovery: true,
            entities: 4
        },
        t
    );
    assert.deepEqual(view.plugin, {state: "ok", text: "installed"});
    assert.deepEqual(view.broker, {
        state: "ok",
        text: "connected",
        detail: "last publish 14 s ago"
    });
    assert.deepEqual(view.ha, {state: "ok", text: "4 entities"});
});

test("the status line without OctoPrint-MQTT", () => {
    const view = mqtt.statusView(
        {
            pluginInstalled: false,
            enabled: true,
            connected: null,
            lastPublishAge: null,
            discovery: true,
            entities: 0
        },
        t
    );
    assert.deepEqual(view.plugin, {state: "warn", text: "missing"});
    assert.equal(view.broker.text, "unknown");
    assert.equal(view.ha.text, "not announced");
});

test("the status line with an unreachable broker and discovery off", () => {
    const view = mqtt.statusView(
        {
            pluginInstalled: true,
            enabled: true,
            connected: false,
            lastPublishAge: 600,
            discovery: false,
            entities: 0
        },
        t
    );
    assert.equal(view.broker.state, "warn");
    assert.equal(view.broker.detail, "last publish 10 min ago");
    assert.deepEqual(view.ha, {state: "off", text: "discovery off"});
});

test("the status line with MQTT off", () => {
    const view = mqtt.statusView(
        {pluginInstalled: true, enabled: false, discovery: false, entities: 0},
        t
    );
    assert.equal(view.broker.text, "MQTT off");
});

function adapter(values, extra) {
    const settings = {};
    Object.keys(values).forEach((key) => {
        settings[key] = ko.observable(values[key]);
    });
    const options = Object.assign(
        {
            settings: () => settings,
            keys: {
                enabled: "e",
                base: "b",
                append: "a",
                instance: "i",
                qos: "q",
                retain: "r",
                interval: "n",
                discovery: "d",
                prefix: "p"
            },
            topics: () => [
                {suffix: "", note: "counters"},
                {suffix: "status", note: "status"}
            ],
            product: "Product",
            defaults: {base: "default/base", prefix: "homeassistant"},
            interval: {min: 1, max: 3600, step: 1},
            gettext: t
        },
        extra || {}
    );
    return {settings, model: mqtt.createSettings(ko, options)};
}

test("the adapter reads and writes the plugin's settings", () => {
    const {settings, model} = adapter({
        e: true,
        b: "",
        a: true,
        i: "K9",
        q: 0,
        r: true,
        n: 60,
        d: true,
        p: ""
    });
    assert.equal(model.enabled(), true);
    model.qos(2);
    assert.equal(settings.q(), 2);
    assert.deepEqual(
        model.topics().map((entry) => entry.topic),
        ["default/base/k9", "default/base/k9/status"]
    );
    assert.equal(model.deviceName(), "Product (K9)");
    assert.equal(model.intervalMax, 3600);
});

test("the adapter falls back to the placeholder name", () => {
    const {model} = adapter({
        e: true,
        b: "x",
        a: true,
        i: "",
        q: 0,
        r: true,
        n: 60,
        d: true,
        p: ""
    });
    model.instancePlaceholder("A1mini");
    assert.equal(model.topics()[0].topic, "x/a1mini");
    assert.equal(model.deviceName(), "Product (A1mini)");
});

test("the adapter enables the fields only with MQTT on and the plugin available", () => {
    let available = true;
    const {settings, model} = adapter(
        {e: false, b: "", a: true, i: "K9", q: 0, r: false, n: 60, d: true, p: ""},
        {available: () => available}
    );
    assert.equal(model.controlsEnabled(), false);
    settings.e(true);
    assert.equal(model.controlsEnabled(), true);
    assert.equal(model.prefixEnabled(), true);
    assert.equal(model.retainHint(), true);
    available = false;
    assert.equal(model.available(), false);
    assert.equal(model.controlsEnabled(), false);
});

test("the adapter before the settings are loaded", () => {
    const model = mqtt.createSettings(ko, {
        settings: () => null,
        keys: {},
        topics: () => [],
        defaults: {base: "b"}
    });
    assert.equal(model.enabled(), undefined);
    model.enabled(true);
    assert.equal(model.controlsEnabled(), false);
});

test("refresh takes the status and the placeholder", async () => {
    const response = {status: {pluginInstalled: false}, instancePlaceholder: "K9"};
    const {model} = adapter(
        {e: true, b: "", a: true, i: "", q: 0, r: true, n: 60, d: true, p: ""},
        {fetchStatus: () => Promise.resolve(response)}
    );
    model.refresh();
    assert.equal(model.refreshing(), true);
    await new Promise((resolve) => setImmediate(resolve));
    assert.equal(model.refreshing(), false);
    assert.equal(model.pluginMissing(), true);
    assert.equal(model.instancePlaceholder(), "K9");
});
