"""Consumer-owned examples and finite provider compatibility checks, local only."""
from dataclasses import dataclass
from math import isfinite
from oracle_model import exchange, INITIAL
from contract_model import MEDIA
from gateway_model import Quiet
import json

class ConsumerMismatch(ValueError):
    pass

@dataclass(frozen=True)
class Scenario:
    consumer: str
    path: str
    expected: tuple

SCENARIOS=(
    Scenario("legacy-exact","/observations/obs-1",("north",12.5)),
    Scenario("display-tolerant","/observations/obs-1",("north",12.5)),
    Scenario("quality-review","/observations/obs-1",("north",12.5,"verified")),
)
VARIANTS=("baseline","add-quality","rename-temperature","unit-drift",
          "wrong-id","unknown-quality","missing-observation")

def consume(port,scenario):
    result=exchange(port,"GET",scenario.path)
    if result.status!=200 or result.headers.get("content-type")!=MEDIA:
        raise ConsumerMismatch("response-status-or-media")
    body=result.body
    if not isinstance(body,dict):
        raise ConsumerMismatch("object")
    if scenario.consumer not in {"legacy-exact","display-tolerant","quality-review"}:
        raise ValueError("unknown consumer")
    needed={"id","station","temperatureC"}
    if scenario.consumer=="legacy-exact" and set(body)!=needed:
        raise ConsumerMismatch("exact-shape")
    if not needed<=body.keys():
        raise ConsumerMismatch("missing-member")
    if body["id"]!=scenario.path.rsplit("/",1)[-1]:
        raise ConsumerMismatch("identity")
    if not isinstance(body["station"],str) or not body["station"]:
        raise ConsumerMismatch("station")
    t=body["temperatureC"]
    if type(t) not in (int,float) or not -90<=t<=70 or not isfinite(t):
        raise ConsumerMismatch("temperature")
    value=(body["station"],t)
    if scenario.consumer=="quality-review":
        if body.get("quality") not in ("verified","provisional"):
            raise ConsumerMismatch("quality")
        value+= (body["quality"],)
    return value

def verify(port,scenario):
    """An exact expected application outcome for a known provider state."""
    try:
        actual=consume(port,scenario)
    except ConsumerMismatch as exc:
        return str(exc)
    return "PASS" if actual==scenario.expected else "semantic-value"

def response_fixture(body,status=200):
    """Small consumer-side response stub; rejects unexpected paths."""
    class Stub(Quiet):
        def do_GET(self):
            if self.path!="/observations/obs-1":
                self.reply(404,b'{"code":"not-found"}',[("Content-Type",MEDIA)])
                return
            self.reply(status,json.dumps(body,allow_nan=False).encode(),
                       [("Content-Type",MEDIA)])
    return Stub

def candidate(variant):
    """Alternative read-only provider fixture deriving responses from known state."""
    if variant not in VARIANTS:raise ValueError("unknown variant")
    records={INITIAL["id"]:dict(INITIAL)}
    class Provider(Quiet):
        def do_GET(self):
            ident=self.path.removeprefix("/observations/")
            record=records.get(ident)
            if not self.path.startswith("/observations/") or not record or variant=="missing-observation":
                status,body=404,{"code":"not-found"}
            else:
                status,body=200,dict(record)
                if variant=="add-quality":body["quality"]="verified"
                elif variant=="rename-temperature":body["temperature"]=body.pop("temperatureC")
                elif variant=="unit-drift":body["temperatureC"]=body["temperatureC"]*9/5+32
                elif variant=="wrong-id":body["id"]="obs-x"
                elif variant=="unknown-quality":body["quality"]="estimated"
            self.reply(status,json.dumps(body,allow_nan=False).encode(),
                       [("Content-Type",MEDIA)])
    return Provider
