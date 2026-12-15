const checkoutStatus = document.getElementById("checkout-status");
const unavailableStatus = checkoutStatus.textContent;
const checkoutButton = document.getElementById("checkout-continue");
const statusButton = document.getElementById("checkout-check-status");
const csrfToken = document.getElementById("checkout-csrf-token").value;
let checkoutToken = "";

function readCheckoutLink() {
	const token = window.location.hash.slice(1);
	const valid = /^[A-Za-z0-9_-]{43}$/.test(token);
	checkoutToken = valid ? token : "";
	document.getElementById("checkout-token").value = valid ? token : "";
	checkoutButton.disabled = !valid;
	statusButton.disabled = !valid;
	checkoutStatus.textContent = valid
		? "Continue to the payment provider to try this sandbox order."
		: unavailableStatus;
	if (valid) {
		window.history.replaceState(null, "", window.location.pathname);
	}
}

async function checkCheckoutStatus() {
	if (!checkoutToken) return;
	statusButton.disabled = true;
	checkoutStatus.textContent = "Checking the sandbox order with the payment provider…";
	try {
		const body = new URLSearchParams({ token: checkoutToken, csrf_token: csrfToken });
		const response = await fetch(
			"/api/method/av_payments_tz.core.checkout_handoff.checkout_status",
			{
				method: "POST",
				credentials: "same-origin",
				headers: {
					"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
					"X-Frappe-CSRF-Token": csrfToken,
				},
				body,
			}
		);
		const payload = await response.json();
		if (!response.ok || !payload.message || !payload.message.message) throw new Error("status unavailable");
		checkoutStatus.textContent = payload.message.message;
		checkoutStatus.dataset.state = payload.message.state;
	} catch {
		checkoutStatus.textContent = "Checkout status is unavailable. Ask the sender to review the Payment Request.";
		checkoutStatus.dataset.state = "unavailable";
	} finally {
		statusButton.disabled = !checkoutToken;
	}
}

readCheckoutLink();
window.addEventListener("hashchange", readCheckoutLink);
statusButton.addEventListener("click", checkCheckoutStatus);
