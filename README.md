# REST API Design and Validation Toolkit

Orhan Engineering Labs (OEL) | Version 1.0.0 release candidate

An original educational companion to *HTTP and REST API Design* by İzzettin
Orhan (BOOK62). Explore interface semantics through executable local examples
and independently checkable outcomes rather than framework-specific recipes.

## What is included

- HTTP methods, status, negotiation, preconditions, framing, HTTP/2 and HTTP/3 models.
- Resource modeling, collections, pagination and asynchronous workflows.
- JSON Schema and a restricted OpenAPI teaching profile, problem details,
  replay receipts and optimistic concurrency.
- Synthetic authentication, authorization, admission and version evolution.
- Consumer verification, fault oracles, local measurements and governance.
- Integrated field-observation capstone.

Read [installation](docs/INSTALL.md), [laboratory map](docs/LABS.md),
[consumer guide](CONSUMER_GUIDE.md) and [verification scope](docs/VERIFICATION.md).

## Quick start (Linux)

Requires Python 3.12, OpenSSL CLI and the dependencies in requirements-contract.txt.
From the extracted project root:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-contract.txt
python -m unittest discover -s tests -v
python -m unittest discover -s tests -p test_capstone_registry.py -v
python examples/quickstart.py
```

Use only synthetic credentials on loopback. The tests start local servers
on ephemeral ports and generate temporary TLS material where applicable.
No paid cloud service or real account credentials are needed.

## Scope and status

This is teaching software, not a production API server, security assessment,
full OpenAPI validator or comprehensive HTTP conformance suite. Positive HTTP/3
wire verification is open; HTTP/3 offline models and diagnostic experiments
do not establish production HTTP/3 interoperability. The capstone uses
in-memory state. The full regression suite contains 763 tests. Actual local
results accompany the candidate release; GitHub Actions must be verified
separately when the repository is published.

## License

MIT — Copyright © 2026 İzzettin Orhan. See [LICENSE](LICENSE).
The MIT grant applies to this companion software and its included software
documentation, not to the separately published book or its cover. External
dependencies remain subject to their respective licenses.

Knowledge belongs to everyone.

Premium Knowledge. Accessible Prices.
