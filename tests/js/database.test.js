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

test("the scheme table lists the local file and the selected external database", () => {
    const data = {
        database: {external: true, databaseScheme: 8},
        local: {
            exists: true,
            scheme: 9,
            rows: {mmpp_maintenancetaskmodel: 4, mmpp_maintenancelogmodel: 7}
        },
        external: {rows: {mmpp_maintenancetaskmodel: 1, mmpp_maintenancelogmodel: 2}}
    };
    const local = {title: "Local SQLite", scheme: 9, tasks: 4, log: 7};
    assert.deepEqual(database.schemeRows(null, true, null), []);
    assert.deepEqual(database.schemeRows(data, false, null), [local]);
    assert.deepEqual(database.schemeRows(data, true, null), [
        local,
        {title: "External", scheme: 8, tasks: 1, log: 2}
    ]);
});

test("the scheme table shows what the connection test found", () => {
    const unknown = {title: "External", scheme: "-", tasks: "-", log: "-"};
    /** The external row while the local database is in use. */
    function external(result) {
        const data = {
            database: {external: false, databaseScheme: 9},
            local: {exists: true, scheme: 9, rows: {}},
            external: null
        };
        return database.schemeRows(data, true, result)[1];
    }
    assert.deepEqual(external(null), unknown);
    assert.deepEqual(external({success: false, error: "Denied."}), unknown);
    assert.deepEqual(external({success: true, scheme: null, rows: {}}), unknown);
    assert.deepEqual(
        external({
            success: true,
            scheme: 23,
            rows: {mmpp_maintenancetaskmodel: 3, mmpp_maintenancelogmodel: 5}
        }),
        {title: "External", scheme: 23, tasks: 3, log: 5}
    );
});

test("the copy result names the rows and the new part numbers", () => {
    assert.equal(database.copyText(null), "");
    assert.equal(
        database.copyText({success: false, error: "Already there"}),
        "Copying failed: Already there"
    );
    assert.equal(
        database.copyText({
            success: true,
            counts: {a: 2, b: 3},
            parts: {4: 9, 5: 5}
        }),
        "Copied 5 rows. New part numbers: #4 → #9."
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

test("a connection test tells its result as briefly as the other plugins", () => {
    assert.equal(database.testText({success: false, error: "Denied."}), "Denied.");
    assert.equal(
        database.testText({
            success: true,
            serverVersion: "11.8",
            charset: "latin1",
            scheme: 23
        }),
        "Database connection successful"
    );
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

test("an upgrade that fails without a reason points to the log", async () => {
    const view = make({}, {upgrade: () => Promise.reject(new Error(""))});
    view.upgrade();
    await new Promise((resolve) => setTimeout(resolve, 10));
    assert.equal(
        view.upgradeError(),
        "Scheme upgrade failed. See octoprint.log for details."
    );
    assert.equal(view.upgradeText(), "");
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
        "Database scheme upgraded to version 20. The backup was downloaded. Another one is kept on the server: /data/b.sql"
    );
    assert.equal(fetched, 1);
    assert.equal(view.dumpAvailable(), true);
    assert.equal(view.upgradeAvailable(), false);
});

test("a failed upgrade of the local database tells what went wrong", () => {
    const state = {
        external: false,
        status: "upgradeFailed",
        databaseScheme: 22,
        pluginScheme: 23
    };
    const t = (text) => "DE:" + text;
    for (const reason of [
        "The backup before the scheme upgrade failed.",
        "The scheme upgrade failed."
    ]) {
        const failed = Object.assign({error: reason}, state);
        const notice = database.statusNotice(failed);
        assert.equal(notice.level, "error");
        assert.equal(notice.title, "Database scheme could not be upgraded");
        assert.ok(notice.text.startsWith(reason + " The local database still has"));
        assert.match(notice.text, /scheme version 22, this plugin needs 23\./);
        assert.equal(database.errorText(reason, t), "DE:" + reason);
    }
    assert.equal(database.noticeKey(state), "upgradeFailed:22");
    assert.ok(database.statusNotice(state).text.startsWith("The local database still"));

    // Only an external database is upgraded by hand.
    const view = make({}, {});
    view.applyStatus(state);
    assert.equal(view.upgradeAvailable(), false);
    assert.equal(view.notice().title, "Database scheme could not be upgraded");
});

test("known server reasons are translated, others shown as they are", () => {
    const t = (text) => "DE:" + text;
    for (const reason of [
        "The database server did not answer in time.",
        "The local database scheme could not be upgraded; see the OctoPrint log",
        "A print is running or paused: finish or cancel it first",
        "The database in use is not reachable: try again later or restart OctoPrint first"
    ]) {
        assert.equal(database.errorText(reason, t), "DE:" + reason);
    }
    assert.equal(database.errorText("Something new", t), "Something new");
    assert.equal(database.errorText(null, t), "");
});

test("the notice about a name in use does not name the other instance", () => {
    const notice = database.statusNotice({
        status: "nameInUse",
        instanceName: "K9",
        error: "pi:/k7"
    });
    assert.match(notice.text, /^Another running OctoPrint uses the instance name K9 in/);
    assert.match(notice.text, /the OctoPrint log names it\./);
    assert.doesNotMatch(notice.text, /pi:|\(/);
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

// The dialog of an instance on the local database that is about to switch.
function makeCopyView(changes, options) {
    const settings = {
        databaseUseExternal: ko.observable(true),
        databaseHost: ko.observable("db"),
        databasePort: ko.observable(3306),
        databaseName: ko.observable("mmpp"),
        databaseUser: ko.observable("octo"),
        databasePassword: ko.observable("pw"),
        databaseCopyOnStart: ko.observable(false),
        databaseCopySourceName: ko.observable(""),
        instanceName: ko.observable("K9")
    };
    const data = Object.assign(
        {
            database: {external: false, pluginScheme: 23, instanceName: "K9"},
            local: {
                instanceName: "K9",
                exists: true,
                scheme: 23,
                rows: {mmpp_maintenancetaskmodel: 3}
            }
        },
        changes
    );
    const view = make(
        settings,
        Object.assign(
            {
                fetch: () => Promise.resolve(data),
                test: () => Promise.resolve({success: true, scheme: null, rows: {}})
            },
            options
        )
    );
    return {settings, view};
}

test("the local data can be copied after a successful test", async () => {
    const {view} = makeCopyView();
    await view.refresh();
    assert.equal(view.canCopy(), false);
    assert.equal(view.copyProblem(), "");

    await view.test();
    assert.equal(view.canCopy(), true);
    assert.equal(view.copyProblem(), "");
});

test("counters alone are copied into a database of the same scheme", async () => {
    const local = {exists: true, scheme: 23, rows: {mmpp_countersmodel: 1}};
    const {view} = makeCopyView(
        {local: local},
        {test: () => Promise.resolve({success: true, scheme: 23, rows: {}})}
    );
    await view.refresh();
    await view.test();
    assert.equal(view.canCopy(), true);
});

test("the scheme table follows the selection and the test", async () => {
    const rows = {mmpp_maintenancetaskmodel: 5, mmpp_maintenancelogmodel: 6};
    const {settings, view} = makeCopyView(null, {
        test: () => Promise.resolve({success: true, scheme: 23, rows: rows})
    });
    await view.refresh();
    assert.equal(view.schemeRows()[1].tasks, "-");
    await view.test();
    assert.equal(view.schemeRows()[1].tasks, 5);
    settings.databaseUseExternal(false);
    assert.equal(view.schemeRows().length, 1);
});

test("a failed test offers no copy", async () => {
    const {view} = makeCopyView(null, {
        test: () => Promise.resolve({success: false, error: "Denied."})
    });
    await view.refresh();
    await view.test();
    assert.equal(view.testText(), "Denied.");
    assert.equal(view.canCopy(), false);
    assert.equal(view.copyProblem(), "");
});

// What the start would refuse: the state of the local file, the test result, the reason.
const REFUSED = [
    [{exists: false, rows: {}}, {}, /^There is no local database to copy\.$/],
    [
        {exists: true, rows: {}, error: "The local database could not be read"},
        {},
        /^The local database could not be read$/
    ],
    [
        {instanceName: "K9", exists: true, scheme: 23, rows: {mmpp_partmodel: 0}},
        {},
        /no local data of K9/
    ],
    [{exists: true, scheme: 24, rows: {mmpp_partmodel: 1}}, {}, /newer scheme/],
    [
        null,
        {instanceName: "K9", rows: {mmpp_partmodel: 2}},
        /already holds data of K9.*enter a different name/
    ],
    [null, {instanceName: "K9", nameInUse: true}, /Another running OctoPrint .* K9/],
    [null, {scheme: 22}, /only be copied into scheme version 23/],
    [null, {scheme: 24}, /only be copied into scheme version 23/]
];

for (const [local, result, reason] of REFUSED) {
    test("no copy is offered, but the reason: " + reason.source, async () => {
        const {view} = makeCopyView(local ? {local: local} : null, {
            test: () =>
                Promise.resolve(
                    Object.assign({success: true, scheme: null, rows: {}}, result)
                )
        });
        await view.refresh();
        await view.test();
        assert.equal(view.canCopy(), false);
        assert.match(view.copyProblem(), reason);
    });
}

test("an instance using the external database is not sent to another name", async () => {
    const {view} = makeCopyView(
        {database: {external: true, pluginScheme: 23, instanceName: "K9"}},
        {
            test: () =>
                Promise.resolve({
                    success: true,
                    instanceName: "K9",
                    scheme: 23,
                    rows: {mmpp_partmodel: 2}
                })
        }
    );
    await view.refresh();
    await view.test();
    assert.match(view.copyProblem(), /already holds data of K9, .* into it\.$/);
});

// This instance uses the external database described in the dialog.
function makeInUseView(rows, options) {
    return makeCopyView(
        {
            database: {
                external: true,
                pluginScheme: 23,
                instanceName: "K9",
                host: "db",
                name: "mmpp"
            },
            external: {rows: rows}
        },
        options
    );
}

test("data in the database in use are a reason without a test", async () => {
    const {settings, view} = makeInUseView({mmpp_partmodel: 2});
    await view.refresh();
    const reason = /already holds data of K9, .* into it\.$/;
    assert.match(view.copyProblem(), reason);
    assert.equal(view.canCopy(), false);

    // They say nothing about another database, name or selection.
    for (const [key, other] of [
        ["databaseHost", "other"],
        ["databaseName", "other"],
        ["instanceName", "U1"],
        ["databaseUseExternal", false]
    ]) {
        const before = settings[key]();
        settings[key](other);
        assert.equal(view.copyProblem(), "", key);
        settings[key](before);
    }
    assert.match(view.copyProblem(), reason);
});

test("an empty database in use gives no reason before a test", async () => {
    const {view} = makeInUseView({mmpp_partmodel: 0});
    await view.refresh();
    assert.equal(view.copyProblem(), "");
});

test("a test counts more than the numbers loaded before", async () => {
    const {view} = makeInUseView({mmpp_partmodel: 2});
    await view.refresh();
    await view.test();
    assert.equal(view.copyProblem(), "");
    assert.equal(view.canCopy(), true);
});

test("a renamed instance is tested by its new name and takes its data along", async () => {
    const tested = [];
    const {settings, view} = makeCopyView(null, {
        confirm: (texts, proceed) => proceed(),
        test: (body) => {
            tested.push(body.instanceName);
            return Promise.resolve({
                success: true,
                instanceName: body.instanceName,
                scheme: 23,
                rows: {mmpp_partmodel: body.instanceName === "K9" ? 1 : 0}
            });
        }
    });
    await view.refresh();
    await view.test();
    assert.match(view.copyProblem(), /already holds data of K9/);

    settings.instanceName(" U1 ");
    assert.equal(view.testText(), "");
    await view.test();
    assert.deepEqual(tested, ["K9", "U1"]);
    assert.equal(view.copyProblem(), "");

    view.copy();
    assert.equal(settings.databaseCopyOnStart(), true);
    assert.equal(settings.databaseCopySourceName(), "K9");
    view.undoCopy();
    assert.equal(settings.databaseCopySourceName(), "");
});

test("a source name of the user's own stays", async () => {
    const local = {instanceName: "long", exists: true, scheme: 23, rows: {a: 1}};
    const {settings, view} = makeCopyView(
        {local: local},
        {confirm: (texts, proceed) => proceed()}
    );
    settings.databaseCopySourceName("long");
    await view.refresh();
    await view.test();
    view.copy();
    assert.equal(settings.databaseCopySourceName(), "long");
    view.undoCopy();
    assert.equal(settings.databaseCopySourceName(), "long");
});

test("a saved copy is only taken back by saving", async () => {
    const {settings, view} = makeCopyView();
    settings.databaseCopyOnStart(true);
    await view.refresh();
    const saved = {external: false, pluginScheme: 23, instanceName: "K9"};
    view.applyStatus(Object.assign({copyRequested: true}, saved));
    assert.equal(view.undoUnsaved(), false);

    view.undoCopy();
    assert.equal(view.copyPending(), false);
    assert.equal(view.undoUnsaved(), true);

    view.applyStatus(Object.assign({copyRequested: false}, saved));
    assert.equal(view.undoUnsaved(), false);
});

test("a copy can be taken back although the state could not be loaded", async () => {
    const {settings, view} = makeCopyView(null, {
        fetch: () => Promise.reject(new Error("503"))
    });
    settings.databaseCopyOnStart(true);
    await view.refresh();
    assert.equal(view.copyPending(), true);
    view.undoCopy();
    assert.equal(view.copyPending(), false);
});

test("no copy is offered before the local data is known", async () => {
    const {view} = makeCopyView({local: undefined});
    await view.refresh();
    await view.test();
    assert.equal(view.testOk(), true);
    assert.equal(view.canCopy(), false);
});

test("opening the settings again drops old results", async () => {
    const {view} = makeCopyView(null, {
        downloadDump: () => Promise.reject(new Error("No dump."))
    });
    await view.refresh();
    await view.dump();
    await view.test();
    assert.notEqual(view.testText(), "");
    assert.notEqual(view.dumpError(), "");
    view.deleteText("Deleted 5 rows.");

    await view.refresh();
    assert.equal(view.testText(), "");
    assert.equal(view.canCopy(), false);
    assert.equal(view.dumpError(), "");
    assert.equal(view.deleteText(), "");
});

test("a dump drops old results, but copying stays possible", async () => {
    const {view} = makeCopyView();
    await view.refresh();
    await view.test();
    view.deleteText("Deleted 5 rows.");

    await view.dump();

    assert.equal(view.testText(), "");
    assert.equal(view.deleteText(), "");
    assert.equal(view.canCopy(), true);
});

test("a dump keeps the reason why nothing can be copied", async () => {
    const {view} = makeDeleteView();
    await view.refresh();
    await view.test();

    await view.dump();

    assert.equal(view.testText(), "");
    assert.match(view.copyProblem(), /already holds data of K9/);
    assert.equal(view.canCopy(), false);
});

test("a dump drops the reason of a failed test", async () => {
    const {view} = makeCopyView(null, {
        test: () => Promise.resolve({success: false, error: "Denied."})
    });
    await view.refresh();
    await view.test();
    assert.equal(view.testText(), "Denied.");

    await view.dump();

    assert.equal(view.testText(), "");
});

test("a test request that fails is reported and can be repeated", async () => {
    const {view} = makeCopyView(null, {test: () => Promise.reject(new Error("500"))});
    await view.refresh();
    await view.test();
    assert.equal(view.testing(), false);
    assert.equal(view.testOk(), false);
    assert.equal(view.testText(), "The test failed.");
});

test("a late answer does not count for settings typed meanwhile", async () => {
    let answer;
    const {settings, view} = makeCopyView(null, {
        test: () =>
            new Promise((resolve) => {
                answer = resolve;
            })
    });
    await view.refresh();
    const pending = view.test();
    settings.databaseName("other");
    answer({success: true, scheme: null, rows: {}});
    await pending;
    assert.equal(view.testing(), false);
    assert.equal(view.testText(), "");
    assert.equal(view.canCopy(), false);
});

test("changed connection settings need a new test", async () => {
    const {settings, view} = makeCopyView();
    await view.refresh();
    await view.test();
    assert.equal(view.testText(), "Database connection successful");

    settings.databaseHost("other");
    assert.equal(view.testText(), "");
    assert.equal(view.canCopy(), false);

    settings.databaseHost("db");
    assert.equal(view.canCopy(), true);
});

test("the copy is asked for with its numbers and waits for the next start", async () => {
    let asked = null;
    const {settings, view} = makeCopyView(null, {
        confirm: (texts, proceed) => {
            asked = {texts, proceed};
        }
    });
    await view.refresh();
    await view.test();

    view.copy();
    assert.match(asked.texts.message[0], /tasks 3, history entries 0/);
    assert.match(asked.texts.message[1], /counters in the external .*mmpp_plate/);
    assert.equal(settings.databaseCopyOnStart(), false);
    assert.equal(view.copyPending(), false);

    asked.proceed();
    assert.equal(settings.databaseCopyOnStart(), true);
    assert.equal(view.copyPending(), true);
    assert.equal(view.canCopy(), false);

    view.undoCopy();
    assert.equal(settings.databaseCopyOnStart(), false);
    assert.equal(view.canCopy(), true);
});

test("a pending copy names its problem without a test", async () => {
    const {settings, view} = makeCopyView({local: {exists: false, rows: {}}});
    await view.refresh();
    assert.equal(view.copyProblem(), "");
    settings.databaseCopyOnStart(true);
    assert.match(view.copyProblem(), /no local database/);
});

test("the spinner turns at the selected database", async () => {
    let answer;
    const {settings, view} = makeCopyView(null, {
        fetch: () =>
            new Promise((resolve) => {
                answer = resolve;
            })
    });
    const pending = view.refresh();
    assert.equal(view.externalBusy(), true);
    assert.equal(view.localBusy(), false);
    settings.databaseUseExternal(false);
    assert.equal(view.externalBusy(), false);
    assert.equal(view.localBusy(), true);
    answer(null);
    await pending;
    assert.equal(view.localBusy(), false);
});

test("a failed dump does not look like a failed upgrade", async () => {
    const view = make({}, {downloadDump: () => Promise.reject(new Error("No dump."))});
    await view.dump();
    assert.equal(view.dumpError(), "No dump.");
    assert.equal(view.upgradeError(), "");
});

// The external database holds data of this instance until it is deleted.
function makeDeleteView(options) {
    const state = {rows: 4, fetched: 0, tested: 0, sent: null, texts: null, done: null};
    const {settings, view} = makeCopyView(
        {canAdmin: true},
        Object.assign(
            {
                test: () => {
                    state.tested += 1;
                    return Promise.resolve({
                        success: true,
                        instanceName: "K9",
                        scheme: 23,
                        rows: {mmpp_maintenancetaskmodel: state.rows}
                    });
                },
                deleteData: (connection) => {
                    const count = state.rows;
                    state.sent = connection;
                    state.rows = 0;
                    return Promise.resolve({deletedRowCount: count});
                },
                confirm: (texts, proceed) => {
                    state.texts = texts;
                    state.proceed = () => {
                        state.done = proceed();
                        return state.done;
                    };
                }
            },
            options
        )
    );
    return {settings, view, state};
}

test("deleting is asked for with what goes and what stays", async () => {
    const {settings, view, state} = makeDeleteView();
    await view.refresh();
    // Only the data of the name in use is deleted, not that of one typed in.
    settings.instanceName("U1");

    view.deleteData();

    const [scope, content] = state.texts.message;
    assert.match(scope.text, /data of %\(instance\)s .* database %\(database\)s will be/);
    assert.match(scope.text, /another OctoPrint with the same name/);
    assert.deepEqual(scope.names, {instance: "K9", database: "mmpp"});
    assert.match(content, /counters, tasks, history, parts, guides and air filters/);
    assert.equal(state.sent, null);
    assert.equal(view.deleting(), false);
});

test("deleted data no longer keeps the local data from being copied", async () => {
    const {view, state} = makeDeleteView();
    await view.refresh();
    await view.test();
    assert.match(view.copyProblem(), /already holds data of K9/);
    assert.equal(view.schemeRows()[1].tasks, 4);

    view.deleteData();
    const pending = state.proceed();
    assert.equal(view.deleting(), true);
    assert.equal(view.externalBusy(), true);
    assert.equal(view.testText(), "");
    await pending;

    assert.equal(state.sent.databaseName, "mmpp");
    assert.equal(view.deleting(), false);
    assert.equal(view.deleteFailed(), false);
    assert.equal(view.deleteText(), "Deleted 4 rows.");
    assert.equal(view.copyProblem(), "");
    assert.equal(view.canCopy(), true);
    assert.equal(view.schemeRows()[1].tasks, 0);
    // Tested for the numbers only: nobody asked whether the connection works.
    assert.equal(view.testText(), "");

    await view.test();
    assert.equal(view.testText(), "Database connection successful");
    assert.equal(view.deleteText(), "");
});

test("deleting loads the state of the database in use again", async () => {
    let fetched = 0;
    const {view, state} = makeDeleteView({
        fetch: () => {
            fetched += 1;
            return Promise.resolve({
                canAdmin: true,
                database: {external: true, databaseScheme: 23, instanceName: "K9"},
                external: {rows: {mmpp_maintenancetaskmodel: 5 - fetched}}
            });
        },
        test: () => Promise.reject(new Error("500"))
    });
    await view.refresh();
    assert.equal(view.schemeRows()[1].tasks, 4);

    view.deleteData();
    await state.proceed();

    assert.equal(view.schemeRows()[1].tasks, 3);
});

const LOGGED = "Deleting failed. See octoprint.log for details.";
for (const [error, text] of [
    [new Error("Denied."), "Deleting failed: Denied."],
    // What the server only logs.
    [new Error(LOGGED), LOGGED],
    [undefined, LOGGED]
]) {
    test("deleting fails with " + (error && error.message), async () => {
        const {view, state} = makeDeleteView({deleteData: () => Promise.reject(error)});
        await view.refresh();

        view.deleteData();
        await state.proceed();

        assert.equal(view.deleting(), false);
        assert.equal(view.deleteFailed(), true);
        assert.equal(view.deleteText(), text);
        assert.equal(state.tested, 0);
    });
}
