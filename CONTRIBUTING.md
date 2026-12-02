# Contributing to UMP

Read [AGENTS.md](AGENTS.md), [SECURITY.md](SECURITY.md) and the affected specification. For interoperable changes, start with a [UEP](proposals/README.md) describing versions, compatibility and tests. Keep protocol requirements portable across implementations.

Use the [installation guide](README.md), [worker SDK guide](docs/worker-sdk.md) and [integration report](docs/audits/integration-report.md) to select the relevant profile.

```sh
sh tests/integration/run.sh
sh tests/distributed/run.sh
sh tests/release/run.sh
```

Changes to Factory, Cognitive, Adaptive, Studio, federation or the Kubernetes lab need the corresponding container suite. Record the commit, environment, failures and skipped cases. Preserve independent authorization and demo separation.

Open a scoped PR with evidence, affected versions, and rollout and rollback implications. Contributions follow Apache 2.0. Report security issues via the [security policy](SECURITY.md).
