const avPaymentRequestApi = "av_payments_tz.core.payment_request";

function queueAvCollection(frm, command, label) {
	frappe.prompt(
		{ fieldname: "mobile", fieldtype: "Data", label: __("Payer Mobile Number"), reqd: 1 },
		async ({ mobile }) => {
			const { message } = await frappe.call({
				method: avPaymentRequestApi + "." + command,
				args: { name: frm.doc.name, mobile },
				freeze: true,
			});
			frappe.set_route("Form", "AV Payment Transaction", message.name);
		},
		label,
		__("Queue")
	);
}

function prepareAvDisbursement(frm) {
	frappe.prompt({
		fieldname: "bank_account", fieldtype: "Link", options: "Bank Account",
		label: __("Beneficiary Bank Account"), reqd: 1, default: frm.doc.bank_account,
		get_query: () => ({
			filters: { is_company_account: 0, disabled: 0, party_type: "Supplier", party: frm.doc.party },
		}),
	}, async ({ bank_account }) => {
		const { message } = await frappe.call("av_payments_tz.core.disbursement.prepare", {
			name: frm.doc.name, bank_account,
		});
		frappe.set_route("Form", "AV Supplier Disbursement", message);
	}, __("Prepare Supplier Disbursement"), __("Prepare"));
}

frappe.ui.form.on("Payment Request", {
	async refresh(frm) {
		if (frm.doc.docstatus !== 1) return;
		if (!frappe.user.has_role(["AV Payments Administrator", "AV Payments Operator"])
			&& frappe.session.user !== "Administrator") return;

		if (frm.doc.payment_request_type === "Outward" && frm.doc.status === "Initiated"
			&& frm.doc.reference_doctype === "Purchase Invoice") {
			frm.add_custom_button(__("Prepare AV Supplier Disbursement"), () => prepareAvDisbursement(frm));
			return;
		}
		if (frm.doc.payment_request_type !== "Inward") return;

		const name = frm.doc.name;
		const { message } = await frappe.call({
			method: avPaymentRequestApi + ".get_action",
			args: { name },
			type: "GET",
		});
		if (frm.doc.name !== name || !message) return;

		if (!message.collection) {
			if (message.can_queue) {
				frm.add_custom_button(__("Queue AV Payment Reference"),
					() => queueAvCollection(frm, "queue_reference", __("Queue AV Payment Reference")));
			}
			if (message.can_checkout) {
				frm.add_custom_button(__("Queue Sandbox Checkout"),
					() => queueAvCollection(frm, "queue_checkout", __("Queue Sandbox Checkout")));
			}
			return;
		}

		const collection = message.collection;
		const escape = frappe.utils.escape_html;
		frm.add_custom_button(__("Open AV Collection"), () => {
			frappe.set_route("Form", "AV Payment Transaction", collection.name);
		});
		if (collection.reference) {
			frm.add_custom_button(__("Show AV Payment Instructions"), () => {
				frappe.msgprint({
					title: __("AV Payment Instructions"),
					message: [
						__("Use bank payment reference {0} for this payment.", [escape(collection.reference)]),
						__("Requested amount {0} {1}", [escape(collection.currency), escape(String(collection.amount))]),
					].join("<br>"),
				});
			});
		}
		if (collection.hosted_checkout && message.can_checkout && collection.status === "Pending") {
			frm.add_custom_button(__("Show Sandbox Checkout Link"), async () => {
				const { message: url } = await frappe.call(avPaymentRequestApi + ".checkout_link", { name });
				const dialog = new frappe.ui.Dialog({
					title: __("Sandbox Checkout"),
					fields: [{ fieldname: "link", fieldtype: "HTML" }],
				});
				dialog.fields_dict.link.$wrapper.append($("<a>", {
					href: url, target: "_blank", rel: "noopener noreferrer", text: __("Open Selcom Checkout"),
				}));
				dialog.show();
			});
			if (message.can_share_checkout) {
				frm.add_custom_button(__("Create Sandbox Customer Link"), async () => {
					const { message: url } = await frappe.call(
						"av_payments_tz.core.checkout_handoff.issue_link", { name }
					);
					const dialog = new frappe.ui.Dialog({
						title: __("Sandbox Customer Link"),
						fields: [{ fieldname: "link", fieldtype: "Data", read_only: 1 }],
						primary_action_label: __("Copy"),
						primary_action: async () => {
							await navigator.clipboard.writeText(url);
							dialog.hide();
						},
					});
					dialog.show();
					dialog.set_value("link", url);
				});
			}
		}
		if (collection.hosted_checkout && collection.customer_link_active) {
			frm.add_custom_button(__("Revoke Sandbox Customer Link"), () => {
				frappe.confirm(
					__("Revoke the current AV customer link? This does not cancel the provider order."),
					async () => {
						await frappe.call("av_payments_tz.core.checkout_handoff.revoke_link", { name });
						await frm.reload_doc();
					}
				);
			});
		}
		if (collection.hosted_checkout && ["Pending", "Review"].includes(collection.status)) {
			frm.add_custom_button(__("Check Sandbox Order Status"), async () => {
				const { message: status } = await frappe.call(avPaymentRequestApi + ".checkout_status", { name });
				frappe.msgprint(__("Selcom sandbox order status is {0}.", [escape(status)]));
			});
		}
	},
});
