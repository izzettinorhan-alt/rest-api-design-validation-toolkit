"""Small REST constraint demonstrations, not a general hypermedia/cache client."""
import http.client
import json
import re
from gateway_model import Quiet, server

OBSERVATION_REL = "https://example.invalid/rels/selected-observation"
PATH = re.compile(r"/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\Z")


def follow(document: dict, relation: str) -> str:
    """Restricted teaching profile: exactly one GET link per requested relation."""
    links = document.get("links")
    if not isinstance(links, list):
        raise ValueError("links must be a list")
    matches = [link for link in links if isinstance(link, dict)
               and link.get("rel") == relation]
    if len(matches) != 1:
        raise ValueError("relation absent or ambiguous")
    link = matches[0]
    target = link.get("href")
    if link.get("method") != "GET":
        raise ValueError("unsupported action")
    if not isinstance(target, str) or not PATH.fullmatch(target):
        raise ValueError("outside teaching path profile")
    return target


def entry(path: str) -> dict:
    return {"links": [{"rel": OBSERVATION_REL, "href": path, "method": "GET"}]}


def cache_policy(kind: str) -> str:
    """Local illustrative policy, not RFC cache-selection implementation."""
    return {"public_snapshot": "public, max-age=30",
            "user_view": "private, no-cache",
            "sensitive": "no-store"}[kind]


def handler(path: str):
    if not PATH.fullmatch(path) or path == "/registry":
        raise ValueError("invalid sample route")

    class Registry(Quiet):
        def do_GET(self):
            if self.path == "/registry":
                data = entry(path)
                policy = "no-store"
            elif self.path == path:
                data = {"observation_id":"obs-7","temperature_c":19,
                        "links":[{"rel":"self","href":path,"method":"GET"}]}
                policy = cache_policy("public_snapshot")
            else:
                self.reply(404,b"not found", [("Cache-Control","no-store")])
                return
            self.reply(200,json.dumps(data,separators=(",",":")).encode(),
                       [("Content-Type","application/json"),
                        ("Cache-Control",policy)])
    return Registry


def retrieve(port, path):
    if path != "/registry" and not PATH.fullmatch(path):
        raise ValueError("outside teaching path profile")
    c = http.client.HTTPConnection("127.0.0.1",port,timeout=2)
    try:
        c.request("GET",path)
        r=c.getresponse()
        return r.status, r.getheader("Content-Type"), r.getheader("Cache-Control"), r.read()
    finally:
        c.close()


def selected_observation(port):
    status,media,_,body=retrieve(port,"/registry")
    if status != 200 or media != "application/json":
        raise ValueError("unexpected entry response")
    target=follow(json.loads(body),OBSERVATION_REL)
    status,media,_,body=retrieve(port,target)
    if status != 200 or media != "application/json":
        raise ValueError("unexpected observation response")
    return json.loads(body)
