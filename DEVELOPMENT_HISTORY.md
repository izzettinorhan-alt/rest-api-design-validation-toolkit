# Development history

Historical prototype notes. For current installation and licensing see README.md and LICENSE.

Version 0.02 adds method_model.py and its deterministic state and retry-policy tests.
This model is separate from the loopback HTTP server. It does not implement real
network retries, HTTP/2, HTTP/3, concurrency, authentication, or durable storage.

Version 0.03 adds status_model.py: a second local HTTP/1.1 fixture and
a deterministic next-step classifier. These examples do not implement an
actual job queue, proxy, authentication service or production validator.

Version 0.04 adds negotiation_model.py: a restricted Accept and
Accept-Encoding parser plus local JSON/CSV and gzip response examples.
This is not a complete HTTP negotiation parser or a cache implementation.

Version 0.05 adds conditional_model.py, a stateful loopback-only draft
fixture with restricted entity-tag conditions and in-process atomic replacement.
No generalized HTTP cache, distributed transaction, or durable validator service.

Version 0.06 adds framing_model.py: bounded offline response prefix parsing,
plus a loopback retrieval listener for fixed-length, chunked, bodyless and
persistent-connection observations. Not a production parser or server.

Version 0.07 adds h2_model.py, a bounded frame envelope, flow-credit model
and HPACK dynamic table accounting model. h2_wire_probe.py optionally uses
a curl build with HTTP2 to perform a single real cleartext local exchange.
Run: python3 h2_wire_probe.py
It is a one-request fixture, not a complete HTTP/2 or HPACK implementation.

Version 0.08 adds h3_model.py: generic QUIC variable-length integers,
bounded HTTP/3 frame envelopes, stream classes, server GOAWAY threshold,
simplified QPACK availability and early-data policy. Not a QUIC stack.
Optional python3 h3_timeout_probe.py uses HTTP3-capable curl with an
intentionally silent UDP loopback listener; a timeout is the expected
result. This is not an HTTP/3 handshake or HTTP exchange.

Version 0.09 adds gateway_model.py, ordered field filtering, public
ingress metadata reconstruction, a narrow Max-Forwards decision model
and two loopback HTTP/1.1 fixtures for fixed GET routes and failure cases.
Not a production gateway, general proxy, security filter or HTTP/2/3
translator. No external target selection, TLS or authentication.

Version 0.10 adds diagnostic_model.py (separate status, completion,
tool outcome, contract verification and transport-version evidence)
and diagnostic_probe.py, an optional integrated local curl exercise.
Run python3 diagnostic_probe.py with curl HTTP2/HTTP3 support.
The HTTP/3 portion remains an expected timeout, not a successful H3 exchange.
Timing samples illustrate controlled diagnostics, not protocol benchmarks.

Version 0.11 adds rest_model.py, a restricted fictional JSON link
profile and local GET-only registry with two alternative route layouts.
Tests demonstrate relation-driven retrieval, no hidden selection for
these GETs, and emitted cache directives. Not a general hypermedia client,
cache implementation, REST conformance certification or production API.

Version 0.12 adds resource_model.py, a restricted identifier policy,
independent observation resources, station collections, typed JSON links
and explicit 308 redirects from known former paths. Local GET fixture
only; no actual mutation, persistence, authorization, full URI parser or
general link/redirect client.

Version 0.13 adds collection_model.py with a bounded form-style query
profile, exact filters, case-folded literal substring search, stable
ordering, explicit capped result metadata, and local detail retrieval.
Separate static, public teaching dataset. Not a database query system,
production search or parser security implementation, authorization
framework or pagination engine.

Version 0.14 adds pagination_model.py: offset and live composite-key
models plus process-local bounded immutable snapshots with opaque random
continuation handles, fixed expiry/scope, and a local GET-only fixture.
Synthetic public dataset, not a SQL implementation, distributed snapshot
system, authentication mechanism or production cursor service.

Version 0.15 adds workflow_model.py: an in-memory operation lifecycle,
state-dependent fictional JSON links, acceptance/status/result fixture
and test-controlled separate worker thread. No automatic worker startup,
real export generation, durable queue, cross-process synchronization or
idempotent submission. Terminal jobs retained until store reset.

Version 0.16 adds openapi_registry.json and contract_model.py: pinned OpenAPI
3.1.1 and explicit Draft 2020-12 dialect, a restricted profile checker,
a jsonschema-backed instance checker, and loopback GET/POST fixture.
Install in a virtual environment with:
    python3 -m pip install -r requirements-contract.txt
Run the new tests:
    python3 -m unittest discover -s tests -p test_contract_model.py -v
This is not a full OpenAPI validator or production REST service. No
authentication, persistent storage, distributed concurrency, complete HTTP
parsing, or idempotent creation guarantees. The exact media type policy
and reference resolution are intentionally restricted.

Version 0.17 adds schema_model.py, an isolated Draft 2020-12
representation exercise, with conditional fields, null and omission,
opt-in date checking, escaped JSON Pointer diagnostic locations,
composition and finite compatibility comparisons. Run:
    python3 -m unittest discover -s tests -p test_schema_model.py -v
The new schema is an experimental profile, not an unannounced change
to the v0.16 HTTP contract. No general schema-diff proof, input parser,
production semantic validation, or HTTP error protocol is implemented.

Version 0.18 adds problem_model.py: limited RFC 9457 JSON problem
response producer, validation-only local HTTP fixture, explicit status
dispatch, safe diagnostic field locations, and bounded retry advice
with a supplied clock. Run:
    python3 -m unittest discover -s tests -p test_problem_model.py -v
The fixture uses a reserved example domain and synthetic problem
occurrences. It is not a general Problem Details parser, HTTP-date
validator, rate limiter, live fault injector, or automatic retry client.
No actual resource creation or upstream execution is performed.

Version 0.19 adds idempotency_model.py: one bounded SQLite transaction
for observation creation and key receipt, exact-byte binding, scoped
keys, local HTTP response-loss test, concurrent writers, rollback,
and child-process exit exercises. Run:
    python3 -m unittest discover -s tests -p test_idempotency_model.py -v
Use the toolkit directory and local temporary database files.
Idempotency-Key uses a restricted quoted string profile from the
November 2026 Internet-Draft, not a general Structured Fields parser.
Actor identity is trusted fixture configuration, not authentication.
No expiry, distributed storage, external side effects, or physical
power-loss guarantee. Capacity stops new keys but permits old replay.

Version 0.20 adds concurrency_model.py: a separate persistent draft
fixture using SQLite, generation/revision entity tags, conditional
replacement, read validation, and synchronized conflicting writes.
Run from the toolkit directory:
    python3 -m unittest discover -s tests -p test_concurrency_model.py -v
The limited profile stores accepted JSON bytes unchanged, requires a
concrete strong tag for successful replacement, rejects wildcard
writes and unsupported date/range conditions, and returns 204 without
Content-Length. It is not a general HTTP precondition evaluator or a
production optimistic locking service; no auth, multi-variant behavior,
external writers, or integration with the idempotency fixture is claimed.

Version 0.21 adds auth_model.py: a synthetic opaque-token table and
verified local HTTPS fixture, expiry/not-before, issuer and audience
checks, revocation, authority unavailability, and trusted identity
context. OpenSSL CLI is needed to generate a temporary test certificate.
Run from the toolkit directory:
    python3 -m unittest discover -s tests -p test_auth_model.py -v
Certificates and tokens are ephemeral; no credentials retained in
test artifacts. Tests explicitly trust only the local test certificate
and verify hostname mismatch and untrusted-certificate rejection.
Not OAuth issuance, token introspection protocol, JWT verification,
authorization, sender-constrained credentials, production trust
infrastructure, or a hardened TLS/HTTP server.

Version 0.22 adds authorization_model.py, using the previous
synthetic bearer verification and local HTTPS fixture. It tests
tenant-scoped lists and details, operation scopes, owner-only edits,
independent review, explicit output projection, input allowlists,
and atomic in-memory state transitions. Run:
    python3 -m unittest discover -s tests -p test_authorization_model.py -v
The OpenSSL CLI creates ephemeral certificate material during tests.
Grant records are trusted synthetic authority records, not client
headers. The policy is intentionally limited; no live identity provider,
distributed grants, database authorization or full security audit.

Version 0.23 adds admission_model.py: a bounded fixed-window quota
with explicit costs, known subject partitions, nonblocking global
in-flight admission, and local HTTPS examples of 429/503, request
bounds and Retry-After. Run:
    python3 -m unittest discover -s tests -p test_admission_model.py -v
Test time is injected; TLS certificate is generated temporarily by
OpenSSL. Concurrent admitted work is controlled with a test event.
No distributed rate limiter, queue, actual overload benchmark, edge
defense, general proxy parser, or RateLimit draft implementation.

Version 0.24 adds version_model.py: two versioned views of a shared
in-memory observation, separate real Draft 2020-12 input/output
schemas, strict consumer compatibility cases, cross-version revision
checks, RFC 9745 Deprecation and RFC 8594 Sunset fields, and a local
migration resource. Run:
    python3 -m unittest discover -s tests -p test_version_model.py -v
The dates and retirement are synthetic, controlled by a test clock.
The v1 replacement preserves the v2-only note; adapted PUT returns
no ETag and requires fresh GET. Not a generic version router,
OpenAPI diff proof, real migration, auth service or retirement scheduler.

Version 0.25 adds openapi_registry_documented.json (description revision
0.1.2), CONSUMER_GUIDE.md, and consumer_model.py. The previous contract
is unchanged; seven body examples, one path parameter and one Location
example are validated, and six response examples are replayed against
the real local fixture. The consumer verifies bounds, framing, JSON,
schema, status, Location and returned identity; no automatic retries.
Run:
    python3 -m unittest discover -s tests -p test_consumer_model.py -v
No complete OpenAPI validation, SDK generator, general HTTP client,
external service or production security claims.

### Contract oracle and negative cases (Chapter 26)

Run `python3 -m unittest discover -s tests -p test_oracle_model.py -v`.
The oracle exercises 22 independently enumerated local HTTP scenarios,
five intentionally faulty alternative providers, and two corpus checks.
It observes specific resource identities and states; it is not a complete
state snapshot, production security test, or full OpenAPI validator.

### Consumer-driven verification (Chapter 27)

Run `python3 -m unittest discover -s tests -p test_consumer_verification.py -v`.
Six consumer response-stub checks and 21 provider/consumer pair checks
exercise a three-consumer, seven-variant compatibility matrix. This is an
educational manually defined scenario model, not Pact or a contract broker.
Candidate providers are separate read-only fixtures, not new API releases.

### Interface performance (Chapter 28)

Run `python3 -m unittest discover -s tests -p test_performance_model.py -v`
and `python3 performance_model.py`. The bounded loopback workload compares
identity and precompressed gzip content with conditional revalidation,
including separate seed accounting and raw timing samples. It is not a
production benchmark or complete cache/negotiation implementation.

### Governance and release review (Chapter 29)

Run `python3 -m unittest discover -s tests -p test_governance_model.py -v`.
Structural changes are conservatively classified, and the record evaluator
checks candidate/build bindings, evidence bytes and scoped review records.
Synthetic eligible cases test policy only; they are not actual approvals.
The evaluator does not authenticate approvers, attest execution or deploy.

### Integrated capstone (Chapter 30)

Run `python3 -m unittest discover -s tests -p test_capstone_registry.py -v`.
The local fixture integrates synthetic authentication, tenant/owner policy,
schema-backed creation and conditional correction, and bound snapshot cursors.
Cleartext loopback with synthetic tokens only. In-memory state, restricted
HTTP grammar and preserved narrow original OpenAPI artifact: not a production
API, complete contract, OAuth server or durable replay implementation.
