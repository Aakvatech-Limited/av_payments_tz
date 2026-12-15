const checkoutStatus = document.getElementById("checkout-status");
const unavailableStatus = checkoutStatus.textContent;

function readCheckoutLink() {
	const token = window.location.hash.slice(1);
	const valid = /^[A-Za-z0-9_-]{43}$/.test(token);
	document.getElementById("checkout-token").value = valid ? token : "";
	document.getElementById("checkout-continue").disabled = !valid;
	checkoutStatus.textContent = valid
		? "Continue to the payment provider to try this sandbox order."
		: unavailableStatus;
	if (valid) {
		window.history.replaceState(null, "", window.location.pathname);
	}
}

readCheckoutLink();
window.addEventListener("hashchange", readCheckoutLink);
