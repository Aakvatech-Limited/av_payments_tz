frappe.ui.form.on("Payment Request", {
	async refresh(frm) {
		if (frm.doc.docstatus !== 1 || frm.doc.payment_request_type !== "Inward") return;
		if (!frappe.user.has_role(["AV Payments Administrator", "AV Payments Operator"])) return;

		const name = frm.doc.name;
		const { message } = await frappe.call({
			method: "av_payments_tz.core.payment_request.get_action",
			args: { name },
			type: "GET",
		});
		if (frm.doc.name !== name || !message) return;

		if (message.collection) {
			const collection = message.collection;
			frm.add_custom_button(__("Open AV Collection"), () => {
				frappe.set_route("Form", "AV Payment Transaction", collection.name);
			});
			if (collection.reference) {
				frm.add_custom_button(__("Show AV Payment Instructions"), () => {
					const escape = frappe.utils.escape_html;
					frappe.msgprint({
						title: __("AV Payment Instructions"),
						message: [
							__("Use bank payment reference {0} for this payment.", [
								escape(collection.reference),
							]),
							__("Requested amount {0} {1}", [
								escape(collection.currency),
								escape(String(collection.amount)),
							]),
						].join("<br>"),
					});
				});
			}
		} else if (message.can_queue) {
			frm.add_custom_button(__("Queue AV Payment Reference"), () => {
				frappe.prompt(
					{ fieldname: "mobile", fieldtype: "Data", label: __("Payer Mobile Number"), reqd: 1 },
					async ({ mobile }) => {
						const result = await frappe.call({
							method: "av_payments_tz.core.payment_request.queue_reference",
							args: { name, mobile },
							freeze: true,
						});
						frappe.set_route("Form", "AV Payment Transaction", result.message.name);
					},
					__("Queue AV Payment Reference"),
					__("Queue")
				);
			});
		}
	},
});
