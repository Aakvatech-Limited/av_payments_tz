(() => {
    function showQR(doctype, name) {
        const transaction = doctype === "AV Payment Transaction";
        frappe.call({
            method: "av_payments_tz.core.tanqr.desk." + (transaction ? "show" : "show_source"),
            args: transaction ? { name } : { doctype, name },
            freeze: true,
        }).then(({ message }) => {
            if (!message || !message.image.startsWith("data:image/png;base64,")) return;
            const dialog = new frappe.ui.Dialog({
                title: __("TANQR Payment Instructions"),
                fields: [{ fieldname: "qr", fieldtype: "HTML" }],
            });
            dialog.fields_dict.qr.$wrapper.append(
                $("<img>", { src: message.image, alt: __("Payment QR"), width: 280, height: 280 }),
                $("<p>").text(message.currency + " " + message.amount)
            );
            dialog.show();
        });
    }
    for (const doctype of ["Sales Invoice", "Payment Request", "AV Payment Transaction"]) {
        frappe.ui.form.on(doctype, {
            refresh(frm) {
                if (!frappe.user.has_role(["AV Payments Administrator", "AV Payments Operator"])
                    && frappe.session.user !== "Administrator") return;
                if (frm.is_new()) return;
                if (doctype === "AV Payment Transaction") {
                    if (frm.doc.status !== "Pending" || frm.doc.operation !== "Create Reference") return;
                } else if (frm.doc.docstatus !== 1) return;
                frm.add_custom_button(__("Show TANQR"), () => showQR(doctype, frm.doc.name), __("AV Payments"));
            },
        });
    }
})();
