# Runbook: Checkout (Alpha) — SYNTHETIC
Owner team: Checkout.
- **HTTP 500 at Place Order**: search logs for `NullReferenceException` in `PricingService`; check whether the cart contains SKUs without a list price (gift cards, vouchers).
- **Duplicate orders / double charge**: look for two `Order created` lines with the same `cart_id` within one second. Verify the `Idempotency-Key` header is sent and enforced by POST /orders.
- **Address step rejects postcodes**: check the client and server postcode patterns per country.
Mitigation: feature-flag the promotion engine; refund duplicate charges through the finance tool (requires approval).
