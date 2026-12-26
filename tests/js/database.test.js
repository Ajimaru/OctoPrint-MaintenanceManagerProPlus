// Tests for the database settings and notices; run with `node --test tests/js/*.test.js`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const js = path.join(__dirname, "../../octoprint_MaintenanceManagerProPlus/static/js/");
const database = require(js + "MaintenanceManagerProPlus-database.js");

// A minimal Knockout: observables and computeds.
const ko = {
    observable(value) {
        const observable = function (next) {
            if (arguments.length) {
                value = next;
                return undefined;
            }
            return value;
        };
        observable.subscribe = () => undefined;
        return observable;
    },
    pureComputed(read) {
        return () => read();
    }
};

function make(settings, options) {
    return database.createSettings(
        ko,
        Object.assign(
            {
                settings: () => settings,
                fetch: () => Promise.resolve(null),
                test: () => Promise.resolve(null),
                upgrade: () => Promise.resolve(null),
                downloadDump: () => Promise.resolve(),
                confirm: (texts, proceed) => proceed()
            },
            options
        )
    );
}

test("a usable database has no notice", () => {
    assert.equal(database.statusNotice(null), null);
    assert.equal(database.statusNotice({status: "ok"}), null);
    assert.equal(database.noticeKey({status: "ok"}), "");
});

test("each unusable state has its notice", () => {
    const connecting = database.statusNotice({status: "connecting", error: "Refused."});
    assert.equal(connecting.level, "error");
    assert.match(connecting.text, /Refused\.$/);

    const outdated = database.statusNotice({
        status: "upgradeNeeded",
        databaseScheme: 19,
        pluginScheme: 20
    });
    assert.equal(outdated.title, "Database scheme is outdated");
    assert.match(outdated.text, /scheme version 19, this plugin needs 20/);

    assert.equal(database.statusNotice({status: "newer"}).level, "warning");
    assert.match(
        database.statusNotice({status: "nameInUse", instanceName: "K9"}).text,
        /instance name K9/
    );
    assert.equal(
        database.noticeKey({status: "upgradeNeeded", databaseScheme: 19}),
        "upgradeNeeded:19"
    );
});

test("the scheme table lists the local file and the external database in use", () => {
    assert.deepEqual(database.schemeRows(null), []);
    const local = {
        exists: true,
        scheme: 9,
        rows: {
            mmpp_maintenancetaskmodel: 4,
            mmpp_maintenancelogmodel: 7
        }
    };
    assert.deepEqual(
        database.schemeRows({
            database: {external: false, databaseScheme: 9},
            local: local,
            external: null
        }),
        [{title: "Local SQLite", scheme: 9, tasks: 4, log: 7}]
    );
    assert.deepEqual(
        database.schemeRows({
            database: {external: true, databaseScheme: null},
            local: {exists: false, scheme: null, rows: {}},
            external: {rows: {}}
        }),
        [
            {title: "Local SQLite", scheme: "–", tasks: "–", log: "–"},
            {title: "External", scheme: "–", tasks: "–", log: "–"}
        ]
    );
});

test("the copy result names the rows and the new part numbers", () => {
    assert.equal(database.copyText(null), "");
    assert.equal(
        database.copyText({success: false, error: "Already there"}),
        "The local data was not copied: Already there"
    );
    assert.equal(
        database.copyText({
            success: true,
            counts: {a: 2, b: 3},
            parts: {4: 9, 5: 5}
        }),
        "The local data was copied: 5 rows. New part numbers: #4 → #9."
    );
});

test("the local summary counts this instance's rows", () => {
    assert.equal(
        database.localText({exists: false}),
        "There is no local database to copy."
    );
    assert.match(
        database.localText({exists: true, rows: {mmpp_maintenancetaskmodel: 3}}),
        /tasks 3, history entries 0/
    );
});

test("a connection test result reads as one line", () => {
    assert.equal(database.testText({success: false, error: "Denied."}), "Denied.");
    const text = database.testText({
        success: true,
        serverVersion: "11.8",
        charset: "latin1",
        scheme: null,
        instances: ["U1"],
        ownRows: 2
    });
    assert.match(text, /^Connected\. Server 11\.8\./);
    assert.match(text, /switched to utf8mb4/);
    assert.match(text, /made at the next start/);
    assert.doesNotMatch(text, /U1/);
    assert.match(text, /cannot be copied/);
});

test("the test sends the settings in the dialog, the password only if known", async () => {
    const sent = [];
    const settings = {
        databaseUseExternal: ko.observable(true),
        databaseHost: ko.observable(" db "),
        databasePort: ko.observable("3307"),
        databaseName: ko.observable("mmpp"),
        databaseUser: ko.observable("octo")
    };
    const view = make(settings, {
        test: (body) => {
            sent.push(body);
            return Promise.resolve({success: true});
        }
    });
    assert.equal(view.useExternal(), true);

    await view.test();
    assert.deepEqual(sent[0], {
        databaseHost: "db",
        databasePort: 3307,
        databaseName: "mmpp",
        databaseUser: "octo"
    });
    assert.equal(view.testOk(), true);

    settings.databasePassword = ko.observable("pw");
    await view.test();
    assert.equal(sent[1].databasePassword, "pw");
});

test("the upgrade downloads the dump first and stops when it fails", async () => {
    const order = [];
    const view = make(
        {},
        {
            downloadDump: () => {
                order.push("dump");
                return Promise.reject(new Error("No dump."));
            },
            upgrade: () => {
                order.push("upgrade");
                return Promise.resolve({from: 19, to: 20});
            }
        }
    );
    view.upgrade();
    await new Promise((resolve) => setTimeout(resolve, 0));
    assert.deepEqual(order, ["dump"]);
    assert.equal(view.upgradeError(), "No dump.");
});

test("a finished upgrade is reported and the state reloaded", async () => {
    let fetched = 0;
    const view = make(
        {},
        {
            upgrade: () => Promise.resolve({from: 19, to: 20, backup: "/data/b.sql"}),
            fetch: () => {
                fetched += 1;
                return Promise.resolve({
                    database: {external: true, status: "ok", restartRequired: false},
                    canAdmin: true
                });
            }
        }
    );
    view.upgrade();
    await new Promise((resolve) => setTimeout(resolve, 10));
    assert.equal(
        view.upgradeText(),
        "Upgraded from scheme version 19 to 20. A backup is kept on the server: /data/b.sql"
    );
    assert.equal(fetched, 1);
    assert.equal(view.dumpAvailable(), true);
    assert.equal(view.upgradeAvailable(), false);
});

test("known server reasons are translated, others shown as they are", () => {
    const t = (text) => "DE:" + text;
    assert.equal(
        database.errorText("The database server did not answer in time.", t),
        "DE:The database server did not answer in time."
    );
    assert.equal(database.errorText("Something new", t), "Something new");
    assert.equal(database.errorText(null, t), "");
    assert.match(
        database.statusNotice({status: "nameInUse", instanceName: "K9", error: "pi:/k7"})
            .text,
        /OctoPrint \(pi:\/k7\) uses the instance name K9/
    );
});

test("an upgrade push updates open settings even during a refresh", async () => {
    const view = make(
        {},
        {
            fetch: () =>
                Promise.resolve({canAdmin: true, database: {status: "connecting"}})
        }
    );
    await view.refresh();
    assert.equal(view.upgradeAvailable(), false);
    const pending = view.refresh();
    view.applyStatus({external: true, status: "upgradeNeeded"});
    assert.equal(view.upgradeAvailable(), true);
    await pending;
    assert.equal(view.upgradeAvailable(), true);
    assert.equal(view.canAdmin(), true);
});
