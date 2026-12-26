# Project Rules

These rules apply to every phase of the Shramii Voice AI Agent project: planning, design, implementation, review, documentation, and delivery.

## Architecture and flow

- Start from the assignment requirements and define the expected behavior before choosing files or abstractions.
- Keep the architecture clear and proportionate to the project. Each module should have a focused responsibility and explicit inputs and outputs.
- Keep the end-to-end flow easy to follow. Make agent transitions, conditional routing, data ownership, and human handoffs visible in code and documentation.
- Use clear boundaries between orchestration, model calls, retrieval, persistence, integrations, and user-facing simulation.
- Avoid unnecessary layers, duplicate sources of truth, circular dependencies, and tightly coupled modules.
- Prefer a small number of cohesive modules over a large number of tiny files or one oversized file.

## Code quality and maintainability

- Keep every file readable, modular, maintainable, and appropriately sized. Do not dump hundreds or thousands of lines into a file when the code can be organized cleanly.
- Use descriptive names, consistent types and schemas, and focused functions. Keep configuration separate from business logic.
- Choose straightforward implementations that are easy to explain and change. Add abstractions only when they remove real duplication or clarify a boundary.
- Optimize for actual needs and avoid unnecessary dependencies, repeated database or model calls, and avoidable work. Do not trade clarity or correctness for speculative optimization.
- Keep documentation and examples aligned with the behavior of the code.

## Edge cases and failure boundaries

- Define and handle invalid, incomplete, ambiguous, duplicate, and unexpected inputs at the boundary where they enter the system.
- Make failure behavior explicit for model calls, retrieval, databases, integrations, and scheduling. Use bounded retries only where retrying is safe; surface unrecoverable failures clearly.
- Preserve a useful audit trail for customer responses, agent decisions, schedule changes, and handoffs without logging secrets.
- Protect scheduling invariants, especially preventing a technician from receiving two bookings for the same slot. Make operations idempotent where retries could otherwise duplicate work.
- Route urgent, unclear, unsupported, or unsafe cases to a human with a concise reason. Respect requests to stop contact and prevent later automated calls.
- Do not silently invent customer details, prices, availability, or answers. If required information is missing, ask for it or hand the case to a human.

## Working through each phase

- Before a phase, identify its goal, inputs, expected result, and dependencies.
- Make focused changes that advance the current phase; avoid unrelated cleanup or speculative features.
- After a phase, summarize what changed, relevant assumptions, known limitations, and any remaining work.
- Keep the implementation explainable for the assignment review. Be able to describe why each component exists and how failures move through the system.
- When a requirement is ambiguous, use the simplest safe behavior consistent with the assignment and record the assumption.

## GitHub workflow

- Keep this project connected to the user's repository: https://github.com/Navadeep206/Voice-Ai-Agent.
- At the end of every completed phase, review the phase changes, create a focused Git commit, and push it to the repository before starting the next phase.
- Use a clear commit message that names the completed phase and its main outcome.
- Do not include secrets, credentials, local environment files, generated databases, or unrelated files in a commit. Keep secrets in ignored local configuration and provide safe example configuration when needed.
- After pushing, verify that the push succeeded and report the commit identifier and phase outcome.
- If the remote has changes that are not present locally, inspect and integrate them before pushing; do not force-push or overwrite remote work.
