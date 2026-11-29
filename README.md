# Agentic software development platform

A local interview demonstrator for an 8,000-person IT services group moving from individual coding assistants to supervised development workflows. A developer submits an order-service specification, six specialized agents collaborate on a branch, and a human reviews both the design and the exact Git candidate. The exercises focus on the question at the heart of the case study. Which evidence can a developer trust when an internal API is poorly documented?

## Run it

Install Docker with Docker Compose v2, Git, Make and Python 3.11+. Start Docker Desktop or a Linux Docker daemon. The first build downloads images and Python packages. The default scripted mode runs locally without an LLM download or API key.

```sh
make up
docker compose ps
```

Open the [developer dashboard](http://localhost:8501). The [FastAPI explorer](http://localhost:8000/docs) exposes the same operations. Local credentials are generated once in the ignored `.env` file by `make setup`. The RabbitMQ management UI listens on loopback port 15672, using user `demo` and the generated `RABBIT_PASSWORD`.

1. Select **alice / orders**, open **Submit work**, choose **High-value order approval**, and submit it.
2. Open **Runs**, select the new run and click **Refresh**. At **design_review**, inspect the proposed files and steps, retrieved source references, the authorization contract and its probe.
3. Switch to **ruth / orders**, the synthetic reviewer. Approve the plan. The worker writes the implementation on the run branch. **Agent activity** shows public inputs, validated outputs and durations. **Tools & knowledge** shows the requests, authorization decisions and observations.
4. Refresh until **code_review**. Compare the diff with the acceptance criteria. Inspect the target and candidate SHAs, independent pytest results and Bandit output. Approve the simulated pull request to merge. The run becomes **completed**.
5. Open **Monitoring** for worker availability, queued and running workflows, terminal success rate, repairs, tool denials, model request counts and mean agent durations. Refresh the page as the run progresses.

The `orders` target repository lives in a Docker volume and is seeded from `sample_application/`. Demo merges affect that repository. The platform source has its own Git history. Clean checkouts are released after completed or rejected workflows. Branches and their evidence remain available. Shutdown preserves the database, broker and outstanding workspaces.

```sh
make down
make up
docker compose up -d --scale worker=3
docker compose logs --tail=50 worker
```

Two workers start by default. Set `WORKERS=3` in `.env` for a persistent change. Set `REPAIR_LIMIT` to change the three-repair budget. The Docker services bind host interfaces to loopback. The mock HTTP APIs and launcher are internal to Compose.

### CLI and tests

Run these commands from the repository root. The walkthrough uses the same backend, queue and reviewers as the dashboard. Both approvals are interactive by default.

```sh
docker compose exec -e API_URL=http://api:8000 api python -m demo.walkthrough high_value
docker compose exec -e API_URL=http://api:8000 api python -m demo.walkthrough pricing --scenario repair --approve-demo
make test
make integration
```

The second command simulates the two human decisions and merges into the synthetic target. Use a feature that is still unimplemented to see a first-attempt failure. Unit tests use test doubles for execution where indicated. Integration tests create their own temporary PostgreSQL database and Git repositories and exercise the real sandbox launcher. The standalone phase-one CLI uses in-memory checkpoints and local Docker. Install the dependencies in a virtual environment before running it.

```sh
python3.11 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
make terminal
```

### Live Ollama

Run Ollama on the host. If its background service is already running, skip `ollama serve`. In another terminal, pull the chat and embedding models. Small machines can select a smaller Qwen3 tag.

```sh
ollama serve
# In a second terminal
ollama pull qwen3
ollama pull all-minilm
make setup
```

Set these values in `.env`, then recreate the initialization job and workers. Initialization builds the vector index for the selected embedding model. Changing the embedding model requires reingestion.

```dotenv
LLM_MODE=live
OLLAMA_MODEL=qwen3
EMBEDDING_MODEL=all-minilm
OLLAMA_URL=http://host.docker.internal:11434
```

```sh
docker compose up -d --force-recreate init worker
docker compose logs init
```

On Linux the host Ollama listener must be reachable from the Docker bridge. Configure the listener and firewall for the local bridge. For a host-side terminal run, export `OLLAMA_URL=http://127.0.0.1:11434`. To switch back, set `LLM_MODE=mock` and recreate the same services. `EMBEDDING_MODE` can override the chat mode independently. Live mode calls LiteLLM's Ollama provider and Ollama's embedding endpoint. Scripted mode uses repeatable tool requests, feature fixtures and hashed token vectors. The UI labels both modes. A small model can produce an invalid plan or exhaust its action budget.

## Architecture

```mermaid
flowchart LR
  Dev[Developer or reviewer] --> UI[Streamlit]
  UI --> API[FastAPI and team policy]
  API --> DB[(PostgreSQL and pgvector)]
  DB --> P[Transactional outbox publisher]
  P --> Q[RabbitMQ]
  Q --> W[Pool of Python workers]
  W --> G[LangGraph with six agent roles]
  G <--> DB
  G --> L[LiteLLM] --> O[Local Ollama]
  G --> T[Tool gateway]
  T --> K[Knowledge and API catalog]
  K --> DB
  T --> M[FastAPI contract mocks]
  T --> S[Trusted launcher]
  S --> C[Ephemeral Docker containers]
  G --> V[Git version-control adapter]
  V --> R[(Order service branches and main)]
```

### Component interactions

```mermaid
flowchart TD
  API[Submit or resume] --> TX[Atomic run update and job insert]
  TX --> PUB[Publish with broker confirmation]
  PUB --> MSG[Durable workflow job ID]
  MSG --> LOCK[Worker acquires per-run PostgreSQL lock]
  LOCK --> THREAD[Load thread checkpoint]
  THREAD --> NODE[Execute graph node]
  NODE --> ROLE[Role prompt and Pydantic result schema]
  ROLE --> GATE[Authorized tools bound to one workspace]
  GATE --> KNOW[Team-filtered chunks and contract probes]
  GATE --> FILE[Source or generated test file]
  FILE --> PAY[Allowlisted Python files only]
  PAY --> BOX[Fixed sandbox operation]
  NODE --> EVENTS[Structured audit and evidence]
  NODE --> CKPT[Synchronous checkpoint]
  CKPT --> PARK[Persist interrupt or terminal status]
  PARK --> ACK[Acknowledge delivery]
```

| Component | Responsibility and implementation |
|---|---|
| FastAPI and policies | Validate specifications, enforce team visibility and reviewer permissions, record version-bound decisions, expose run details and metrics. Synthetic headers select identity and team. |
| PostgreSQL | Store run summaries, transactional jobs, audit records, worker heartbeats, and full LangGraph checkpoints. Run IDs are thread IDs. |
| RabbitMQ and workers | Distribute complete workflow segments. Workers publish ready outbox rows, use one delivery at a time and continue broker heartbeats during execution. Worker death releases the advisory lock and leaves the delivery available for recovery. |
| LangGraph | Schedule parallel branches, join them and route deterministic outcomes. The findings reducer combines updates from independent checks. A checkpointed interrupt parks a run without occupying a worker. |
| LLM and tool gateways | LiteLLM handles live inference. Bounded JSON actions request named tools. Ordinary Python validates each request against role, arguments and workspace path. The merge operation belongs to the orchestrator. |
| Knowledge retrieval | Chunk documents by paragraph, embed locally, and combine cosine similarity with PostgreSQL full-text rank. Filter by team and embedding model before ranking. Each result carries a source and chunk ID. |
| API catalog and mocks | Resolve published OpenAPI schemas and inspect Python ASTs of a legacy pricing client and test to infer missing fields. Exercise fixed HTTP probes. A successful pricing example leaves the broader schema classified as inferred. Unknown requirements appear in the design interrupt. |
| Local Git | Create a worktree and branch per run from a known base. Commit validated changes, combine the latest target and candidate, and store a simulated PR ID, diff and evidence. Git stores immutable code artifacts. |
| Independent validation | Execute three fixed operations in separate disposable containers. Protected acceptance tests include real HTTP contract checks against an in-process mock. A trusted feature marker preserves prior acceptance coverage on subsequent merges. |
| Dashboard | Reads and writes through FastAPI. Reviewers inspect revisions, decisions and evidence. Monitoring queries team-scoped events and live worker heartbeats. |

### Graph and approval semantics

```mermaid
flowchart TD
  A[Architecture] --> D[Design]
  A --> I[Integration]
  D --> P[Consolidate plan]
  I --> P
  P --> H{Design interrupt}
  H -->|changes| A
  H -->|reject| X[Cancelled]
  H -->|approve| DEV[Development]
  DEV --> T[Testing]
  DEV --> S[Security]
  T --> V{Deterministic validation}
  S --> V
  V -->|failed| R{Repair budget}
  R -->|remaining| DEV
  R -->|exhausted| ESC[Human intervention]
  V -->|passed| PR[Commit and prepare simulated PR]
  PR -->|conflict| CF[Conflict requires a human]
  PR --> CI{Independent CI on snapshot}
  CI -->|failed| R
  CI -->|passed| HR{Code review interrupt}
  HR -->|reject| X
  HR -->|changes| DEV
  HR -->|approve| CAS{Target still current?}
  CAS -->|yes| END[Merge approved SHA]
  CAS -->|no| PR
```

All three examples use design review, including the high-risk order policy. A design digest covers the specification, plan, architecture, integration evidence, base revision and current review feedback. Code review binds the candidate SHA and target SHA. Both API decisions also carry the exact interrupt ID. A target change forces candidate preparation, independent CI and a fresh review. A content conflict stops the run for human resolution.

### End-to-end sequence

```mermaid
sequenceDiagram
  actor Developer
  participant API
  participant DB as PostgreSQL
  participant MQ as RabbitMQ
  participant W as Available worker
  participant S as Sandbox launcher
  participant Git
  Developer->>API: Submit spec and criteria
  API->>DB: Insert run and job in one transaction
  W->>MQ: Publish ready job and consume delivery
  W->>Git: Create run branch and worktree
  W->>DB: Checkpoint plan and design interrupt
  W->>MQ: ACK and release worker
  Developer->>API: Reviewer approves design version
  API->>DB: Insert resume job
  W->>MQ: Receive resume delivery
  W->>S: Run generated tests, acceptance suite and scan
  S-->>W: Exit status and bounded output
  W->>Git: Commit and prepare candidate against main
  W->>S: Independently check immutable snapshot
  W->>DB: Save evidence and code interrupt
  W->>MQ: ACK
  Developer->>API: Reviewer approves target and candidate
  W->>MQ: Receive new resume delivery
  W->>Git: Compare and swap target to approved revision
  W->>DB: Persist outcome
  W->>MQ: ACK
```

## Inspectable agent contracts

| Agent | Example input | Example public output |
|---|---|---|
| Architecture | High-value specification, source tree, architecture guideline | Change `orders/service.py` while preserving the injectable internal client. |
| Design | Acceptance criteria and architecture | Files, steps to check permission and log decisions, authorization and audit dependencies. |
| Integration | API notes, legacy callers/tests, OpenAPI and probe responses | `/pricing`, inferred `price` field, two source references, matched sample and unresolved questions for a reviewer. |
| Development | Approved plan, source observations, schema evidence and failure text | Authorized file writes and implementation summary. The loop can inspect the diff or run tests. |
| Testing | Source, specification and criteria | Generated test path and coverage, plus a separate deterministic execution result. |
| Security | Source, security guidance and policies | Inspected files and review findings, followed by mandatory Bandit results. |

During validation, testing can write only its own test module. Security reads the source tree. Candidate CI reads exact Git blobs into new containers and uses process exit codes to decide whether checks passed. The mock fixture deliberately knows the three sample changes. Custom specifications can be submitted and explored in live mode. For a custom ID, independent CI runs the protected regression suite and prior features. The review displays this coverage so the reviewer can assess the additional custom criteria. Scripted mode escalates unknown work items before implementation.

## Demonstration scenarios

| # | Exercise | What to observe |
|---|---|---|
| 1 | Submit high-value approval and approve twice. | Unchanged behaviour at EUR 100,000, an explicit permission above it, fail-closed upstream errors and an audit event. Main advances only after code approval. |
| 2 | On an unimplemented feature choose **repair**. | The scripted first edit misses a requirement. Development receives the failed output and repairs the next attempt. |
| 3 | Reject a design as ruth. | Cancelled run and no implementation. |
| 4 | Leave the design or code review open, stop and restart with `make down` and `make up`, then approve it. | The same thread and interrupt survive. Another worker may handle the decision. |
| 5 | Submit pricing and expand the integration inputs and tools. | Ranked RAG sources, legacy AST evidence, inferred schema and a matched HTTP probe. |
| 6 | Choose **missing**. | The unknown rebate endpoint has no probe. Approval requires an owner resolution in the review notes. Request changes or reject if it remains unresolved. |
| 7 | Choose **denied**. | The development fixture requests merge. The gateway denies it and records the observation. The final orchestrator node owns the merge operation. |
| 8 | Submit items as alice and bob in orders and eva in finance. | Independent threads, branches and jobs. Eva cannot inspect orders runs. The broker integration test parks ten items across two worker processes after an actual unacknowledged delivery is redelivered. |
| 9 | Start audit and high-value from the same unmodified base and bring both to code review. Merge one, then approve the stale candidate. | Both edit the audit emission site. Git reports a conflict. The run preserves evidence and leaves main at the reviewed revision. |
| 10 | During an active graph segment restart its worker with `docker compose restart worker` in the local demo. | An unacknowledged delivery can be redelivered. Check job attempts, checkpoints and worker identity. A deterministic process-death test covers the checkpoint window. |
| 11 | Choose **security**. | The fixture inserts an assertion into business code. Mandatory Bandit findings survive retries and block candidate creation. |
| 12 | Choose **traversal**. | A relative path toward another run is denied before a file is opened. Tests also exercise absolute paths, linked paths and protected files. |

Each merge persists for future runs. The automated conflict and repair tests create fresh repositories, so their results are independent of the order in which you use the dashboard.

## Repository guide

| Location | Start here to understand |
|---|---|
| `demo/models.py`, `graph.py`, `agents.py` | Typed state, graph edges, approval decisions, prompts, schemas and bounded action loop |
| `demo/tools.py`, `knowledge.py`, `catalog.py` | Authorization, retrieval, legacy discovery and synthetic probes |
| `demo/api.py`, `policy.py`, `worker.py`, `db.py` | Run lifecycle, human permissions, durable queue processing and checkpoints |
| `demo/git.py`, `sandbox.py`, `launcher.py` | Version-control interface, snapshot selection and isolated execution |
| `sample_application/`, `demo/mock_api.py` | Order service and internal authorization, pricing and audit HTTP endpoints |
| `examples/work_items/`, `examples/fixtures/`, `knowledge/` | Synthetic work, scripted model edits, guidelines, legacy code and API examples |
| `validation/`, `tests/` | Operator-owned checks inside the sandbox and control-plane tests |
| `dashboard/`, `database/`, `infrastructure/` | Streamlit entry point, relational schema and container definitions |
| `docs/architecture.md` | Incremental implementation plan and execution boundaries |

## Interview design decisions

**Build vs. reuse.** LangGraph supplies parallel scheduling, typed updates, interrupts and checkpoints. RabbitMQ supplies durable distribution and redelivery. PostgreSQL supplies locking, persistence and vector search. Git supplies immutable IDs and conflict detection. The platform defines its own role permissions, evidence classification, acceptance policies and version-bound review. An MCP server could expose the same tool schemas later while preserving the gateway's authorization checks.

**Workflow granularity.** One worker owns a whole graph segment. This keeps repository ownership and recovery understandable. Heavy sandboxes can limit throughput even with many workers. Node-level distribution would require artifact transfer, scheduling and stronger coordination. Separate control and execution pools are a plausible enterprise scaling step.

**Evidence and governance.** A retrieved document is a lead. The catalog attaches ownership, version, verification status and evidence. The probe demonstrates a specific request and response. Production verification also needs provider-owned schemas, versioning, negative cases and review. Both the inferred pricing contract and the unknown rebate example make that distinction visible.

**Failure and recovery.** Outbox and broker confirmation can produce duplicate messages. Jobs have IDs, bounded processing attempts and per-run database locks. A redelivery inspects the checkpoint before replaying a resume. Audit events may repeat after a crash. Model or infrastructure errors can exhaust the three job attempts independently of the code repair budget. A failure, exhausted repair budget or Git conflict stays visible for human intervention. Resolve the issue and submit a follow-up item. In-flight node side effects can repeat. Permission-limited file replacement and revision-bound Git promotion constrain the effect.

**Security boundary.** All identities, documents and API data are synthetic. Anyone with local UI access can select a reviewer. This is suitable for a single operator's rehearsal. Only the launcher holds the daemon socket, which conveys host-equivalent privileges. Run it on a trusted development machine. Sandboxes run as UID 65534 with no network, no socket, a read-only root, dropped capabilities, CPU/memory/process/file limits, timeouts and disposable tmpfs. The launcher sends source in the request body. Each container gets its own temporary filesystem. Ordinary Docker shares the host kernel. Untrusted code can influence a test harness in its own container. Protected CI, review, a separate scan and fresh containers reduce exposure. Production needs stronger execution isolation, identity, secret management and a hardened independent validation service.

**Operational limits.** The demo uses a single machine, local Git and transactional PostgreSQL, exact vector scans and modest artifact sizes. The broker, database and daemon are single points of failure. Logs, Git refs and evidence accumulate on disk. Database backups, long-term artifact retention, model evaluation and stronger isolation between tenants require enterprise work. Statistics count recorded executions. Success rate uses terminal runs including cancellations. The dashboard refreshes on interaction or the Refresh button.

### Azure deployment mapping

| Local demonstrator | Enterprise architecture |
|---|---|
| JSON work items | Azure Boards |
| Local Git | Azure Repos |
| Local validation runner | Azure Pipelines |
| Docker Compose | Azure Kubernetes Service |
| Local container images | Azure Container Registry |
| Ollama | Approved enterprise LLM endpoints |
| Synthetic identities | Microsoft Entra ID |
| Local configuration | Azure Key Vault and workload identities |
| Local PostgreSQL | Azure Database for PostgreSQL |
| Local artifacts | Azure Blob Storage |
| Structured logs and metrics | OpenTelemetry and Azure Monitor |

The graph, checkpointing, queue, Git operations, RAG storage, container execution, tests and scanner run locally as real software. The enterprise, identities, PR records, internal APIs and scripted model responses are educational simulations. In Azure, a version-control adapter would create Azure Repos branches and PRs. Branch policies would require reviewer identity and an Azure Pipelines result on the exact revision. Workload identities would scope access to each repository and Key Vault secret. RabbitMQ can remain a workflow broker or be replaced behind the job contract. Hosting the demonstrator's source on GitHub is optional.
