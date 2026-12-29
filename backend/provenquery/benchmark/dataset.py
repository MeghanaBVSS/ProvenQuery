"""Deterministic synthetic e-commerce dataset.

Every table is generated server-side in one session with a fixed seed, no parallelism and no reference to
the current time, so a given size always yields the same rows on the same PostgreSQL major version.
"""

import hashlib
import time
from dataclasses import dataclass

import psycopg

SEED = 0.4217


@dataclass(frozen=True)
class Size:
    customers: int
    products: int
    orders: int
    logs: int


SIZES: dict[str, Size] = {
    "small": Size(2_000, 400, 10_000, 30_000),
    "medium": Size(40_000, 4_000, 200_000, 500_000),
    "large": Size(200_000, 20_000, 1_000_000, 3_000_000),
}

TABLES = ["categories", "customers", "products", "orders", "order_items", "payments", "shipments", "inventory", "activity_logs"]

DDL = """
DROP TABLE IF EXISTS activity_logs, inventory, shipments, payments, order_items, orders, products, categories, customers CASCADE;
CREATE TABLE customers (
  id integer NOT NULL, email text NOT NULL, full_name text NOT NULL, country char(2) NOT NULL, city text,
  segment text NOT NULL, referral_code text, marketing_opt_in boolean, lifetime_value numeric(12,2) NOT NULL,
  created_at timestamptz NOT NULL, deleted_at timestamptz);
CREATE TABLE categories (id integer NOT NULL, name text NOT NULL, parent_id integer);
CREATE TABLE products (
  id integer NOT NULL, sku text NOT NULL, name text NOT NULL, category_id integer NOT NULL, price numeric(10,2) NOT NULL,
  cost numeric(10,2) NOT NULL, status text NOT NULL, weight_grams integer, description text, created_at timestamptz NOT NULL);
CREATE TABLE orders (
  id integer NOT NULL, customer_id integer NOT NULL, status text NOT NULL, channel text NOT NULL, currency char(3) NOT NULL,
  total_amount numeric(12,2) NOT NULL, coupon_code text, shipping_country char(2), notes text,
  created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL);
CREATE TABLE order_items (
  id integer NOT NULL, order_id integer NOT NULL, product_id integer NOT NULL, quantity integer NOT NULL,
  unit_price numeric(10,2) NOT NULL, discount numeric(10,2));
CREATE TABLE payments (
  id integer NOT NULL, order_id integer NOT NULL, method text NOT NULL, status text NOT NULL, amount numeric(12,2) NOT NULL,
  provider_ref text NOT NULL, failure_reason text, created_at timestamptz NOT NULL, paid_at timestamptz);
CREATE TABLE shipments (
  id integer NOT NULL, order_id integer NOT NULL, warehouse_id integer NOT NULL, carrier text NOT NULL,
  tracking_number text NOT NULL, status text NOT NULL, shipped_at timestamptz, delivered_at timestamptz);
CREATE TABLE inventory (
  id integer NOT NULL, product_id integer NOT NULL, warehouse_id integer NOT NULL, quantity integer NOT NULL,
  reserved integer NOT NULL, reorder_level integer, updated_at timestamptz NOT NULL);
CREATE TABLE activity_logs (
  id bigint NOT NULL, customer_id integer, event_type text NOT NULL, entity_type text NOT NULL, entity_id integer,
  ip text NOT NULL, metadata jsonb NOT NULL, created_at timestamptz NOT NULL);
"""

# {c}/{p}/{o}/{l} are row counts. random()^k gives a power-law skew towards low ids.
LOAD = [
    """INSERT INTO categories SELECT g, 'Category ' || g, CASE WHEN g > 8 THEN 1 + (g % 8) END FROM generate_series(1, 48) g""",
    """INSERT INTO customers
    SELECT g, 'user' || g || '@' || (ARRAY['Example.com','mail.example','shop.example','corp.example'])[1 + (r1*3.99)::int % 4],
      (ARRAY['Ava','Liam','Noah','Mia','Zoe','Ethan','Ivy','Omar','Priya','Chen','Lucia','Jonas'])[1 + floor(r2*12)::int] || ' ' ||
      (ARRAY['Smith','Garcia','Kim','Patel','Muller','Rossi','Silva','Tanaka','Khan','Novak'])[1 + floor(r3*10)::int],
      (ARRAY['US','US','US','US','GB','GB','DE','FR','IN','BR','JP','NZ'])[1 + floor(r4*12)::int],
      CASE WHEN r5 > 0.08 THEN 'City ' || floor(r5*400)::int END,
      CASE WHEN r6 < 0.72 THEN 'consumer' WHEN r6 < 0.94 THEN 'small_business' WHEN r6 < 0.995 THEN 'enterprise' ELSE 'vip' END,
      CASE WHEN r7 < 0.12 THEN 'REF' || floor(r7*4000)::int END,
      CASE WHEN r8 < 0.45 THEN true WHEN r8 < 0.8 THEN false END,
      round((exp(r9*7))::numeric, 2),
      timestamptz '2022-01-01 00:00+00' + r10 * interval '1430 days',
      CASE WHEN r11 < 0.03 THEN timestamptz '2025-01-01 00:00+00' + r11 * interval '9000 days' END
    FROM (SELECT g, random() r1, random() r2, random() r3, random() r4, random() r5, random() r6, random() r7, random() r8,
      random() r9, random() r10, random() r11 FROM generate_series(1, {c}) g OFFSET 0) s""",
    """INSERT INTO products
    SELECT g, 'SKU-' || lpad(g::text, 7, '0'),
      (ARRAY['Trail','Urban','Classic','Nova','Peak','Harbor','Atlas','Lumen'])[1 + floor(r1*8)::int] || ' ' ||
      (ARRAY['Jacket','Lamp','Backpack','Headphones','Mug','Keyboard','Tent','Watch','Shoes','Desk'])[1 + floor(r2*10)::int] || ' ' || g,
      1 + floor(power(r3, 2) * 48)::int, round((4 + exp(r4*6.5))::numeric, 2), round((2 + exp(r4*6.0))::numeric, 2),
      CASE WHEN r5 < 0.86 THEN 'active' WHEN r5 < 0.97 THEN 'archived' ELSE 'draft' END,
      CASE WHEN r6 < 0.85 THEN 50 + floor(r6*9000)::int END,
      repeat('Durable everyday item. ', 2 + floor(r7*8)::int) || CASE WHEN r7 < 0.01 THEN 'limited edition' ELSE '' END,
      timestamptz '2022-01-01 00:00+00' + r7 * interval '1400 days'
    FROM (SELECT g, random() r1, random() r2, random() r3, random() r4, random() r5, random() r6, random() r7
      FROM generate_series(1, {p}) g OFFSET 0) s""",
    """CREATE TEMP TABLE o_base AS
    SELECT g AS id, 1 + floor(power(random(), 3) * {c})::int AS customer_id, random() s1, random() s2, random() s3, random() s4, random() s5,
      timestamptz '2023-01-01 00:00+00' + (g::float8 / {o} * 1090 + random() * 5) * interval '1 day' AS created_at,
      1 + floor(power(random(), 2) * 5)::int AS n_items
    FROM generate_series(1, {o}) g""",
    """CREATE TEMP TABLE i_base AS
    SELECT row_number() OVER (ORDER BY b.id, k)::int AS id, b.id AS order_id, 1 + floor(power(random(), 2.5) * {p})::int AS product_id,
      1 + floor(power(random(), 3) * 6)::int AS quantity, random() AS d
    FROM o_base b CROSS JOIN LATERAL generate_series(1, b.n_items) k ORDER BY b.id, k""",
    """INSERT INTO order_items SELECT i.id, i.order_id, i.product_id, i.quantity, p.price,
      CASE WHEN i.d < 0.2 THEN round((p.price * 0.1)::numeric, 2) WHEN i.d < 0.5 THEN 0 END
    FROM i_base i JOIN products p ON p.id = i.product_id ORDER BY i.id""",
    """INSERT INTO orders
    SELECT b.id, b.customer_id,
      CASE WHEN s1 < 0.78 THEN 'delivered' WHEN s1 < 0.88 THEN 'shipped' WHEN s1 < 0.95 THEN 'cancelled' WHEN s1 < 0.985 THEN 'processing'
           WHEN s1 < 0.997 THEN 'pending' ELSE 'disputed' END,
      CASE WHEN s2 < 0.6 THEN 'web' WHEN s2 < 0.9 THEN 'mobile' WHEN s2 < 0.99 THEN 'partner' ELSE 'phone' END,
      CASE WHEN s3 < 0.7 THEN 'USD' WHEN s3 < 0.9 THEN 'EUR' ELSE 'GBP' END,
      t.total, CASE WHEN s4 < 0.1 THEN 'SAVE' || floor(s4*300)::int END,
      CASE WHEN s5 < 0.93 THEN (ARRAY['US','GB','DE','FR','IN','BR','JP','NZ'])[1 + floor(power(s5/0.93, 2)*7.999)::int] END,
      CASE WHEN s5 < 0.05 THEN 'Leave at door ' || b.id END, b.created_at, b.created_at + s4 * interval '9 days'
    FROM o_base b JOIN (SELECT order_id, sum(quantity * unit_price - coalesce(discount, 0)) AS total FROM order_items GROUP BY 1) t
      ON t.order_id = b.id ORDER BY b.id""",
    """INSERT INTO payments
    SELECT row_number() OVER (ORDER BY id, k)::int, id, CASE WHEN r1 < 0.7 THEN 'card' WHEN r1 < 0.9 THEN 'wallet' ELSE 'bank_transfer' END,
      CASE WHEN k < n THEN 'failed' WHEN r2 < 0.94 THEN 'captured' WHEN r2 < 0.98 THEN 'refunded' ELSE 'pending' END,
      total_amount, md5(id::text || '-' || k::text), CASE WHEN k < n THEN (ARRAY['insufficient_funds','expired_card','network_error'])[1 + floor(r1*3)::int] END,
      created_at + k * interval '3 minutes', CASE WHEN k = n AND r2 < 0.98 THEN created_at + k * interval '5 minutes' END
    FROM (SELECT o.id, o.total_amount, o.created_at, k, x.n, random() r1, random() r2 FROM
      (SELECT id, total_amount, created_at, CASE WHEN random() < 0.08 THEN 2 ELSE 1 END n FROM orders ORDER BY id) o2(id, total_amount, created_at, n)
      JOIN LATERAL (SELECT o2.id, o2.total_amount, o2.created_at) o ON true JOIN LATERAL (SELECT o2.n) x ON true
      CROSS JOIN LATERAL generate_series(1, x.n) k ORDER BY o.id, k) s ORDER BY id, k""",
    """INSERT INTO shipments
    SELECT row_number() OVER (ORDER BY id)::int, id, 1 + floor(power(r1, 2) * 12)::int, (ARRAY['UPS','DHL','FedEx','USPS','LocalPost'])[1 + floor(r2*5)::int],
      'TRK' || upper(substr(md5('t' || id), 1, 12)), CASE status WHEN 'delivered' THEN 'delivered' WHEN 'shipped' THEN 'in_transit' ELSE 'label_created' END,
      CASE WHEN status IN ('delivered','shipped') THEN created_at + r1 * interval '4 days' END,
      CASE WHEN status = 'delivered' THEN created_at + interval '4 days' + r2 * interval '9 days' END
    FROM (SELECT id, status, created_at, random() r1, random() r2 FROM orders WHERE status NOT IN ('cancelled','pending') ORDER BY id) s ORDER BY id""",
    """INSERT INTO inventory
    SELECT row_number() OVER (ORDER BY p, w)::int, p, w, floor(power(random(), 3)*900)::int, floor(random()*20)::int,
      CASE WHEN random() < 0.8 THEN 20 + floor(random()*60)::int END, timestamptz '2025-06-01 00:00+00' + random() * interval '180 days'
    FROM generate_series(1, {p}) p CROSS JOIN generate_series(1, 12) w ORDER BY p, w""",
    """INSERT INTO activity_logs
    SELECT g, CASE WHEN r1 < 0.7 THEN 1 + floor(power(r1/0.7, 3) * ({c} - 1))::int END,
      CASE WHEN r2 < 0.6 THEN 'page_view' WHEN r2 < 0.85 THEN 'search' WHEN r2 < 0.95 THEN 'add_to_cart' WHEN r2 < 0.99 THEN 'checkout'
           WHEN r2 < 0.9985 THEN 'password_reset' ELSE 'fraud_flag' END,
      CASE WHEN r3 < 0.7 THEN 'product' ELSE 'order' END, CASE WHEN r3 < 0.9 THEN 1 + floor(r3 * {p})::int END,
      '10.' || floor(r4*40)::int || '.' || floor(r3*255)::int || '.' || floor(r2*255)::int,
      jsonb_build_object('ua', (ARRAY['chrome','safari','firefox','edge'])[1 + floor(r4*4)::int], 'ms', floor(r1*900)::int, 'exp', CASE WHEN r4 < 0.02 THEN 'beta' ELSE 'control' END),
      timestamptz '2025-01-01 00:00+00' + (g::float8 / {l} * 360 + r4) * interval '1 day'
    FROM (SELECT g, random() r1, random() r2, random() r3, random() r4 FROM generate_series(1, {l}) g OFFSET 0) s""",
]

# Deliberately incomplete: orders.customer_id, payments.order_id, shipments.order_id, order_items.product_id,
# activity_logs.customer_id and every timestamp column have no index.
CONSTRAINTS = """
ALTER TABLE customers ADD PRIMARY KEY (id);
ALTER TABLE categories ADD PRIMARY KEY (id);
ALTER TABLE products ADD PRIMARY KEY (id);
ALTER TABLE products ADD CONSTRAINT products_sku_key UNIQUE (sku);
ALTER TABLE orders ADD PRIMARY KEY (id);
ALTER TABLE order_items ADD PRIMARY KEY (id);
ALTER TABLE payments ADD PRIMARY KEY (id);
ALTER TABLE shipments ADD PRIMARY KEY (id);
ALTER TABLE inventory ADD PRIMARY KEY (id);
ALTER TABLE inventory ADD CONSTRAINT inventory_product_warehouse_key UNIQUE (product_id, warehouse_id);
ALTER TABLE activity_logs ADD PRIMARY KEY (id);
ALTER TABLE categories ADD FOREIGN KEY (parent_id) REFERENCES categories (id);
ALTER TABLE products ADD FOREIGN KEY (category_id) REFERENCES categories (id);
ALTER TABLE orders ADD FOREIGN KEY (customer_id) REFERENCES customers (id);
ALTER TABLE order_items ADD FOREIGN KEY (order_id) REFERENCES orders (id);
ALTER TABLE order_items ADD FOREIGN KEY (product_id) REFERENCES products (id);
ALTER TABLE payments ADD FOREIGN KEY (order_id) REFERENCES orders (id);
ALTER TABLE shipments ADD FOREIGN KEY (order_id) REFERENCES orders (id);
ALTER TABLE inventory ADD FOREIGN KEY (product_id) REFERENCES products (id);
ALTER TABLE activity_logs ADD FOREIGN KEY (customer_id) REFERENCES customers (id);
CREATE INDEX order_items_order_id_idx ON order_items (order_id);
CREATE INDEX products_category_id_idx ON products (category_id);
CREATE INDEX activity_logs_event_type_idx ON activity_logs (event_type);
"""


def build(owner_dsn: str, size: str) -> dict:
    s = SIZES[size]
    started = time.perf_counter()
    with psycopg.connect(owner_dsn, autocommit=True) as conn:
        for stmt in (
            "SET timezone = 'UTC'", "SET max_parallel_workers_per_gather = 0", "SET synchronize_seqscans = off",
            "SET jit = off", "SET work_mem = '128MB'", "SET maintenance_work_mem = '256MB'", "SET client_min_messages = warning",
        ):  # fmt: skip
            conn.execute(stmt)
        with conn.transaction():
            conn.execute(DDL)
            conn.execute("SELECT setseed(%s)", (SEED,))
            for stmt in LOAD:
                conn.execute(stmt.format(c=s.customers, p=s.products, o=s.orders, l=s.logs))
            conn.execute(CONSTRAINTS)
            for t in TABLES:
                conn.execute(f"COMMENT ON TABLE {t} IS 'ProvenQuery synthetic data, size={size}, seed={SEED}'")
            conn.execute("DROP TABLE o_base, i_base")
        conn.execute("VACUUM (ANALYZE)")
    return {"size": size, "seconds": round(time.perf_counter() - started, 1), "rows": counts(owner_dsn)}


def counts(dsn: str) -> dict[str, int]:
    with psycopg.connect(dsn) as conn:
        return {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES}  # type: ignore[index]


def fingerprint(dsn: str) -> str:
    """Order-independent checksum over every row, used to prove that generation is reproducible."""
    h = hashlib.sha256()
    with psycopg.connect(dsn) as conn:
        conn.execute("SET timezone = 'UTC'")
        for t in TABLES:
            row = conn.execute(f"SELECT count(*), coalesce(sum(hashtextextended(x::text, 0)), 0) FROM {t} x").fetchone()
            h.update(f"{t}:{row}".encode())
    return h.hexdigest()[:16]
