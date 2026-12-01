# UMP Studio integration profile 0.6

Studio is a web client of the [distributed](UMP-0.2.md), [Factory](UMP-0.3.md), [cognitive](UMP-0.4.md) and [adaptive](UMP-0.5.md) interfaces. Implementations MAY adapt presentation and transport to a browser. Runtime, Registry, Artifact Store, Factory and Policy maintain their independent authority.

## Read models and identity

Studio MUST apply owner scope to workflows, events, artifacts, approvals, knowledge and adaptive evidence. A client MUST NOT infer operational health from a registered manifest alone. A topology SHOULD identify whether an edge is a declared dependency or was observed in execution. Unavailable metrics and absent evidence MUST be distinguishable from measured zero. Demo data and actions MUST be isolated from operational data and credentials.

A workflow revision MUST contain the official workflow-definition document. Visual coordinates MAY be stored independently. The editor MUST validate structural and binding rules before delegated submission. A state-changing request MUST be authorized at the server and bound to a user identity. Repeated submission of the same operation MUST preserve the same Runtime identity. Independent approval MUST always verify the same immutable candidate digest and passing current evidence at Policy Engine.

## Events and projection

Consumers MUST scope a subscription to authorized resources. Events SHOULD contain stable message identifiers and carry a cursor suitable for replay. Projections MUST derive durable status from their source-of-truth interfaces. Events MUST NOT contain secrets or source payloads merely to render a status update. A read model MUST NOT authorize execution or approval. Retention gaps require reading a fresh authorized snapshot.

## Extensible instance identity

A Studio topology node identifies an instance with `instance_id`. Future descriptors MAY also carry `environment_id`, `cluster_id`, `service_namespace`, `trust_domain`, `deployment_region` and `remote_capability_reference`. This profile defines a local instance. Network routing and trust across instances require a separate federation profile.
