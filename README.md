# UMP — Universal Microservice Protocol

Experimental v0.1.0-dev. A proposed interoperability contract for dynamically discovered, composed and provisioned services in intelligent systems. Not an established standard.

## Quick start

Requires Python 3.11+; the prototype uses only the standard library.

```sh
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python examples/demo.py
```

On PowerShell: `$env:PYTHONPATH = 'src'` before running the commands.

The demo starts with a text normalization capability, discovers a missing word-count capability, provisions it through a trusted local fixture, then passes the first task's output to the second. No generated or untrusted code is executed. This is an in-process proof of concept, not a distributed or secure production runtime.

- [Draft specification](spec/UMP-0.1.md)
- [Roadmap](ROADMAP.md)
- [Codex instructions](AGENTS.md)

License: [Apache License 2.0](LICENSE).
