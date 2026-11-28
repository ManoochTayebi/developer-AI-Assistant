# Implementation plan and execution boundaries

1. Build the order service, six typed agent roles, LangGraph joins and versioned terminal reviews. Initialize a local Git repository and run independent checks in a disposable container.
2. Add bounded tool calls, role and path policies, hybrid knowledge retrieval and contract evidence.
3. Persist checkpoints and audit data in PostgreSQL. Distribute durable workflow jobs to competing workers with RabbitMQ.
4. Place the Docker daemon behind a fixed-operation launcher. Expose the backend, workers and a Streamlit operator view through Compose.
5. Exercise interruption, concurrent revisions, validation failures and recovery. Publish a reproducible interview walkthrough.

A work item owns one thread, worktree and branch. Each worker runs an entire graph segment. The graph stops at an interrupt and releases the worker. Design and integration can read the same revision concurrently. Testing writes only generated test files while security inspects source. An independent runner checks a Git snapshot using trusted rules. The simulated pull request identifies both target and candidate commits. The merge operation uses compare-and-swap so concurrent changes force fresh validation and review.
