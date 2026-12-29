# QueryPilot benchmark report

Run `a0cad170e2424551` on 2026-12-29, deterministic mode, status completed. Every number below was measured in this run.

## Results

| Metric | Value |
| --- | --- |
| Queries in the suite / eligible / failed | 59 / 59 / 0 |
| Improved / unchanged | 54 / 5 |
| Median speedup, all eligible queries (unchanged = 1x) | 18.29x |
| Geometric mean speedup, all eligible queries | 28.17x |
| Median speedup, improved queries only | 38.81x |
| Candidates tested / accepted | 204 / 126 (62%) |
| Correctness failures caught | 20 |
| Write regressions caught | 5 |
| Storage limit violations caught | 6 |
| Index storage of all winners | 437.9 MB |
| Total experiment time | 22.9 min |
| LLM tokens (input / output) and cost | 0 / 0, $0 |

Rejections by reason: no_improvement 36, incorrect_results 16, slower 11, storage_overhead 6, write_regression 5, probe_counterexample 4.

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

Median speedup over all eligible queries, counting advice that fails the audit as 1x: 4.31x. Index storage of all its advice: 203.9 MB.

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
| Limits | speedup >= 1.15x, saving >= 0.05 ms, write regression <= 100.0%, index <= 60.0% of its table |

## Every query

| Query | Category | Baseline ms | Optimized ms | Speedup | Winning strategy | Non-agent advice |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Order history of one customer | missing_index | 6.78 | 0.02 | 267.05x | composite_index | improved (224.64x) |
| Payments of a single order | missing_index | 5.68 | 0.02 | 326.78x | btree_index | improved (299.82x) |
| Shipment lookup by tracking number | missing_index | 8.80 | 0.02 | 383.87x | btree_index | improved (342.62x) |
| Recent activity of one customer | missing_index | 16.13 | 0.03 | 594.82x | covering_index | improved (213.57x) |
| Orders in a two-day window | missing_index | 9.19 | 0.05 | 195.51x | covering_index | improved (68.76x) |
| Sales of one product | missing_index | 10.50 | 0.04 | 239.93x | covering_index | improved (97.07x) |
| Inventory below its reorder level | missing_index | 0.87 | 0.12 | 7.60x | covering_index | improved (1.74x) |
| Activity from one IP address | missing_index | 17.11 | 0.03 | 536.16x | btree_index | improved (559.10x) |
| Oldest pending orders | partial_index | 6.95 | 0.04 | 213.29x | covering_index | improved (5.05x) |
| Disputed orders with their customers | partial_index | 10.87 | 1.21 | 6.56x | partial_index | too costly (7.10x) |
| Recent failed payments | partial_index | 8.26 | 0.10 | 75.62x | covering_index | improved (4.31x) |
| VIP customers by lifetime value | partial_index | 1.85 | 0.09 | 20.46x | partial_index | improved (14.05x) |
| Newest 20 orders | top_n | 20.69 | 0.03 | 817.88x | covering_index | no advice |
| Page 7500 of all orders | top_n | 89.51 | 27.00 | 3.33x | composite_index | improved (1.90x) |
| Largest mobile orders | top_n | 11.46 | 0.03 | 332.84x | covering_index | ineffective (1.02x) |
| Latest checkout events | top_n | 12.05 | 0.03 | 406.00x | covering_index | no advice |
| Orders placed on one day | non_sargable | 11.68 | 0.04 | 303.55x | sargable_predicate+covering_index | improved (152.09x) |
| Revenue of one month by channel | non_sargable | 17.34 | 0.93 | 18.29x | sargable_predicate+covering_index | improved (9.41x) |
| Cancelled orders by year and month | non_sargable | 12.32 | 0.09 | 130.37x | sargable_predicate+covering_index | improved (10.70x) |
| Payments matched on a formatted date | non_sargable | 24.71 | 0.08 | 336.74x | sargable_predicate+covering_index | improved (147.28x) |
| Case-insensitive email lookup | non_sargable | 8.12 | unchanged | 1x | none accepted | incorrect (379.50x) |
| Order lookup with a cast key | non_sargable | 9.45 | 0.02 | 511.11x | isolate_column | improved (452.71x) |
| High-value orders after tax | non_sargable | 32.21 | 0.04 | 705.69x | isolate_column+covering_index | improved (159.52x) |
| Orders still inside their return period | non_sargable | 20.19 | 0.10 | 197.22x | isolate_column+covering_index | improved (98.47x) |
| Orders renewed after one month | non_sargable | 12.13 | 0.75 | 16.12x | isolate_column+covering_index | improved (7.41x) |
| Events of the beta experiment | non_sargable | 29.12 | 5.54 | 5.09x | expression_index | no advice |
| Shipments with a tracking prefix | non_sargable | 9.57 | 0.03 | 381.92x | pattern_index | no advice |
| Substring search in product text | non_sargable | 4.01 | unchanged | 1x | none accepted | no advice |
| Order count and last order per customer | correlated_subquery | 608.05 | 3.00 | 231.57x | btree_index | improved (9.11x) |
| Line count of recent orders | correlated_subquery | 63.83 | 53.53 | 1.20x | index_pair | worse (0.39x) |
| Customers with at least one dispute | correlated_subquery | 1,045.36 | 0.35 | 2,618.50x | partial_index | improved (1,165.71x) |
| Orders whose payments fell short | correlated_subquery | 375.71 | 63.48 | 6.22x | covering_index | too costly (1.91x) |
| Products above their category average | correlated_subquery | 210.67 | 1.07 | 170.36x | decorrelate_subquery+covering_index | improved (105.75x) |
| Stock per product with a default | correlated_subquery | 7.70 | 5.85 | 1.32x | index_pair | improved (1.18x) |
| Customers never flagged for fraud | null_semantics | 3.53 | unchanged | 1x | none accepted | incorrect (0.72x) |
| Products never sold | null_semantics | 44.30 | 3.62 | 12.34x | not_in_to_not_exists+btree_index | improved (12.05x) |
| Customers not opted in, counting unknown as no | null_semantics | 2.47 | 0.21 | 11.85x | covering_index | improved (6.23x) |
| Order lines without a discount | null_semantics | 31.65 | 32.43 | 1.26x | coalesce_predicate | ineffective (1.04x) |
| Orders that used one coupon | null_semantics | 10.60 | 0.07 | 142.70x | coalesce_predicate+covering_index | improved (19.65x) |
| Customers who bought in one week | duplicate_semantics | 10.04 | 1.59 | 6.59x | distinct_join_to_exists+covering_index | too costly (6.16x) |
| DISTINCT over rows that are already unique | duplicate_semantics | 139.85 | 32.65 | 4.26x | drop_redundant_distinct | improved (4.00x) |
| Orders by customer or coupon | duplicate_semantics | 7.99 | 0.65 | 13.09x | bitmap_or_indexes | improved (13.74x) |
| Customers seen in two sources | duplicate_semantics | 8.87 | 0.30 | 29.72x | index_pair | incorrect (12.45x) |
| Distinct customers with a checkout | duplicate_semantics | 82.48 | 66.80 | 1.28x | count_distinct_subquery+covering_index | ineffective (0.90x) |
| Revenue per customer | join_aggregation | 158.38 | 108.84 | 1.34x | eager_aggregation | improved (1.42x) |
| Order totals with an unused join | join_aggregation | 42.33 | 19.54 | 2.40x | join_elimination+covering_index | improved (1.91x) |
| Events with an unused join on a nullable key | join_aggregation | 44.63 | 26.46 | 1.84x | join_elimination | improved (1.93x) |
| Order value of three customers | join_aggregation | 8.63 | 0.09 | 101.93x | covering_index | improved (24.47x) |
| Order lines of one customer | join_aggregation | 8.71 | 0.15 | 47.90x | index_pair | improved (39.62x) |
| Late deliveries for one country | join_aggregation | 13.40 | 1.98 | 6.53x | index_pair | improved (1.93x) |
| Filter applied after a materialized CTE | unnecessary_work | 66.98 | 0.06 | 1,249.69x | inline_cte+covering_index | improved (734.82x) |
| Aggregation over a sorted subquery | unnecessary_work | 170.58 | 19.06 | 7.79x | drop_subquery_order | improved (8.19x) |
| Latest order of every customer | unnecessary_work | 110.10 | 16.88 | 6.61x | window_to_distinct_on+covering_index | worse (0.90x) |
| Latest shipment per warehouse | unnecessary_work | 102.35 | 11.29 | 9.01x | window_to_distinct_on+covering_index | worse (0.64x) |
| Revenue over every order line | no_improvement | 32.05 | unchanged | 1x | none accepted | no advice |
| Delivered orders, most of the table | no_improvement | 17.85 | 12.82 | 1.41x | covering_index | ineffective (1.01x) |
| Lookup that is already optimal | no_improvement | 0.00 | unchanged | 1x | none accepted | no advice |
| Log report that invites a wide index | write_heavy | 18.41 | 0.28 | 71.67x | covering_index | improved (25.06x) |
| Daily search volume | write_heavy | 30.19 | 5.85 | 5.14x | composite_index | ineffective (1.05x) |

## Method

1. The dataset is generated from a fixed seed, copied once into a template database, vacuumed, frozen and analyzed.
2. Each candidate gets its own file-level clone of the template on a separate PostgreSQL server that runs one experiment at a time.
3. After warm-up, original and candidate alternate (A B B A). Durations are the server's Execution Time with per-node timing off, so they exclude planning, transfer and client time.
4. A candidate passes only with a median speedup above the limit, a bootstrap 95% interval above 1x, a Mann-Whitney p below 0.05 and a minimum saving in milliseconds.
5. Results are compared as multisets with EXCEPT ALL and as sequences when the query is ordered. Rewrites are compared again after NULL, duplicate, boundary and empty-table mutations.
6. Write cost is the median of nine rolled-back INSERT, UPDATE and DELETE batches, with and without the new indexes.
7. No query is excluded. Queries without an accepted candidate stay in the median as 1x.
