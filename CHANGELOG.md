# Changelog

## Unreleased

- Consolidated containerized regression evidence for HTTP, distributed workflows, Factory, Cognitive, Adaptive, Studio, federation and the Kubernetes lab.
- Recorded five successful artifact corruption regressions and five worker restarts in the latest baseline.
- Added a fail-closed release-readiness evaluator for the exact commit and artifact manifest.
- Added governance, contribution and UEP templates.
- Recorded open image advisories and missing interoperability evidence in the [final audit](docs/audits/final-audit.md).
- Add explicit Studio, AI and Full profiles, fix transient local ownership checks and provide read-only cleanup inventory.
- Tighten Docker build contexts, declare a non-root Helm user and verify Studio on a cold build in CI.
- Record narrowly scoped test-image cleanup and production blockers in the [cleanup report](docs/audits/final-cleanup-report.md).
