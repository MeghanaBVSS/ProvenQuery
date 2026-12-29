# QueryPilot benchmark report

Run `b8e5f7d203084899` on 2026-12-29, deterministic mode, status completed. Every number below was measured in this run.

## Results

| Metric | Value |
| --- | --- |
| Queries in the suite / eligible / failed | 59 / 59 / 0 |
| Improved / unchanged | 54 / 5 |
| Median speedup, all eligible queries (unchanged = 1x) | 19.58x |
| Geometric mean speedup, all eligible queries | 27.85x |
| Median speedup, improved queries only | 41.66x |
| Candidates tested / accepted | 204 / 127 (62%) |
| Correctness failures caught | 20 |
| Write regressions caught | 4 |
| Storage limit violations caught | 6 |
| Index storage of all winners | 441.4 MB |
| Total experiment time | 20.1 min |
| LLM tokens (input / output) and cost | 0 / 0, $0 |

Rejections by reason: no_improvement 34, incorrect_results 16, slower 13, storage_overhead 6, write_regression 4, probe_counterexample 4.

## Comparison with a non-agent baseline

The baseline (static advisor) gives one recommendation per query without running anything. Its advice was then scored with the same measurements and the same audit.

| Outcome | Queries |
| --- | --- |
| improved | 38 |
| no advice | 7 |
| ineffective | 5 |
| worse | 3 |
| incorrect | 3 |
| too costly | 3 |

Median speedup over all eligible queries, counting advice that fails the audit as 1x: 4.14x. Index storage of all its advice: 203.9 MB.

## Environment

| Item | Value |
| --- | --- |
| CPU | Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cores |
| Memory | 15.7 GB |
| OS | Linux-6.18.44-fc-v5796-x86_64-with-glibc2.39 |
| PostgreSQL | 16.16 (Ubuntu 16.16-0ubuntu0.24.04.1) |
| jit | on |
| work_mem | 16MB |
| autovacuum | off |
| shared_buffers | 1GB |
| random_page_cost | 1.1 |
| effective_cache_size | 3GB |
| max_parallel_workers_per_gather | 2 |
| Dataset | 215.8 MB, seed 0.4217, orders 200,000, payments 215,808, products 4,000, customers 40,000, inventory 48,000, shipments 183,304, categories 48, order_items 450,473, activity_logs 500,000 |
| Cache | warm: every query runs at least twice before it is timed |
| Runs per side | 7 to 25, target 2.5 s per candidate, 2 warm-ups |
| Limits | speedup >= 1.15x, write regression <= 100.0%, index <= 60.0% of its table |

## Every query

| Query | Category | Baseline ms | Optimized ms | Speedup | Winning strategy | Non-agent advice |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Order history of one customer | missing_index | 7.97 | 0.03 | 259.14x | composite_index | improved (242.94x) |
| Payments of a single order | missing_index | 7.57 | 0.02 | 359.64x | btree_index | improved (384.68x) |
| Shipment lookup by tracking number | missing_index | 8.87 | 0.03 | 339.62x | btree_index | improved (307.83x) |
| Recent activity of one customer | missing_index | 16.09 | 0.03 | 497.15x | covering_index | improved (261.29x) |
| Orders in a two-day window | missing_index | 9.15 | 0.05 | 165.53x | covering_index | improved (73.49x) |
| Sales of one product | missing_index | 12.23 | 0.05 | 267.94x | covering_index | improved (97.13x) |
| Inventory below its reorder level | missing_index | 0.85 | 0.12 | 7.82x | covering_index | improved (1.79x) |
| Activity from one IP address | missing_index | 17.24 | 0.03 | 619.06x | btree_index | improved (574.82x) |
| Oldest pending orders | partial_index | 8.58 | 0.03 | 234.13x | covering_index | improved (5.33x) |
| Disputed orders with their customers | partial_index | 7.93 | 1.11 | 6.73x | partial_index | too costly (6.76x) |
| Recent failed payments | partial_index | 7.29 | 0.10 | 73.47x | covering_index | improved (4.14x) |
| VIP customers by lifetime value | partial_index | 1.87 | 0.07 | 26.17x | partial_index | improved (15.06x) |
| Newest 20 orders | top_n | 23.80 | 0.03 | 938.71x | covering_index | no advice |
| Page 7500 of all orders | top_n | 92.06 | 27.00 | 3.36x | composite_index | improved (1.88x) |
| Largest mobile orders | top_n | 11.17 | 0.03 | 412.91x | covering_index | ineffective (1.03x) |
| Latest checkout events | top_n | 11.78 | 0.03 | 368.69x | covering_index | no advice |
| Orders placed on one day | non_sargable | 13.96 | 0.04 | 302.62x | sargable_predicate+covering_index | improved (148.97x) |
| Revenue of one month by channel | non_sargable | 16.79 | 0.93 | 19.58x | sargable_predicate+covering_index | improved (9.70x) |
| Cancelled orders by year and month | non_sargable | 11.18 | 0.08 | 132.42x | sargable_predicate+covering_index | improved (9.98x) |
| Payments matched on a formatted date | non_sargable | 21.17 | 0.08 | 272.43x | sargable_predicate+covering_index | improved (160.13x) |
| Case-insensitive email lookup | non_sargable | 8.19 | unchanged | 1x | none accepted | incorrect (458.89x) |
| Order lookup with a cast key | non_sargable | 10.06 | 0.02 | 460.95x | isolate_column | improved (594.35x) |
| High-value orders after tax | non_sargable | 32.62 | 0.04 | 713.31x | isolate_column+covering_index | improved (161.19x) |
| Orders still inside their return period | non_sargable | 22.02 | 0.11 | 195.67x | isolate_column+covering_index | improved (102.22x) |
| Orders renewed after one month | non_sargable | 12.28 | 0.75 | 16.18x | isolate_column+covering_index | improved (7.59x) |
| Events of the beta experiment | non_sargable | 28.56 | 5.46 | 5.26x | expression_index | no advice |
| Shipments with a tracking prefix | non_sargable | 9.36 | 0.02 | 434.14x | pattern_index | no advice |
| Substring search in product text | non_sargable | 3.98 | unchanged | 1x | none accepted | no advice |
| Order count and last order per customer | correlated_subquery | 728.82 | 2.62 | 226.02x | btree_index | improved (8.73x) |
| Line count of recent orders | correlated_subquery | 61.89 | 52.38 | 1.19x | index_pair | worse (0.41x) |
| Customers with at least one dispute | correlated_subquery | 845.76 | 0.33 | 2,597.39x | partial_index | improved (1,011.25x) |
| Orders whose payments fell short | correlated_subquery | 266.70 | 58.50 | 4.61x | covering_index | too costly (2.28x) |
| Products above their category average | correlated_subquery | 162.63 | 0.91 | 180.53x | decorrelate_subquery+covering_index | improved (100.43x) |
| Stock per product with a default | correlated_subquery | 7.07 | 6.35 | 1.16x | decorrelate_subquery | improved (1.16x) |
| Customers never flagged for fraud | null_semantics | 3.29 | unchanged | 1x | none accepted | incorrect (0.71x) |
| Products never sold | null_semantics | 42.10 | 3.47 | 12.20x | not_in_to_not_exists+btree_index | improved (11.87x) |
| Customers not opted in, counting unknown as no | null_semantics | 2.38 | 0.35 | 6.91x | partial_index | improved (6.79x) |
| Order lines without a discount | null_semantics | 29.89 | unchanged | 1x | none accepted | ineffective (1.01x) |
| Orders that used one coupon | null_semantics | 9.05 | 0.06 | 150.59x | coalesce_predicate+covering_index | improved (25.91x) |
| Customers who bought in one week | duplicate_semantics | 8.64 | 1.38 | 6.06x | covering_index | too costly (3.13x) |
| DISTINCT over rows that are already unique | duplicate_semantics | 100.52 | 32.10 | 3.91x | drop_redundant_distinct | improved (3.76x) |
| Orders by customer or coupon | duplicate_semantics | 7.14 | 0.38 | 19.07x | bitmap_or_indexes | improved (13.51x) |
| Customers seen in two sources | duplicate_semantics | 7.21 | 0.27 | 26.55x | index_pair | incorrect (17.54x) |
| Distinct customers with a checkout | duplicate_semantics | 76.08 | 59.17 | 1.29x | count_distinct_subquery+covering_index | ineffective (1.12x) |
| Revenue per customer | join_aggregation | 113.26 | 68.64 | 1.78x | covering_index | improved (1.46x) |
| Order totals with an unused join | join_aggregation | 32.81 | 17.57 | 1.84x | join_elimination | improved (1.87x) |
| Events with an unused join on a nullable key | join_aggregation | 37.35 | 21.84 | 1.71x | join_elimination | improved (1.71x) |
| Order value of three customers | join_aggregation | 6.91 | 0.06 | 110.03x | covering_index | improved (29.10x) |
| Order lines of one customer | join_aggregation | 6.11 | 0.10 | 56.76x | index_pair | improved (49.63x) |
| Late deliveries for one country | join_aggregation | 10.78 | 1.80 | 5.97x | index_pair | improved (2.05x) |
| Filter applied after a materialized CTE | unnecessary_work | 65.21 | 0.05 | 1,416.26x | inline_cte+covering_index | improved (911.87x) |
| Aggregation over a sorted subquery | unnecessary_work | 123.11 | 17.50 | 6.99x | drop_subquery_order | improved (6.99x) |
| Latest order of every customer | unnecessary_work | 84.19 | 16.54 | 5.71x | window_to_distinct_on+covering_index | worse (0.89x) |
| Latest shipment per warehouse | unnecessary_work | 94.22 | 11.12 | 8.44x | window_to_distinct_on+covering_index | worse (0.67x) |
| Revenue over every order line | no_improvement | 30.56 | unchanged | 1x | none accepted | no advice |
| Delivered orders, most of the table | no_improvement | 17.03 | 11.98 | 1.45x | covering_index | ineffective (1.00x) |
| Lookup that is already optimal | no_improvement | 0.00 | 0.00 | 1.25x | covering_index | no advice |
| Log report that invites a wide index | write_heavy | 16.31 | 0.26 | 62.57x | covering_index | improved (27.21x) |
| Daily search volume | write_heavy | 26.41 | 5.75 | 4.69x | composite_index | ineffective (1.04x) |

## Method

1. The dataset is generated from a fixed seed, copied once into a template database, vacuumed, frozen and analyzed.
2. Each candidate gets its own file-level clone of the template on a separate PostgreSQL server that runs one experiment at a time.
3. After warm-up, original and candidate alternate (A B B A). Durations are the server's Execution Time with per-node timing off, so they exclude planning, transfer and client time.
4. A candidate passes only with a median speedup above the limit, a bootstrap 95% interval above 1x and a Mann-Whitney p below 0.05.
5. Results are compared as multisets with EXCEPT ALL and as sequences when the query is ordered. Rewrites are compared again after NULL, duplicate, boundary and empty-table mutations.
6. Write cost is the median of seven rolled-back INSERT, UPDATE and DELETE batches, with and without the new indexes.
7. No query is excluded. Queries without an accepted candidate stay in the median as 1x.
