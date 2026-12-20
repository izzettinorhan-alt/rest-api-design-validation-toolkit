"""Restricted resource identifiers and read-only registry fixture."""
import json
import re
from dataclasses import dataclass
from gateway_model import Quiet, server

ID = re.compile(r"[a-z][a-z0-9-]{0,31}\Z")
STATION_REL = "https://example.invalid/rels/station"
OBSERVATIONS_REL = "https://example.invalid/rels/observations"


def checked_id(value: str) -> str:
    if not isinstance(value,str) or not ID.fullmatch(value):
        raise ValueError("outside identifier profile")
    return value


def observation_uri(obs_id: str) -> str:
    return "/observations/" + checked_id(obs_id)


def station_uri(station_id: str) -> str:
    return "/stations/" + checked_id(station_id)


def membership_uri(station_id: str) -> str:
    return station_uri(station_id) + "/observations"


@dataclass(frozen=True)
class Observation:
    identifier: str
    station: str
    temperature_c: int

    def __post_init__(self):
        checked_id(self.identifier)
        checked_id(self.station)

    def representation(self) -> dict:
        return {"id":self.identifier,"temperature_c":self.temperature_c,
                "links":[{"rel":"self","href":observation_uri(self.identifier)},
                         {"rel":STATION_REL,"href":station_uri(self.station)}]}


class Registry:
    def __init__(self, stations, observations):
        self.stations = frozenset(checked_id(s) for s in stations)
        self.observations = {}
        for obs in observations:
            if obs.identifier in self.observations:
                raise ValueError("duplicate identity")
            if obs.station not in self.stations:
                raise ValueError("unknown station")
            self.observations[obs.identifier] = obs

    def membership(self, station):
        if station not in self.stations:
            raise KeyError(station)
        return sorted((o for o in self.observations.values()
                       if o.station == station), key=lambda o:o.identifier)

    def resolve(self, path):
        # Exact paths only; no normalization, query parsing or percent decoding.
        for obs in self.observations.values():
            if path == observation_uri(obs.identifier):
                return 200, obs.representation(), []
            if path == "/records/" + obs.identifier:
                return 308, None, [("Location",observation_uri(obs.identifier))]
        for station in self.stations:
            if path == station_uri(station):
                return 200, {"id":station,"links":[
                    {"rel":"self","href":station_uri(station)},
                    {"rel":OBSERVATIONS_REL,"href":membership_uri(station)}]}, []
            if path == membership_uri(station):
                return 200, {"items":[o.representation()
                                       for o in self.membership(station)],
                             "links":[{"rel":"self","href":path}]}, []
        return 404, {"error":"not found"}, []


def sample(station="north"):
    return Registry(["north","south","empty"],[
        Observation("obs-7",station,19),Observation("obs-8","south",21)])


def handler(registry):
    class RegistryHandler(Quiet):
        def do_GET(self):
            code,document,fields=registry.resolve(self.path)
            body=b"" if document is None else json.dumps(document).encode()
            if document is not None:
                fields.append(("Content-Type","application/json"))
            fields.append(("Cache-Control","no-store"))
            self.reply(code,body,fields)
    return RegistryHandler
