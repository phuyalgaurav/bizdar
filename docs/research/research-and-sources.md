# Research evidence and source register

**Model/source baseline reviewed: 13 October 2026; discovery research added: 14 October; K2/SearXNG/deep-crawl selection: 16 October 2026.** Sources below are primary model releases, author research, project documentation, or regulators. Model-card benchmarks are publisher reports. No models, research experiments, business acquisition pipelines, or sales experiments were reproduced during this documentation task. Three read-only catalog metadata probes were performed; their limited results are recorded in the discovery specification.

## Evidence standard

Use recent methods when their measured benefit justifies their complexity. Foundational calibration and evaluation work remains relevant even when older than a model release. A paper motivates a hypothesis; Bizdar's labeled and prospective evaluations decide whether to adopt it.

Source status means: **selected** for the plan; **candidate** requiring local evaluation; **optional** future experiment; **reference** governing semantics or operations. None means implemented.

## Model and method research

| ID | Primary source | What it informs | Status and limit |
|---|---|---|---|
| R01 | [IFM K2-Type-0.9B release](https://huggingface.co/IFM/K2-Type-0.9B) | Selected typed System 1 runtime | User-selected; use the [model plan](../models/system-one-model-plan.md); deployment/quality are unverified |
| R02 | [K2 decision server](https://huggingface.co/IFM/K2-Type-0.9B/blob/0648c43e30d20d85b621e3604c397f8af4d5b1de/jev/serve.py) and [pointer-head implementation](https://huggingface.co/IFM/K2-Type-0.9B/blob/0648c43e30d20d85b621e3604c397f8af4d5b1de/jev/model.py) | Device assumptions, output precision, adapter semantics | Source inspected; no execution or portability claim |
| R03 | [GLiNER2.5-Decide](https://huggingface.co/fastino/GLiNER2.5-Decide) and [multilingual release](https://huggingface.co/fastino/GLiNER2.5-multi-Decide) | Smaller decision alternatives and language routing | Candidate; publisher benchmark differs from K2's benchmark |
| R04 | [Laya release](https://huggingface.co/convaiinnovations/laya) and [code/benchmark documentation](https://github.com/LeonaDavinci/laya-system-one) | Fair baseline and configuration pitfalls | Reference/baseline; generic confidence is not paid-conversion probability |
| R05 | [GLiNER2: Efficient Multi-Task Information Extraction, 2025](https://arxiv.org/abs/2507.18546) | Schema-based extraction instead of unrestricted generation | Supports an extraction approach, not all claims of later 2.5 checkpoints |
| R06 | [GLiNER2 implementation](https://github.com/fastino-ai/GLiNER2) and [2.5 multilingual extraction card](https://huggingface.co/fastino/gliner2.5-multi-v1) | Current model-loading and extraction APIs | Candidate; use architecture-aware loader and validate spans |
| R07 | [mmBERT: A Modern Multilingual Encoder, 2025](https://arxiv.org/abs/2509.06888), [model](https://huggingface.co/jhu-clsp/mmBERT-base) | Compact multilingual specialist/student | Optional; train a domain head, and test each enabled language |
| R08 | [TabICLv2, February 2026](https://arxiv.org/abs/2602.11139), [code](https://github.com/soda-inria/tabicl), [weights](https://huggingface.co/jingang/TabICL) | New tabular foundation-model challenger | Optional; compare against simple local supervised baselines after labels exist |
| R09 | [CatBoost: Unbiased Boosting with Categorical Features](https://arxiv.org/abs/1706.09516), [implementation](https://github.com/catboost/catboost) | Structured features, categorical context, nonlinear fusion | Selected candidate; ordered boosting does not prevent application-level temporal leakage |
| R10 | [On Calibration of Modern Neural Networks, 2017](https://arxiv.org/abs/1706.04599) | Separate calibration stage and reliability evaluation | Selected method family; domain shift can invalidate calibration |
| R11 | [A Gentle Introduction to Conformal Prediction, 2021](https://arxiv.org/abs/2107.07511) | Optional prediction sets and abstention | Optional; assumptions and empirical coverage must be checked |
| R12 | [Learning to Rank for Uplift Modeling, 2020](https://arxiv.org/abs/2002.05897) | Future causal targeting and rank evaluation | Optional; ordinary contacted-only data do not establish uplift |
| R13 | [Estimating Individual Treatment Effect, 2016/2017](https://arxiv.org/abs/1606.03976) | Treatment/control distinction and causal assumptions | Reference for later experiments, not cold-start promises |
| R14 | [Efficient Few-Shot Learning Without Prompts / SetFit, 2022](https://arxiv.org/abs/2209.11055) | Low-label compact-classifier alternative | Optional; few-shot benchmark results do not imply calibrated sales probability |
| R15 | [Qwen3.5-9B](https://huggingface.co/Qwen/Qwen3.5-9B) | Optional local annotation helper | Optional generative teacher; never gold payment data |
| R16 | [LiquidAI d1-omni-600M](https://huggingface.co/LiquidAI/d1-omni-600M) | Recent decision-model alternative considered | Outside strict permissive baseline due to model-specific license |
| R17 | [TabPFN-2.5 report](https://arxiv.org/abs/2511.08667), [model](https://huggingface.co/Prior-Labs/tabpfn_2_5) | Alternative tabular approach considered | Not a required dependency; evaluate terms and resource fit separately |

K2-Type's release supplies a model card and inference implementation; a dedicated peer-reviewed K2-Type paper was not verified. Do not cite unrelated K2 astronomy/geoscience papers or K2-Horizon generation benchmarks as validation of its decision head. The architecture and calibration recommendations are a synthesis for Bizdar, not an established published Bizdar algorithm.

## Data and engineering sources

| ID | Primary source | Applied decision |
|---|---|---|
| R18 | [Overture Places guide](https://docs.overturemaps.org/guides/places/) | Region-limited international discovery; validate the selected release schema and coverage |
| R19 | [Overture data access](https://docs.overturemaps.org/getting-data/) | Local extraction with measured transfer budgets |
| R20 | [Overture attribution/licenses](https://docs.overturemaps.org/attribution/) | Persist source-specific notices and lineage |
| R21 | [Common Crawl access](https://commoncrawl.org/get-started), [terms](https://commoncrawl.org/terms-of-use) | Optional historical discovery with source-content rights preserved |
| R22 | [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/) | Do not use the shared public service as a bulk discovery engine |
| R23 | [OpenStreetMap copyright](https://www.openstreetmap.org/copyright) | Optional OSM imports require license-aware use/export |
| R24 | [Robots Exclusion Protocol, RFC 9309](https://www.rfc-editor.org/rfc/rfc9309) | Standards-based robots handling and explicit failure policy |
| R25 | [PostgreSQL SELECT/locking](https://www.postgresql.org/docs/18/sql-select.html) | Short queue claim transactions and bounded worker concurrency |
| R26 | [PostgreSQL window functions](https://www.postgresql.org/docs/18/functions-window.html) | Unique rank positions with explicit deterministic ordering |
| R27 | [Lighthouse overview](https://developer.chrome.com/docs/lighthouse/overview) | Optional local website measurements; no promised revenue impact |

## Contact-policy sources

| ID | Primary source | Applied decision |
|---|---|---|
| R28 | [FTC CAN-SPAM business guide](https://www.ftc.gov/business-guidance/resources/can-spam-act-compliance-guide-business) | US email policy fields and suppression workflow |
| R29 | [ICO business-to-business marketing](https://ico.org.uk/for-organisations/direct-marketing-and-privacy-and-electronic-communications/business-to-business-marketing/) | UK recipient/entity distinctions and personal-data handling |
| R30 | [CRTC CASL FAQ](https://crtc.gc.ca/eng/com500/faq500.htm) | Canadian consent/basis evidence and exceptions reviewed concretely |
| R31 | [ACMA spam guidance](https://www.acma.gov.au/avoid-sending-spam) | Australian consent/identity/unsubscribe requirements |
| R32 | [GDPR legal text](https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng) | Data rights, minimization, and applicable processing basis; local channel rules remain separate |

## Autonomous discovery research and standards

The [detailed research review](autonomous-discovery-research.md) records the methods read, domain limits, and Bizdar-specific adaptations. The [discovery specification](../data-acquisition/autonomous-source-discovery.md) defines the product behavior and benchmarkable algorithms.

| ID | Primary source | Applied decision and limit |
|---|---|---|
| R33 | [Efficient Crawling for Scalable Web Data Acquisition, February 2026](https://arxiv.org/html/2602.11874v1) | Candidate adaptive frontier; statistical-file discovery does not establish business or sales yield |
| R34 | [TableSeek, September 2026](https://arxiv.org/html/2609.34157v1) | Bounded structure-preserving preview/refinement; table retrieval results are not open-web acquisition results |
| R35 | [Magneto, PVLDB 2025](https://www.vldb.org/pvldb/vol18/p2681-freire.pdf) | Candidate-generation/validation pattern for automatic mappings; local K2 substitution is untested |
| R36 | [DatasetResearch, August 2025](https://arxiv.org/html/2508.06960v1) | Evaluate discovered data through downstream utility; its NLP benchmark is not a lead-discovery benchmark |
| R37 | [Overture STAC catalog access](https://docs.overturemaps.org/getting-data/cloud-sources/) | Automatically resolve releases and assets, then freeze a run manifest |
| R38 | [CKAN 2.12 API documentation](https://docs.ckan.org/en/2.12/api/) | Public catalog search/resource inspection; check API success and actual portal access |
| R39 | [W3C DCAT 3](https://www.w3.org/TR/vocab-dcat-3/) | Catalog/dataset/distribution vocabulary and linked source discovery |
| R40 | [DCAT-US metadata schema](https://resources.data.gov/resources/dcat-us/) | Consume compatible catalog feeds; unknown metadata remains unknown |
| R41 | [schema.org Dataset](https://schema.org/Dataset) | Structured publisher metadata; validate actual resource content and permissions |
| R42 | [DuckDB Parquet processing](https://duckdb.org/docs/current/data/parquet/overview) | Local projection/filtering; measured transfer caps still apply |
| R43 | [SearXNG project/license](https://github.com/searxng/searxng) | Selected private self-hosted metasearch service; record AGPL notices and upstream dependencies |
| R44 | [SearXNG Search API](https://docs.searxng.org/dev/search_api.html) | JSON search endpoint, query/locale/page contracts; results require underlying source validation |
| R45 | [SearXNG outgoing settings](https://docs.searxng.org/admin/settings/settings_outgoing.html) | Bound outbound pools/timeouts and account for engine fan-out; pool size is not a whole-stack request budget |
| R46 | [SearXNG limiter](https://docs.searxng.org/admin/searx.limiter.html) | Incoming protection uses Valkey; separate private-client access from upstream throttling |
| R47 | [SearXNG search settings](https://docs.searxng.org/admin/settings/settings_search.html) | Enable JSON and preserve suspension on engine failures/access blocks |

These are design references, not a requirement to install each research repository. Reuse of code or weights requires its own license and runtime check. The baseline does not require paid search, paid LLM calls, or a generative agent framework.

## Model revision snapshot

The following repository revisions and license declarations were retrieved from the publisher's Hugging Face metadata API on 13 October 2026. They identify the reviewed release state, not tested binaries. Preserve exact artifact hashes at installation.

| Repository | Observed revision | Declared license |
|---|---|---|
| `IFM/K2-Type-0.9B` | `0648c43e30d20d85b621e3604c397f8af4d5b1de` | Apache-2.0 |
| `IFM/K2-Horizon-0.9B` | `383cb66347be4d361138e8157c2f8779b7440752` | Apache-2.0 |
| `fastino/GLiNER2.5-Decide` | `9d1bfb848cd16d93ee56ccbc59cd92bf0f284d90` | Apache-2.0 |
| `fastino/GLiNER2.5-multi-Decide` | `e173bca1f0c4217d7a55b3b0c705d5ece8a0218d` | Apache-2.0 |
| `convaiinnovations/laya` | `7b928d828b7b0e022f929d9bd2e44165aa270148` | Apache-2.0 |

mmBERT declares MIT and TabICL declares BSD-3-Clause in their linked cards. Software and weight licenses must both be captured. A model-card declaration is not a complete transitive license audit, and no assertion is made that all training data are openly licensed or available.

## Claim register

| Claim | Current status | What would establish it |
|---|---|---|
| K2-Type is the runtime model | Explicit user selection on 16 October 2026 | Hardware and domain acceptance remain unexecuted; selection does not prove accuracy |
| K2-Type beats Laya for Bizdar | Unproven | Paired task/language-specific held-out comparison |
| Bizdar predicts who will buy | Unproven | Matured outcomes, calibrated models, prospective policy test |
| Rankings yield more contribution | Unproven | Comparable sales-effort experiment with collected cash and costs |
| $0 provider spending | Architecture constraint | Locked dependency/source manifest and billable-service-free run |
| CPU/MPS K2 serving works | Unverified engineering work | Correctness parity, memory, and latency tests on selected host |
| International coverage is complete | Not claimed | No realistic complete global ground truth currently defined |
| Bizdar autonomously finds and ingests datasets | Required, not implemented | Empty-database bootstrap plus held-out catalog/dataset/mapping tests without user dataset inputs |
| Adaptive crawling improves acquisition efficiency | Unproven domain adaptation | More useful novel entities at comparable requests, bytes, CPU, and correctness than simple scheduling |
| SearXNG plus deeper crawling improves useful coverage | Selected design, unproven gain | Matched-budget catalog/search and 8/20/50-page experiments with supported-evidence metrics |
| Documentation structure and local links | Static checks performed at handoff | Link targets and fenced blocks checked; no application/runtime correctness implied |

## Refresh policy

Recheck model cards, licenses, source schemas, runtime compatibility, and contact-policy references before implementation and before adopting a new release. Newer checkpoints enter a challenger evaluation; they do not silently replace a pinned production model. Save a short record of the date, changed fact, affected document/adapter, and required regression checks.
