# ProvenQuery benchmark report

Run `4b7bafd54a094dcf` on 2026-12-29, deterministic mode, status completed. Every number below was measured in this run.

## Results

| Metric | Value |
| --- | --- |
| Queries in the suite / eligible / failed | 59 / 59 / 0 |
| Improved / unchanged | 53 / 6 |
| Median speedup, all eligible queries (unchanged = 1x) | 18.41x |
| Geometric mean speedup, all eligible queries | 27.7x |
| Median speedup, improved queries only | 52.09x |
| Candidates tested / accepted | 203 / 121 (60%) |
| Correctness failures caught | 20 |
| Write regressions caught | 5 |
| Storage limit violations caught | 6 |
| Index storage of all winners | 461.0 MB |
| Total experiment time | 21.8 min |
| LLM tokens (input / output) and cost | 0 / 0, $0 |

Rejections by reason: no_improvement 39, incorrect_results 16, slower 12, storage_overhead 6, write_regression 5, probe_counterexample 4.

## Comparison with a non-agent baseline

The baseline (static advisor) gives one recommendation per query without running anything. Its advice was then scored with the same measurements and the same audit.

| Outcome | Queries |
| --- | --- |
| improved | 37 |
| no advice | 7 |
| ineffective | 6 |
| worse | 3 |
| incorrect | 3 |
| too costly | 3 |

Median speedup over all eligible queries, counting advice that fails the audit as 1x: 4.58x. Index storage of all its advice: 203.9 MB.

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
| Limits | 95% interval of the speedup >= 1.15x, saving >= 0.05 ms, write regression <= 100.0%, index <= 60.0% of its table |

## Every query

| Query | Category | Baseline ms | Optimized ms | Speedup | Winning strategy | Non-agent advice |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Order history of one customer | missing_index | 6.46 | 0.03 | 239.37x | composite_index | improved (199.32x) |
| Payments of a single order | missing_index | 6.29 | 0.02 | 286.05x | btree_index | improved (309.81x) |
| Shipment lookup by tracking number | missing_index | 9.04 | 0.03 | 335.00x | btree_index | improved (316.68x) |
| Recent activity of one customer | missing_index | 14.63 | 0.03 | 487.57x | covering_index | improved (227.68x) |
| Orders in a two-day window | missing_index | 9.24 | 0.05 | 171.15x | covering_index | improved (79.72x) |
| Sales of one product | missing_index | 11.40 | 0.04 | 259.18x | covering_index | improved (114.00x) |
| Inventory below its reorder level | missing_index | 0.94 | 0.12 | 7.59x | covering_index | improved (1.68x) |
| Activity from one IP address | missing_index | 16.70 | 0.03 | 575.79x | covering_index | improved (584.81x) |
| Oldest pending orders | partial_index | 7.74 | 0.03 | 227.76x | covering_index | improved (6.13x) |
| Disputed orders with their customers | partial_index | 8.82 | 0.81 | 10.86x | covering_index | too costly (6.31x) |
| Recent failed payments | partial_index | 8.22 | 0.11 | 77.59x | covering_index | improved (4.58x) |
| VIP customers by lifetime value | partial_index | 1.91 | 0.08 | 23.56x | partial_index | improved (13.48x) |
| Newest 20 orders | top_n | 21.61 | 0.03 | 635.56x | btree_index | no advice |
| Page 7500 of all orders | top_n | 90.69 | 27.03 | 3.35x | composite_index | improved (1.88x) |
| Largest mobile orders | top_n | 12.21 | 0.04 | 339.08x | covering_index | ineffective (1.04x) |
| Latest checkout events | top_n | 12.07 | 0.04 | 301.73x | covering_index | no advice |
| Orders placed on one day | non_sargable | 11.90 | 0.04 | 290.32x | sargable_predicate+covering_index | improved (151.20x) |
| Revenue of one month by channel | non_sargable | 17.19 | 0.93 | 18.41x | sargable_predicate+covering_index | improved (10.11x) |
| Cancelled orders by year and month | non_sargable | 10.97 | 0.09 | 121.86x | sargable_predicate+covering_index | improved (10.11x) |
| Payments matched on a formatted date | non_sargable | 21.69 | 0.09 | 243.72x | sargable_predicate+covering_index | improved (136.71x) |
| Case-insensitive email lookup | non_sargable | 8.31 | unchanged | 1x | none accepted | incorrect (433.37x) |
| Order lookup with a cast key | non_sargable | 9.41 | 0.02 | 470.40x | isolate_column | improved (451.33x) |
| High-value orders after tax | non_sargable | 32.20 | 0.05 | 685.17x | isolate_column+covering_index | improved (181.18x) |
| Orders still inside their return period | non_sargable | 20.19 | 0.11 | 185.22x | isolate_column+covering_index | improved (99.24x) |
| Orders renewed after one month | non_sargable | 12.29 | 0.75 | 16.43x | isolate_column+covering_index | improved (7.43x) |
| Events of the beta experiment | non_sargable | 33.17 | 6.50 | 5.10x | expression_index | no advice |
| Shipments with a tracking prefix | non_sargable | 9.62 | 0.03 | 356.48x | pattern_index | no advice |
| Substring search in product text | non_sargable | 4.05 | unchanged | 1x | none accepted | no advice |
| Order count and last order per customer | correlated_subquery | 760.06 | 2.74 | 277.09x | btree_index | improved (9.57x) |
| Line count of recent orders | correlated_subquery | 64.99 | 54.02 | 1.20x | index_pair | worse (0.43x) |
| Customers with at least one dispute | correlated_subquery | 1,003.43 | 0.40 | 2,527.54x | partial_index | improved (1,058.56x) |
| Orders whose payments fell short | correlated_subquery | 345.37 | 60.66 | 5.69x | covering_index | too costly (2.46x) |
| Products above their category average | correlated_subquery | 170.60 | 0.93 | 184.04x | decorrelate_subquery+covering_index | improved (97.11x) |
| Stock per product with a default | correlated_subquery | 7.67 | 6.24 | 1.23x | covering_index | ineffective (1.15x) |
| Customers never flagged for fraud | null_semantics | 3.44 | unchanged | 1x | none accepted | incorrect (0.71x) |
| Products never sold | null_semantics | 47.00 | 3.74 | 12.58x | not_in_to_not_exists+btree_index | improved (11.71x) |
| Customers not opted in, counting unknown as no | null_semantics | 2.56 | 0.21 | 12.17x | covering_index | improved (5.66x) |
| Order lines without a discount | null_semantics | 31.34 | unchanged | 1x | none accepted | ineffective (1.06x) |
| Orders that used one coupon | null_semantics | 10.03 | 0.07 | 149.63x | coalesce_predicate+covering_index | improved (20.01x) |
| Customers who bought in one week | duplicate_semantics | 10.30 | 1.92 | 5.38x | covering_index | too costly (3.32x) |
| DISTINCT over rows that are already unique | duplicate_semantics | 131.92 | 32.70 | 4.03x | drop_redundant_distinct | improved (3.77x) |
| Orders by customer or coupon | duplicate_semantics | 7.99 | 0.57 | 13.94x | bitmap_or_indexes | improved (14.02x) |
| Customers seen in two sources | duplicate_semantics | 9.36 | 0.30 | 31.21x | index_pair | incorrect (12.52x) |
| Distinct customers with a checkout | duplicate_semantics | 78.40 | 62.01 | 1.26x | count_distinct_subquery+covering_index | ineffective (1.01x) |
| Revenue per customer | join_aggregation | 138.36 | 74.53 | 1.86x | covering_index | improved (1.44x) |
| Order totals with an unused join | join_aggregation | 34.34 | 18.73 | 1.83x | join_elimination | improved (1.84x) |
| Events with an unused join on a nullable key | join_aggregation | 53.02 | 30.13 | 1.76x | join_elimination | improved (1.68x) |
| Order value of three customers | join_aggregation | 8.83 | 0.08 | 107.69x | covering_index | improved (24.53x) |
| Order lines of one customer | join_aggregation | 6.82 | 0.13 | 52.09x | index_pair | improved (42.37x) |
| Late deliveries for one country | join_aggregation | 13.01 | 1.95 | 6.66x | index_pair | improved (1.96x) |
| Filter applied after a materialized CTE | unnecessary_work | 70.00 | 0.05 | 1,521.70x | inline_cte+covering_index | improved (876.38x) |
| Aggregation over a sorted subquery | unnecessary_work | 143.78 | 18.75 | 7.67x | drop_subquery_order | improved (7.61x) |
| Latest order of every customer | unnecessary_work | 108.16 | 16.85 | 6.42x | window_to_distinct_on+covering_index | worse (0.92x) |
| Latest shipment per warehouse | unnecessary_work | 97.76 | 11.30 | 8.65x | window_to_distinct_on+covering_index | worse (0.66x) |
| Revenue over every order line | no_improvement | 32.04 | unchanged | 1x | none accepted | no advice |
| Delivered orders, most of the table | no_improvement | 17.87 | 12.52 | 1.43x | covering_index | ineffective (1.00x) |
| Lookup that is already optimal | no_improvement | 0.01 | unchanged | 1x | none accepted | no advice |
| Log report that invites a wide index | write_heavy | 19.20 | 0.28 | 69.31x | covering_index | improved (27.77x) |
| Daily search volume | write_heavy | 29.08 | 5.83 | 4.99x | composite_index | ineffective (1.02x) |

## Method

1. The dataset is generated from a fixed seed, copied once into a template database, vacuumed, frozen and analyzed.
2. Each candidate gets its own file-level clone of the template on a separate PostgreSQL server that runs one experiment at a time.
3. After warm-up, original and candidate alternate (A B B A). Durations are the server's Execution Time with per-node timing off, so they exclude planning, transfer and client time.
4. A candidate passes only if the whole bootstrap 95% interval of the median speedup is above the limit, with a Mann-Whitney p below 0.05 and a minimum saving in milliseconds.
5. Results are compared as multisets with EXCEPT ALL and as sequences when the query is ordered. Rewrites are compared again after NULL, duplicate, boundary and empty-table mutations.
6. Write cost is the median of nine rolled-back INSERT, UPDATE and DELETE batches, with and without the new indexes.
7. No query is excluded. Queries without an accepted candidate stay in the median as 1x.
