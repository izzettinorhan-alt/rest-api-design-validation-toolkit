"""A bounded local create/read workflow with a synthetic token."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from capstone_registry import Lab, fixture, request, READ, WRITE
from gateway_model import server

def main():
    lab = Lab()
    token = lab.issue("alice", "north", [READ, WRITE])
    body = {"id": "obs-new", "station": "ridge", "temperatureC": 18.0}
    with server(fixture(lab)) as port:
        status, fields, created = request(port, "POST", "/observations", token, body)
        assert status == 201 and created == body
        status, _, retrieved = request(port, "GET", fields["location"], token)
        assert status == 200 and retrieved == body
    print("Create/retrieve PASS")

if __name__ == "__main__":
    main()
