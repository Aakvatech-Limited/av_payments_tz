const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = fs.readFileSync(path.join(__dirname, "../public/js/tanqr.js"), "utf8");
const api = "av_payments_tz.core.tanqr.desk.";

function desk({ role = "AV Payments Operator", available = true } = {}) {
    const handlers = new Map();
    const calls = [];
    const buttons = [];
    const frappe = {
        user: { has_role: (roles) => roles.includes(role) },
        session: { user: "staff@example.test" },
        ui: { form: { on: (doctype, actions) => handlers.set(doctype, actions) } },
        call(request) {
            calls.push(structuredClone(request));
            return Promise.resolve(request.type === "GET" ? available : null).then((message) => ({ message }));
        },
    };
    vm.runInNewContext(script, { frappe, __: (value) => value });
    const frm = {
        doc: { name: "FIXTURE", docstatus: 1, status: "Pending", operation: "Create Reference" },
        is_new: () => false,
        add_custom_button: (label, click, group) => buttons.push({ label, click, group }),
    };
    return { refresh: (doctype) => handlers.get(doctype).refresh(frm), frm, calls, buttons };
}

for (const doctype of ["Sales Invoice", "Payment Request", "AV Payment Transaction"]) {
    test(`offers Show TANQR on an eligible ${doctype}`, async () => {
        const page = desk();
        await page.refresh(doctype);
        assert.deepEqual(page.calls, [{ method: api + "is_available", args: { doctype, name: "FIXTURE" }, type: "GET" }]);
        const [{ label, click, group }] = page.buttons;
        assert.equal(label, "Show TANQR");
        assert.equal(group, "AV Payments");
        await click();
        const transaction = doctype === "AV Payment Transaction";
        assert.equal(page.calls[1].method, api + (transaction ? "show" : "show_source"));
        assert.equal(page.calls[1].type, "POST");
        assert.deepEqual(page.calls[1].args, transaction ? { name: "FIXTURE" } : { doctype, name: "FIXTURE" });
    });
}

test("hides Show TANQR when the server rejects availability", async () => {
    const page = desk({ available: false });
    await page.refresh("Payment Request");
    assert.equal(page.calls.length, 1);
    assert.equal(page.buttons.length, 0);
});

test("auditors and cancelled transactions skip the availability call", async () => {
    const auditor = desk({ role: "AV Payments Auditor" });
    await auditor.refresh("Payment Request");
    const operator = desk();
    operator.frm.doc.status = "Cancelled";
    await operator.refresh("AV Payment Transaction");
    assert.equal(auditor.calls.length + operator.calls.length, 0);
    assert.equal(auditor.buttons.length + operator.buttons.length, 0);
});

test("an older availability response cannot add a button after a newer refresh", async () => {
    let resolve;
    const page = desk({ available: new Promise((done) => { resolve = done; }) });
    const pending = page.refresh("AV Payment Transaction");
    page.frm.doc.status = "Cancelled";
    await page.refresh("AV Payment Transaction");
    resolve(true);
    await pending;
    assert.equal(page.buttons.length, 0);
});
