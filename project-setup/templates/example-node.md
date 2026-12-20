---
id: orders
title: Orders
module: orders
prefix: ORD
depends_on: [catalog]
emits: [notifications]
code: [src/orders/order-service.ts, src/orders/totals.ts]
tests: [test/orders/order-service.test.ts, test/orders/totals.test.ts]
spec: ['§2', '§4.1']
---
## Rules

- **ORD-001** An order has at least one line; an empty order is rejected with `EMPTY_ORDER`. → `src/orders/order-service.ts#createOrder`
- **ORD-002** The order total is the sum of line price x quantity, rounded once at the end to 2 decimals. → `src/orders/totals.ts#computeTotal`
- **ORD-003** Unit prices are copied from the catalog at creation time; later catalog changes do not alter an existing order. → `src/orders/order-service.ts#snapshotPrices`
- **ORD-004** Only `pending` orders can be cancelled; cancelling a `shipped` order returns `NOT_CANCELLABLE`. → `src/orders/order-service.ts#cancelOrder`
- ~~ORD-005~~ (removed on 2027-01-10: free-shipping threshold moved to the shipping node)

## Integrations

- → catalog: reads current prices and availability of each item.
- ⇢ notifications (event order.created / order.cancelled): confirmation message to the customer.

## Divergences and open questions

- The spec (§4.1) says totals round per line; the code rounds once at the end (ORD-002). Which one wins is open (ledger `decision`).

## History

- 2027-01-10 · ORD-005 removed (F02-007)
- 2027-01-03 · created from spec and code (a1b2c3d)
