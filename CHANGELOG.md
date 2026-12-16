# Changelog

## [0.3.0] - 2026-12-16

Line images are claimed. **Breaking for deployments** (floors, backfill); the
API is unchanged (`docs/schema.json` has no diff).

- **Fix: a placed order's picture dangled when the listing let go.**
  `CartLine.image` and `OrderLine.image` snapshot the resolver's image; when
  that is a CDN ref (`<kind>/<64 hex>`) nothing told the CDN a line held it, so
  its collector could reap the media once the source released it. Both are now
  `CdnRefField` (stapel-core 0.105) and each line claims its ref by
  construction under the frozen keys `orders/cart_line/<id>` and
  `orders/order_line/<id>`. A cart line holds the ref until it is deleted
  (quantity 0, removal, clear, purge, checkout, merge drop); an order line
  holds it for the life of the order. A URL snapshot is not a ref and claims
  nothing. No write path used `QuerySet.update` on `image`; a bare update is now
  refused (`UntrackedCdnRefWrite`).
- **Migration `0005_cdn_ref_fields`**: two `AlterField`, no DDL (`sqlmigrate`
  prints `-- (no-op)` on PostgreSQL 16; `max_length=500` already holds a ref,
  so no column is widened).
- **Floors**: `stapel-core>=0.105.0,<1.0`; test extra `stapel-cdn>=0.33.0,<1.0`;
  `cdn_claim_proof = "require"` in the pytest config.
- **Tests**: `tests/test_cdn_claims.py` proves survival at TTL + 1 h for cart
  and order lines, release on remove/clear/purge/refreshed snapshot/order
  delete, the merge path, the pinned keys and the refused bare update; all red
  against 0.2.2.
- `docs/errors.json` regenerated under stapel-core 0.105.0 (core's
  `error.403.delegation_scope`).
- **Upgrade (hosts running the CDN)**: pause the CDN sweep, deploy, run
  `manage.py cdn_claims_sync --json`, run it again and check `added: 0`, verify
  `manage.py cdn_sweep_unclaimed --dry-run --as-of +49h --json` lists none of
  the refs your order lines hold, restore the sweep. Details in MODULE.md.

## [0.2.2] — 2026-11-20

Patch. No migration. Requires stapel-core 0.99.3.

- **Contract profile 2:** `docs/schema.v2.json` beside the unchanged-profile
  `docs/schema.json`, for a native client generator; `make contract-check`
  runs in CI.
- `errors.json` regenerated under stapel-core 0.99.3 (`error.429.rate_limit`
  text and params, `param_types`, core's `error.400.too_many_ids`).
- Gates: `tests/test_contract_profile2.py` on stapel-tools 0.84.0's
  `contract_gates` (profile 2 of the same surface, bound codes from
  `errors.json`, every example valid, no dead `@action` declaration).

All notable changes to stapel-orders are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Pre-1.0 semver: **minor = breaking**, patch = compatible.

## [0.2.1] — 2026-11-13

### Fixed
- `GET /cart/` answers a visitor with no session (no guest identity yet)
  with 200 and the empty cart (`id: null`, no lines) instead of 401, so a
  storefront's cart page and badge load for a first-time visitor. No cart row
  is created. The response is the same one a guest gets before its first add.
  Every write (`DELETE /cart/`, lines, quote, checkout) still needs a session.

## [0.2.0] — 2026-11-13

Checkout seams for commerce companions (promotions, delivery, inventory).
With nothing registered, behaviour and API output are those of 0.1.0 plus
additive fields.

### Breaking (pre-1.0 minor)
- The `mock` payment provider no longer emits `payment.completed`; it emits
  `orders.payment.completed` (`simulated: true`). Anything that listened to
  the mock's `payment.completed` must read `orders.payment.completed` or
  `orders.order.paid`. A host `PAYMENT` provider should do the same (see
  Deprecated).
- Orders no longer subscribes to `payment.completed` / `user.merged` with a
  `schema=`: next to stapel-billing, billing's own schema is the only one in
  force for `payment.completed`.
- Checkout-hook `commit` payloads send `user_id: null` for a guest (the
  acting account is in the new `actor_id`); `release` gains `user_id`.
- Migrations `0002`–`0004` add tables and columns (`OrderAdjustment`,
  `CheckoutHookState`, status `refunded`, `address_from_delivery`); run
  `migrate`.
- Upgrading a service that runs stapel-orders 0.1.0 with
  `STAPEL_ORDERS["PAYMENT"] = "mock"` next to stapel-billing to
  stapel-core 0.96 refuses every checkout; upgrade orders to 0.2.0 first or
  together with core.

### Added
- **`ADJUSTERS`** merge registry (`{name: {"quote", "order"}}`, empty by
  default) and the contract `schemas/functions/adjusters.json`: adjusters
  run in order, each seeing the adjustments before it and the client's
  opaque `context`; `total = max(0, subtotal + adjustments)`. An error
  refuses checkout with its key (`error.<4xx>.*` keeps its status, else
  409); an unanswered or malformed adjuster is
  `error.503.adjuster_unavailable` (fail closed).
- **`POST cart/quote/`** (`CartQuoteRequest` → `CartQuoteResponse`: the
  cart plus `adjustments` and `errors`, never failing on an adjuster's
  refusal); swap key `STAPEL_ORDERS_QUOTE_PRESENTER`.
- **`context`** on `CheckoutRequest` (opaque object, ≤ 8 KB) passed to every
  adjuster and hook; checkout re-quotes inside its transaction.
- Optional **`expected_total`** on `CheckoutRequest`: a re-quoted total that
  differs refuses with `error.409.total_changed` (`params.total`,
  `params.quote` = the fresh quote) before any checkout hook reserves.
- **`OrderAdjustment`** snapshot rows; `adjustments` on `OrderResponse`
  (kind, code, label, signed amount, line_index); in the GDPR export and the
  admin.
- **`CHECKOUT_HOOKS`** merge registry and the contracts
  `schemas/functions/checkout_hooks.{reserve,commit,release}.json`: reserve
  before the order row is written (refusal or silence refuses: fail
  closed), commit after the order commits, release on a failed checkout and
  on cancel; idempotent on `(attempt_key, name)`. `CheckoutHookState` rows
  are written durably before reserve, so the hook sweep
  (`stapel_orders.beat.sweep_checkout_hooks`, every 5 min, and `manage.py
  sweep_checkout_hooks`) retries unanswered commits/releases and releases
  orphans after `CHECKOUT_HOOK_ORPHAN_SECONDS` (900).
- `orders.order.placed` carries `attempt_key` (the checkout idempotency key
  as a lowercase hyphenated UUID; optional in the schema), so a companion
  finds its checkout-hook intent from the fact.
- `CartLine.attrs`: resolver fields beyond the purchasables contract
  (scalars, ≤ 32), handed to adjusters and hooks as `lines[].attrs`, and
  shown on every cart line of the API (`CartLine.attrs`, always present,
  `{}` when none) so a client quotes delivery with the same values. Order
  lines do not snapshot attrs.
- Settings `MAX_ADJUSTMENTS` (20, part of the E005 money proof) and
  `CHECKOUT_HOOK_ORPHAN_SECONDS`; checks E006 / E007 (malformed entries),
  W003 (an adjuster or hook Function unreachable here).
- Error keys `error.409.checkout_hook_refused`,
  `error.409.checkout_attempt_conflict`, `error.503.adjuster_unavailable`,
  `error.503.checkout_hook_unavailable`.
- Migration `0002_checkout_seams`. Tests run on PostgreSQL when
  `STAPEL_ORDERS_TEST_PG` is set (real-lock concurrency proofs in
  `tests/test_checkout_hooks_pg.py`).
- `docs/CONTRACT-DELTAS.md`: where the brick-wave spec was silent, the
  reading built here.
- **Refund**: `POST orders/<id>/refund/` (staff, `OrderRefundRequest
  {reason?}`) and `services.orders.refund_order` refund a paid order in full
  (partial refunds are not built). New order status `refunded` (migration
  `0003_order_refunded`), `payment_status` → `refunded`, fact
  **`orders.order.refunded`** `{order_id, attempt_key?, user_id | null,
  total, currency}`, notification `orders.refunded`, checkout hooks released
  with reason `cancelled` once. `PaymentProvider.refund(order, emit)` (`none`
  and `mock` succeed; the default refuses → `error.409.refund_unsupported`);
  `error.409.order_not_refundable` for an unpaid order. Idempotent; a
  cancelled order is not refundable.
- Fact **`orders.payment.completed`** `{reference_type: "order",
  reference_key, amount, currency, provider_ref, user_id | null, simulated}`
  (`schemas/emits/`): what the `PAYMENT` providers registered in orders emit;
  the payment consumer reads it and billing's `payment.completed` alike.

### Changed
- **`actor_id` on every seam payload; `user_id` null for a guest on all of
  them.** Adjuster requests, `reserve`, `commit`, `release` and
  `orders.order.placed` carry `actor_id` (the acting account id, guest or
  not). `user_id` is null for a guest on quote, reserve, commit and release
  (commit used to send the guest's id; release gains `user_id`).
  `orders.order.placed.user_id` keeps the stored account id. The new
  properties are optional in the schemas.
- **With a `delivery` key in the checkout `context` the delivery companion's
  address is authoritative.** `shipping_address` stays required and keeps
  orders' shape rules; it is stored as the shopper's copy and never compared
  with the companion's. New `OrderResponse.address_from_delivery` (bool;
  `Order.address_from_delivery`, migration `0004`) says so. A missing address
  is `error.400.shipping_address_required` (field `shipping_address`).
  `Order.shipping_method` is taken from the first `shipping` adjustment's
  `code` when one exists (the client's value otherwise).

### Fixed
- **A staggered replay of one attempt key released a live order's
  companions.** A twin that read a hook row as `pending` while the first
  order transaction was open wrote that state back after it committed; the
  orphan sweep then released the order's stock, shipment and promotion use.
  Hook-row states now move only by conditional UPDATE over one table
  (`services.hooks.ROW_TRANSITIONS`, `move()`); `placed`/`committed` →
  `pending` is not an edge; `checkout_failed`/`orphaned` are claimed only
  from `pending`; the sweep re-checks an orphan under `FOR UPDATE` and adopts
  a pending row whose attempt key has an order instead of releasing it
  (sweep counts gain `adopted`). An unanswered release after a failed
  checkout stays `releasing` and is retried by the sweep; a retry of the key
  finishes it first or refuses 503.
- **A checkout refused before the reserve step left `pending` hook rows**,
  and the sweep later sent orphan releases for pairs never reserved. Rows
  this attempt wrote but sent no reserve for are closed (`released`) without
  a companion call.
- **A replay twin could get `error.400.cart_empty` instead of its order**
  when the first submit committed between the twin's replay check and its
  cart read. A refusal before the cart lock (empty cart, resolver
  unavailable, a hook row refused) now re-checks the attempt key behind the
  cart lock first: a twin always gets the order.
- **`PAYMENT="mock"` next to stapel-billing refused every checkout**
  (`payment.completed violates schema: 'user_id' is a required property`).
  `payment.completed` is billing's fact with billing's shape; the mock
  emitted it with orders' shape. The mock now emits
  `orders.payment.completed` (`simulated: true`, `user_id` null for a guest)
  and orders never emits `payment.completed`.
- **Orders' consumer schemas replaced their owners' emit schemas.**
  `on_action(..., schema=)` for `payment.completed` and `user.merged` wrote
  orders' consumer-side copy into the one per-name registry the emitter is
  validated against; with core's autoload running first (taskstore listed
  before orders), billing's own `payment.completed` was refused
  (`'reference_type' is a required property`). Consumers now subscribe
  without a schema and read tolerantly; `tests/test_fact_schemas.py` fails
  when a consumed fact's schema reaches the registry or when orders emits a
  fact it does not declare or that does not match its file.

### Deprecated
- A host `PAYMENT` provider emitting `payment.completed` for an order: emit
  `orders.payment.completed` (`stapel_orders.payment.payment_completed_payload`).
  The consumer still reads `payment.completed` with `reference_type ==
  "order"` (billing ask B1), but next to billing that name carries billing's
  schema and such an emit is refused. Consumers that watched the mock's
  `payment.completed` read `orders.payment.completed` or `orders.order.paid`.

## [0.1.0]

First release: cart, checkout and orders over opaque purchasables.

### Added
- **Purchasable registry** (`PURCHASABLE_TYPES`, merge-over-builtins, empty
  by default; `register_purchasable_type()`), and the keyed-batch resolver
  contract `schemas/functions/purchasables.json`, validated on every reply.
  An unreachable or malformed resolver answers 503, never a guess.
- **Cart** keyed on `request.user` (a guest account is a user): snapshot
  lines, one currency per cart, `MAX_LINE_QUANTITY` (999) and
  `MAX_LINES_PER_CART` (100) caps, `select_for_update` on every write with a
  unique `(cart, type, key)` backstop. `GET cart/` makes zero comm calls.
- **`user.merged`**: the guest cart joins the account's (same pair summed and
  capped, another currency dropped), guest orders follow.
- **Checkout** (`POST checkout/`): re-prices every line, refuses
  price/availability/currency drift with the refreshed cart in
  `params.cart` after committing the new snapshot, idempotent on
  `idempotency_key` (replay = 200, same order), `CHECKOUT_REQUIRES_ACCOUNT`
  (default on).
- **Orders**: FSM table (`fsm.TRANSITIONS`), buyer cancel
  (`OWNER_CANCELLABLE_STATUSES`), staff transitions, anchor-paginated
  history, human order numbers.
- **Events**: `orders.order.placed` (with lines, no PII),
  `orders.order.status_changed`, `orders.order.paid`, all inside
  `mutate_and_emit`; `orders.cart.changed` realtime signal.
- **Payment seam** `PAYMENT` = `none` | `mock` | registered provider; the
  `payment.completed` consumer is the only path to `paid`, and a mismatching
  amount or currency sends the order to `needs_review`.
- **Functions**: `orders.order.status`, `orders.orders_export`,
  `orders.cart.count`.
- **GDPR owner** `orders` (`account`): carts deleted, orders pseudonymized,
  amounts kept.
- **Checks**: E001 (nothing to sell), E003 (malformed type), W001
  (unreachable resolver), E002/W002 (`PAYMENT="mock"` outside/inside the
  prototype stage), E004 (unknown provider), E005 (money bounds vs columns).
- Admin (transition actions through the service), `purge_carts` beat entry
  and management command, contract triad, capabilities, llms.txt, README.
