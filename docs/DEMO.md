# Demo walkthrough

About five minutes, with the medium dataset and no API key.

1. **Query Studio.** Pick *Order count and last order per customer*. It looks harmless. Press **Analyze**: the plan shows two subqueries that each run once per customer.
2. Press **Optimize**. The workspace opens. On the left are the query and its bottlenecks, in the middle the plan and the experiments, on the right each agent's decisions. Every dot is one timed run as it finishes.
3. **View results.** Compare the plans side by side, then open the *inner join* candidate. It is faster and it is wrong: customers without orders disappear. The Equivalence tab lists the missing rows.
4. Open **Writes and workload** on the winning index and press **Simulate workload**. Related queries and writes are measured with and without the index.
5. **Race it.** Both versions run at the same moment. The page also states the verified number, because two queries sharing a processor are a demonstration and not a measurement. **Replay** is labelled as a replay.
6. **The Graveyard.** Filter by *Incorrect results*. Each entry has the reason it looked right, the attempted SQL and the evidence against it.
7. Back on the results page, press **Mark as adopted**, add a note, and open the **Time Machine**. The version, its rejected attempts, the decision and the rollback script are there. Start a new version from it.
8. **Benchmark Lab.** The whole suite, including the queries with no improvement, next to what a one-shot advisor would have suggested.

Good single queries to try:

| Sample | What happens |
| --- | --- |
| Case-insensitive email lookup | Dropping `LOWER()` is fast and loses rows |
| Customers not opted in, counting unknown as no | NULL handling separates the right rewrite from the wrong one |
| Customers seen in two sources | `UNION ALL` returns duplicates |
| Lookup that is already optimal | ProvenQuery recommends no change |
| Orders renewed after one month | Month arithmetic is not reversible at month ends |
