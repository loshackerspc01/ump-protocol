# UMP governance

The repository owner retains authority over maintainership, repository permissions, acceptance of normative changes, risk acceptance and publication. A proposed role or approval in a pull request grants no permission.

## Decisions

Submit changes through a pull request connected to an issue or an enhancement proposal. Maintainers record the scope, alternatives, compatibility, security consequences, evidence and decision in the review. The owner resolves outstanding disputes. Wire-protocol changes require a reviewed UEP and associated tests before a specification update.

Track protocol, binding, schema, service and library versions independently. Incompatible changes use a new version and a migration path. A deprecation identifies affected profiles, migration and planned removal. Document experimental features and require explicit configuration for activation.

## Safety and release

Critical findings block stable release. High-severity findings require remediation or an explicit owner decision with evidence, scope and review date. Use private security reporting and coordinate disclosure. Release evidence binds checks to the candidate commit and exact artifact manifest. The owner authorizes publication.

See the [UEP process](proposals/README.md), [contribution guide](CONTRIBUTING.md), [security policy](SECURITY.md) and [release gate](docs/audits/release-readiness.md).
