const checkoutToken = window.location.hash.slice(1);
if (/^[A-Za-z0-9_-]{43}$/.test(checkoutToken)) {
	window.history.replaceState(null, "", window.location.pathname);
	document.getElementById("checkout-token").value = checkoutToken;
	document.getElementById("checkout-status").textContent =
		"Continue to the payment provider to try this sandbox order.";
	document.getElementById("checkout-continue").disabled = false;
}
