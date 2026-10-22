# Saved-shortlist API workload v1

Declared before the first measured run on 21 October 2026. This measures the
loopback HTTP read path against a real disposable PostgreSQL database containing
10,000 synthetic stored candidates. It does not establish autonomous ingestion,
10,000-evidence publication throughput, inference quality, or commercial yield.

The cohort contains 10,000 distinct businesses/opportunities/predictions in one
published saved run, with four equally represented services. Country distribution
is US for odd positions, NP for multiples of 1,000, and GB for other even positions.
The fixture uses admin-only bulk SQL to create the immutable relational workload;
normal migrations, constraints, publication consistency triggers, runtime role
provisioning, and reader privileges remain enabled. Assessment artifact content
is outside this read workload and is not asserted to exist for synthetic rows.

Run the real FastAPI/Uvicorn app bound to an ephemeral IPv4 loopback port, one
process, concurrency limit 16, eight active database operations, normal SQL
statement/lock timeouts, and restricted reader credentials. Use authenticated
HTTP with a persistent eight-connection client and eight concurrent threads.

First traverse every saved row in 100-row pages and assert exact positions
1 through 10,000 with no duplicate business IDs and a terminal cursor. Warm each
of the following eight request shapes four times. Then measure 400 requests,
50 for each shape, evenly interleaved with eight concurrent callers:

- First page, 25 rows.
- Middle page after position 5,000, 25 rows.
- Last page after position 9,975, 25 rows.
- Beyond end after position 10,000.
- First website-repair service page.
- Deep digital-marketing service page after 5,000.
- Sparse NP country page (10 matching rows).
- Empty country XX page.

Each response must be HTTP 200 with valid JSON, at most 25 strictly ordered
positions after the requested cursor, and matching requested filters. Overall
and per-shape p95 must both be below 500 ms. Use nearest-rank percentiles and
report p50/p95/p99/max, error count, response byte counts, all raw timings,
hardware/OS/CPU/RAM, Python/PostgreSQL versions, source revision/dirty state,
workload hash, relation sizes and process peak RSS. Report concurrent host work
when known; this is a declared development-machine workload, not a dedicated
production benchmark. Any failure stays in the output rather than changing the
workload or threshold to make the run pass.

```sh
BIZDAR_API_ACCEPTANCE_DIRECTORY=data/acceptance/workbench-api-scale-v1 \
PYTEST_ADDOPTS='-k shortlist_api_ten_thousand_candidates' make test-integration
```

Output goes only to the named private ignored directory. A sanitized report can
be committed separately after inspecting results. The API scale target covers
saved-read performance. Full recovery, live-bootstrap, resource and quality gates
remain independent.
