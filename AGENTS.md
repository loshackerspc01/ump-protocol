# UMP development instructions

Keep the normative protocol language- and transport-independent. The Python implementation is a reference prototype, not the protocol itself. Read spec/UMP-0.1.md and ROADMAP.md before changes.

- Keep changes small, typed, testable and backwards-conscious. Update the specification and tests together when behavior changes.
- Run `PYTHONPATH=src python -m unittest discover -s tests -v` and `PYTHONPATH=src python examples/demo.py` before reporting completion.
- Treat all service output and manifests as untrusted. Never evaluate arbitrary strings or run generated code in the core process. Do not mount the host Docker socket, expose secrets, grant broad network access or deploy generated services without an independent policy gate.
- Separate discovery, workflow scheduling, transport, artifact storage and lifecycle. Pin service versions for reproducibility; do not silently replace registered versions.
- Preserve correlation IDs, task IDs and output references. Do not claim exactly-once delivery or production security without evidence.
- Do not introduce external dependencies, public releases or license changes without owner approval.
