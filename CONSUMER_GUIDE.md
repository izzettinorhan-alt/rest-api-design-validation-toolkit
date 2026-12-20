# Field Observation Registry — Local Consumer Guide
Contract: OpenAPI 3.1.1; API information version 0.1.2.
This is a local teaching fixture, not the production registry or a hosted endpoint.

## Installation and replayable example
Use the toolkit directory in an isolated Python environment. Install the
pinned dependency with `python3 -m pip install -r requirements-contract.txt`.
The production build used the already-installed version.

```bash
python3 -m unittest discover -s tests -p test_consumer_model.py -v
```

```python
from consumer_model import Client, load_document
from contract_model import fixture
from gateway_model import server

doc = load_document()
with server(fixture(doc)) as port:
    client = Client(port, doc)
    new = {"id": "obs-2", "station": "north", "temperatureC": 11.3}
    created, read = client.create_and_read(new)
    assert created.status == 201
    assert read.status == 200 and read.body == new
```

## Expected outcomes
GET /observations/{id}: 200 observation, 404 not-found.
POST /observations: 201 observation with Location; 400 invalid request;
409 identifier conflict; 415 unsupported media.
All documented bodies are JSON in this fixture. Request input requires
identifier, station and bounded temperatureC; unknown properties are
rejected. Duplicate identifiers are not a replay guarantee.

The teaching consumer verifies exact response media, explicit framing,
body size, JSON/schema, declared headers and resource identity. It
returns declared failure outcomes; unexpected protocol or contract
behavior raises ContractError; a transport failure raises
TransportFailure. Neither triggers automatic retries. A failure after
POST does not establish whether the server committed. The consumer
uses a loopback-only fixed origin, not real credentials or TLS. Do not
reuse it as a production SDK.

The referenced examples reside in openapi_registry_documented.json.
Tests compare the six documented response examples to the HTTP fixture.
The example checker is a restricted artifact check, not comprehensive
OpenAPI validation. The fixture is in-memory, reset between tests.
