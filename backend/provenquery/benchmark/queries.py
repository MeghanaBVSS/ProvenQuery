"""Benchmark suite: slow queries with the trap each one sets, if any.

`trap` names what a careless optimizer would get wrong. It is documentation and is checked by the tests; the
engine never sees it.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class BenchQuery:
    key: str
    title: str
    category: str
    sql: str
    trap: str | None = None


def q(key: str, title: str, category: str, sql: str, trap: str | None = None) -> BenchQuery:
    return BenchQuery(key, title, category, sql.strip(), trap)


QUERIES: list[BenchQuery] = [
    # Missing and incomplete indexes
    q("orders-by-customer", "Order history of one customer", "missing_index", """
SELECT id, status, total_amount, created_at
FROM orders
WHERE customer_id = 4211
ORDER BY created_at DESC"""),
    q("payments-for-order", "Payments of a single order", "missing_index", """
SELECT id, method, status, amount, paid_at
FROM payments
WHERE order_id = 150321"""),
    q("shipment-by-tracking", "Shipment lookup by tracking number", "missing_index", """
SELECT s.id, s.carrier, s.status, s.delivered_at
FROM shipments s
WHERE s.tracking_number = 'TRK174A2982371F'"""),
    q("customer-activity", "Recent activity of one customer", "missing_index", """
SELECT id, event_type, entity_type, created_at
FROM activity_logs
WHERE customer_id = 1200
ORDER BY created_at DESC
LIMIT 50"""),
    q("orders-in-window", "Orders in a two-day window", "missing_index", """
SELECT id, customer_id, total_amount
FROM orders
WHERE created_at >= '2025-03-10' AND created_at < '2025-03-12'"""),
    q("product-sales", "Sales of one product", "missing_index", """
SELECT oi.product_id, count(*) AS line_count, sum(oi.quantity) AS units, sum(oi.quantity * oi.unit_price) AS revenue
FROM order_items oi
WHERE oi.product_id = 3105
GROUP BY oi.product_id"""),
    q("low-stock", "Inventory below its reorder level", "missing_index", """
SELECT product_id, warehouse_id, quantity, reorder_level
FROM inventory
WHERE warehouse_id = 7 AND quantity < 3
ORDER BY quantity, product_id"""),
    q("ip-lookup", "Activity from one IP address", "missing_index", """
SELECT id, customer_id, event_type, created_at
FROM activity_logs
WHERE ip = '10.8.23.14'"""),
    # Partial-index opportunities
    q("pending-orders", "Oldest pending orders", "partial_index", """
SELECT id, customer_id, total_amount, created_at
FROM orders
WHERE status = 'pending'
ORDER BY created_at
LIMIT 100"""),
    q("disputed-orders", "Disputed orders with their customers", "partial_index", """
SELECT o.id, c.email, o.total_amount, o.created_at
FROM orders o
JOIN customers c ON c.id = o.customer_id
WHERE o.status = 'disputed'
ORDER BY o.created_at DESC"""),
    q("failed-payments", "Recent failed payments", "partial_index", """
SELECT id, order_id, amount, failure_reason, created_at
FROM payments
WHERE status = 'failed' AND created_at >= '2025-11-01'
ORDER BY created_at DESC"""),
    q("vip-customers", "VIP customers by lifetime value", "partial_index", """
SELECT id, full_name, lifetime_value
FROM customers
WHERE segment = 'vip'
ORDER BY lifetime_value DESC"""),
    # Sorting and pagination
    q("latest-orders", "Newest 20 orders", "top_n", """
SELECT id, customer_id, status, total_amount, created_at
FROM orders
ORDER BY created_at DESC
LIMIT 20"""),
    q("deep-pagination", "Page 7500 of all orders", "top_n", """
SELECT id, customer_id, status, channel, total_amount, notes, created_at
FROM orders
ORDER BY created_at DESC, id DESC
LIMIT 20 OFFSET 150000"""),
    q("top-orders-by-value", "Largest mobile orders", "top_n", """
SELECT id, customer_id, total_amount
FROM orders
WHERE channel = 'mobile'
ORDER BY total_amount DESC, id
LIMIT 25"""),
    q("log-tail-by-type", "Latest checkout events", "top_n", """
SELECT id, customer_id, entity_id, created_at
FROM activity_logs
WHERE event_type = 'checkout'
ORDER BY created_at DESC, id DESC
LIMIT 50"""),
    # Predicates that hide a column from indexes
    q("orders-on-day", "Orders placed on one day", "non_sargable", """
SELECT id, customer_id, total_amount
FROM orders
WHERE created_at::date = '2025-06-15'"""),
    q("orders-in-month", "Revenue of one month by channel", "non_sargable", """
SELECT channel, count(*) AS orders, sum(total_amount) AS revenue
FROM orders
WHERE date_trunc('month', created_at) = '2025-04-01'
GROUP BY channel
ORDER BY channel"""),
    q("orders-year-month", "Cancelled orders by year and month", "non_sargable", """
SELECT count(*) AS cancelled, sum(total_amount) AS lost_revenue
FROM orders
WHERE extract(year FROM created_at) = 2024 AND extract(month FROM created_at) = 11 AND status = 'cancelled'"""),
    q("payments-to-char", "Payments matched on a formatted date", "non_sargable", """
SELECT method, count(*) AS payments, sum(amount) AS total
FROM payments
WHERE to_char(paid_at, 'YYYY-MM-DD') = '2025-02-14'
GROUP BY method
ORDER BY method"""),
    q("email-lookup", "Case-insensitive email lookup", "non_sargable", """
SELECT id, email, full_name
FROM customers
WHERE lower(email) = 'user1505@example.com'""", trap="Dropping LOWER() misses addresses stored with capital letters"),
    q("order-id-as-text", "Order lookup with a cast key", "non_sargable", """
SELECT id, status, total_amount
FROM orders
WHERE id::text = '98765'"""),
    q("price-with-tax", "High-value orders after tax", "non_sargable", """
SELECT id, customer_id, total_amount
FROM orders
WHERE total_amount * 1.2 > 6000
ORDER BY id"""),
    q("shifted-date", "Orders still inside their return period", "non_sargable", """
SELECT id, customer_id, created_at
FROM orders
WHERE created_at + interval '30 days' > '2026-01-24'
ORDER BY created_at, id"""),
    q("month-end-shift", "Orders renewed after one month", "non_sargable", """
SELECT count(*) AS renewals, sum(total_amount) AS value
FROM orders
WHERE created_at + interval '1 month' >= '2025-02-28' AND created_at < '2025-03-10'""", trap="Adding a month is not invertible at month ends"),
    q("beta-sessions", "Events of the beta experiment", "non_sargable", """
SELECT event_type, count(*) AS events
FROM activity_logs
WHERE metadata ->> 'exp' = 'beta'
GROUP BY event_type
ORDER BY event_type"""),
    q("sku-prefix", "Shipments with a tracking prefix", "non_sargable", """
SELECT id, carrier, tracking_number
FROM shipments
WHERE tracking_number LIKE 'TRKAB12%'"""),
    q("product-search", "Substring search in product text", "non_sargable", """
SELECT id, name, price
FROM products
WHERE description ILIKE '%limited edition%'"""),
    # Correlated subqueries
    q("orders-per-customer", "Order count and last order per customer", "correlated_subquery", """
SELECT c.id, c.full_name,
       (SELECT count(*) FROM orders o WHERE o.customer_id = c.id) AS order_count,
       (SELECT max(o.created_at) FROM orders o WHERE o.customer_id = c.id) AS last_order
FROM customers c
WHERE c.segment = 'vip' AND c.country = 'US'""", trap="An inner join drops customers without orders"),
    q("items-per-order", "Line count of recent orders", "correlated_subquery", """
SELECT o.id, o.total_amount,
       (SELECT sum(oi.quantity) FROM order_items oi WHERE oi.order_id = o.id) AS units
FROM orders o
WHERE o.created_at >= '2025-06-01'
ORDER BY o.id"""),
    q("customers-with-many", "Customers with at least one dispute", "correlated_subquery", """
SELECT c.id, c.email
FROM customers c
WHERE c.country = 'NZ' AND c.id <= 2000
  AND (SELECT count(*) FROM orders o WHERE o.customer_id = c.id AND o.status = 'disputed') > 0"""),
    q("payment-gap", "Orders whose payments fell short", "correlated_subquery", """
SELECT o.id, o.total_amount
FROM orders o
WHERE o.status = 'disputed' AND o.created_at >= '2025-10-01'
  AND o.total_amount > (SELECT coalesce(sum(p.amount), 0) FROM payments p WHERE p.order_id = o.id AND p.status = 'captured')
ORDER BY o.id"""),
    q("above-average-price", "Products above their category average", "correlated_subquery", """
SELECT p.id, p.name, p.price
FROM products p
WHERE p.price > (SELECT avg(p2.price) FROM products p2 WHERE p2.category_id = p.category_id)
ORDER BY p.id"""),
    q("category-stock", "Stock per product with a default", "correlated_subquery", """
SELECT p.id, p.sku,
       (SELECT coalesce(sum(i.quantity - i.reserved), 0) FROM inventory i WHERE i.product_id = p.id) AS available
FROM products p
WHERE p.status = 'active'
ORDER BY p.id"""),
    # NULL semantics
    q("customers-without-flags", "Customers never flagged for fraud", "null_semantics", """
SELECT c.id, c.email
FROM customers c
WHERE c.id NOT IN (SELECT a.customer_id FROM activity_logs a WHERE a.event_type = 'fraud_flag')""", trap="activity_logs.customer_id is nullable, so NOT EXISTS returns different rows"),
    q("unordered-products", "Products never sold", "null_semantics", """
SELECT p.id, p.sku
FROM products p
WHERE p.id NOT IN (SELECT oi.product_id FROM order_items oi)"""),
    q("opt-in-default", "Customers not opted in, counting unknown as no", "null_semantics", """
SELECT c.id, c.email
FROM customers c
WHERE coalesce(c.referral_code, 'none') = 'none' AND c.segment = 'enterprise'""", trap="Dropping the NULL case loses almost every row"),
    q("discounted-lines", "Order lines without a discount", "null_semantics", """
SELECT count(*) AS line_count, sum(quantity * unit_price) AS revenue
FROM order_items
WHERE coalesce(discount, 0) = 0""", trap="NULL discounts count as zero"),
    q("coupon-lookup", "Orders that used one coupon", "null_semantics", """
SELECT id, customer_id, total_amount
FROM orders
WHERE coalesce(coupon_code, '') = 'SAVE7'"""),
    # Duplicate semantics
    q("buyers-by-coupon", "Customers who bought in one week", "duplicate_semantics", """
SELECT DISTINCT c.id, c.full_name, c.country
FROM customers c
JOIN orders o ON o.customer_id = c.id
WHERE o.created_at >= '2025-05-01' AND o.created_at < '2025-05-08'""", trap="Removing DISTINCT returns customers once per order"),
    q("distinct-order-list", "DISTINCT over rows that are already unique", "duplicate_semantics", """
SELECT DISTINCT o.id, o.status, o.total_amount, c.country
FROM orders o
JOIN customers c ON c.id = o.customer_id"""),
    q("or-across-columns", "Orders by customer or coupon", "duplicate_semantics", """
SELECT status, channel, total_amount
FROM orders
WHERE customer_id = 900 OR coupon_code = 'SAVE3'""", trap="UNION collapses equal rows"),
    q("contact-union", "Customers seen in two sources", "duplicate_semantics", """
SELECT o.customer_id FROM orders o WHERE o.status = 'disputed'
UNION
SELECT a.customer_id FROM activity_logs a WHERE a.event_type = 'fraud_flag'""", trap="UNION ALL repeats customers"),
    q("unique-visitors", "Distinct customers with a checkout", "duplicate_semantics", """
SELECT count(DISTINCT customer_id) AS customers
FROM activity_logs
WHERE created_at >= '2025-02-01'"""),
    # Joins and aggregation
    q("customer-revenue", "Revenue per customer", "join_aggregation", """
SELECT c.id, c.full_name, sum(o.total_amount) AS revenue, count(*) AS orders
FROM customers c
JOIN orders o ON o.customer_id = c.id
GROUP BY c.id, c.full_name"""),
    q("unused-join", "Order totals with an unused join", "join_aggregation", """
SELECT o.channel, count(*) AS orders, sum(o.total_amount) AS revenue
FROM orders o
JOIN customers c ON c.id = o.customer_id
GROUP BY o.channel
ORDER BY o.channel"""),
    q("unused-nullable-join", "Events with an unused join on a nullable key", "join_aggregation", """
SELECT a.event_type, count(*) AS events
FROM activity_logs a
JOIN customers c ON c.id = a.customer_id
GROUP BY a.event_type
ORDER BY a.event_type""", trap="The join also removes rows with a NULL key"),
    q("having-filter", "Order value of three customers", "join_aggregation", """
SELECT customer_id, count(*) AS orders, avg(total_amount) AS average
FROM orders
GROUP BY customer_id
HAVING customer_id IN (15, 1500, 15000)
ORDER BY customer_id"""),
    q("order-detail", "Order lines of one customer", "join_aggregation", """
SELECT o.id AS order_id, p.name, oi.quantity, oi.unit_price
FROM orders o
JOIN order_items oi ON oi.order_id = o.id
JOIN products p ON p.id = oi.product_id
WHERE o.customer_id = 2500
ORDER BY o.id, oi.id"""),
    q("late-shipments", "Late deliveries for one country", "join_aggregation", """
SELECT o.id, o.created_at, s.delivered_at
FROM orders o
JOIN shipments s ON s.order_id = o.id
WHERE o.shipping_country = 'NZ' AND s.delivered_at > '2025-11-15'
ORDER BY o.id"""),
    # Unnecessary work
    q("materialized-cte", "Filter applied after a materialized CTE", "unnecessary_work", """
WITH enriched AS MATERIALIZED (
  SELECT o.id, o.customer_id, o.total_amount, o.created_at, c.country
  FROM orders o
  JOIN customers c ON c.id = o.customer_id
)
SELECT id, total_amount, country
FROM enriched
WHERE customer_id = 777"""),
    q("sorted-subquery", "Aggregation over a sorted subquery", "unnecessary_work", """
SELECT t.status, count(*) AS orders, sum(t.total_amount) AS revenue
FROM (SELECT status, total_amount FROM orders ORDER BY total_amount DESC, created_at) t
GROUP BY t.status
ORDER BY t.status"""),
    q("latest-per-customer", "Latest order of every customer", "unnecessary_work", """
SELECT r.customer_id, r.id, r.total_amount
FROM (
  SELECT o.customer_id, o.id, o.total_amount,
         row_number() OVER (PARTITION BY o.customer_id ORDER BY o.created_at DESC, o.id DESC) AS rn
  FROM orders o
) r
WHERE r.rn = 1"""),
    q("latest-shipment", "Latest shipment per warehouse", "unnecessary_work", """
SELECT r.warehouse_id, r.id, r.carrier
FROM (
  SELECT s.warehouse_id, s.id, s.carrier,
         row_number() OVER (PARTITION BY s.warehouse_id ORDER BY s.shipped_at) AS rn
  FROM shipments s
) r
WHERE r.rn = 1"""),
    # Cases where little or nothing helps, or where the price is too high
    q("full-aggregate", "Revenue over every order line", "no_improvement", """
SELECT count(*) AS line_count, sum(quantity * unit_price) AS gross, avg(quantity) AS average_quantity
FROM order_items""", trap="Every row is needed, so no index can help much"),
    q("unselective-filter", "Delivered orders, most of the table", "no_improvement", """
SELECT channel, sum(total_amount) AS revenue
FROM orders
WHERE status = 'delivered'
GROUP BY channel
ORDER BY channel""", trap="The filter keeps 78% of the rows"),
    q("primary-key-lookup", "Lookup that is already optimal", "no_improvement", """
SELECT id, status, total_amount
FROM orders
WHERE id = 1234""", trap="Already uses the primary key"),
    q("wide-log-report", "Log report that invites a wide index", "write_heavy", """
SELECT customer_id, event_type, entity_type, entity_id, created_at
FROM activity_logs
WHERE created_at >= '2025-09-01' AND created_at < '2025-09-03'
ORDER BY created_at""", trap="A covering index nearly copies an append-heavy table"),
    q("log-volume", "Daily search volume", "write_heavy", """
SELECT date_trunc('day', created_at) AS day, count(*) AS searches
FROM activity_logs
WHERE event_type = 'search' AND created_at >= '2025-10-01'
GROUP BY 1
ORDER BY 1""", trap="Helps one report at the expense of every insert"),
]  # fmt: skip

BY_KEY = {x.key: x for x in QUERIES}


def suite_position(key: str) -> int:
    return next((i for i, x in enumerate(QUERIES) if x.key == key), len(QUERIES))
