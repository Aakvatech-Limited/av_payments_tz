# Share a Selcom sandbox checkout link

This flow uses AV Payments TZ with Frappe and ERPNext v16 and Python 3.14. Install ERPNext before AV Payments TZ. Use an approved Selcom sandbox merchant and a public HTTPS ERPNext test site.

## Set up

1. The site administrator sets `host_name` to the public HTTPS site origin, for example `https://erp-test.example.com`. Configure `selcom_sandbox_api_hosts` and `selcom_sandbox_checkout_hosts` with the exact approved sandbox hostnames.
2. The AV Payments Administrator enables the Selcom provider and adds a Sandbox provider configuration for the company and TZS. Enter the merchant ID and save the provider-issued key and secret in the encrypted credential fields. Select **Initiate Checkout**.
3. In **AV Payments Settings**, select **Sandbox**, enable operations and turn on **Enable Native Payment Requests**, **Enable Sandbox Hosted Checkout**, and **Enable Sandbox Customer Checkout Links**. Only the last setting is new. It defaults off on fresh and upgraded sites.

## Create a link

1. As an AV Payments Administrator or Operator with access to the company, Payment Request and source, open a submitted inward **Payment Request** against a Sales Invoice or Sales Order. Use a request without an ERPNext gateway and with the payer email set.
2. Choose **Queue Sandbox Checkout**, enter the payer's mobile number and wait for the AV Payment Transaction to reach **Pending**. The amount comes from ERPNext.
3. Return to the Payment Request and choose **Create Sandbox Customer Link**. Copy the link and share it with the intended sandbox tester. Open it in a signed-out browser, choose **Continue to sandbox checkout**, and verify the destination is the approved Selcom sandbox with the expected order amount.
4. The tester can choose **Check sandbox order status** on the AV page. The page returns only a coarse provider-verified state and never displays the order reference, amount, payer or merchant credentials. A completed provider state explicitly says that ERPNext settlement is not yet confirmed.
5. Staff can use **Check Sandbox Order Status** on the Payment Request. Use **Revoke Sandbox Customer Link** to invalidate the current AV link. Revocation does not cancel an order already created at the provider. The handoff, status enquiries and revocation leave Payment Requests, Payment Entries and settlement unchanged.

## Replace or suspend links

Each link lets its holder open the provider's sandbox order and request its coarse status until the order expires. Keep it within the intended test audience. Creating a replacement link invalidates the previous AV link for the same order, with the original expiry still in force. If the browser refreshes after removing the token from its address bar, open the original link again.

Turn off **Enable Sandbox Customer Checkout Links** to suspend AV handoffs. Re-enabling it allows still-current and unexpired links to resolve again unless staff revoked them. Provider pages already opened follow the provider's own expiry and cancellation rules. A paid, cancelled, changed or expired request displays an unavailable link; staff should review it in ERPNext before preparing another order.
