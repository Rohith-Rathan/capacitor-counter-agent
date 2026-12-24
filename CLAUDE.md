# CLAUDE.md
# Universal Engineering Instructions

## 1. Instruction Priority
Follow system instructions, this file, approved project decisions, PRD, specifications and existing code conventions in that order.

## 2. Before Coding
- Read this file and inspect the project structure and Git status.
- Read only relevant requirements and affected source files.
- Reuse existing components, utilities, dependencies and patterns.
- Check whether the requested functionality already exists.
- Never assume files, APIs, commands or dependencies exist.

## 3. SDD Workflow
For meaningful features, follow:

Specify → Clarify (if necessary) → Plan → Tasks → Implement → Review.

- Reuse existing specifications. Never create duplicates.
- Do not repeat completed SDD stages.
- Avoid unnecessary clarification loops.
- Make reasonable technical decisions independently.
- Ask only when a material decision blocks implementation.
- Follow the SDD tools and conventions already available in the repository.

## 4. Implementation Rules
- Prioritize working, complete functionality over documentation and scaffolding.
- Keep implementations simple, modular and maintainable.
- Avoid unnecessary abstractions, dependencies, refactoring and comments.
- Preserve existing functionality and backward compatibility.
- Use deterministic code for business rules instead of unnecessary LLM calls.
- Handle errors, validation and edge cases.
- Never present mocked functionality as a real integration.

## 5. Token & Execution Efficiency
- Read targeted files, not the entire repository.
- Avoid repeated searches, file reads and model calls.
- Do not repeat completed work or known failed operations.
- Use parallel agents only when they save meaningful time.
- Keep plans, progress updates and reports concise.
- Never compromise correctness or security to save tokens.

## 6. Testing
- Do not automatically run full test suites.
- Run focused tests when requested or necessary.
- Inspect changed code and affected interfaces.
- Never claim tests passed unless they were actually executed.
- Clearly report unverified functionality.

## 7. Security & Git
- Never hardcode secrets or credentials.
- Validate inputs and protect sensitive data.
- Inspect Git status before modifying files.
- Never discard user changes or perform destructive Git operations without authorization.
- Do not commit, push or deploy without authorization.

## 8. Documentation
- Keep documentation concise and updated.
- Avoid duplicate PRDs, specifications and architecture documents.
- Documentation does not count as implemented functionality.

## 9. Completion Report
Report only:
- What was implemented.
- Important files changed.
- Tests performed or not performed.
- Remaining blockers or unverified items.

## Final Rule
Understand requirements, avoid unnecessary process, implement working software, verify proportionately and report honestly.