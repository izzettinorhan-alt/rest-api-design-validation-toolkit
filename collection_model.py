"""Strict, small query profile for synthetic public observations."""
from dataclasses import dataclass
import json
import re
from urllib.parse import parse_qsl
from gateway_model import Quiet, server
from resource_model import checked_id, observation_uri

FIELDS = {"station","status","min_c","q","sort","limit"}


@dataclass(frozen=True)
class Query:
    station: str | None = None
    status: str | None = None
    min_c: int | None = None
    q: str | None = None
    sort: str = "id"
    limit: int = 3


def integer(s,low,high):
    if not re.fullmatch(r"-?(?:0|[1-9][0-9]{0,2})",s):
        raise ValueError("invalid integer")
    n=int(s)
    if not low<=n<=high:
        raise ValueError("outside bounds")
    return n


def parse_query(raw):
    if len(raw)>512 or not raw.isascii() or any(ord(c)<33 or ord(c)>126 for c in raw):
        raise ValueError("outside query encoding profile")
    if re.search(r"%(?![0-9A-Fa-f]{2})",raw):
        raise ValueError("invalid percent encoding")
    pairs=parse_qsl(raw,keep_blank_values=True,strict_parsing=True,
                    encoding="utf-8",errors="strict",max_num_fields=6)
    values={}
    for key,value in pairs:
        if key not in FIELDS or key in values or not value:
            raise ValueError("unknown, repeated or blank parameter")
        values[key]=value
    if "station" in values:
        checked_id(values["station"])
    if "status" in values and values["status"] not in {"reviewed","pending"}:
        raise ValueError("invalid status")
    if "min_c" in values:
        values["min_c"]=integer(values["min_c"],-100,100)
    if "limit" in values:
        values["limit"]=integer(values["limit"],1,5)
    if "sort" in values and values["sort"] not in {"id","temperature","-temperature"}:
        raise ValueError("invalid sort")
    if "q" in values and (len(values["q"])>40 or
                           not values["q"].isprintable() or
                           not values["q"].strip()):
        raise ValueError("invalid search text")
    return Query(**values)


DATA = (
    ("obs-1","north","reviewed",19,"River bank"),
    ("obs-2","south","pending",21,"Lake shore"),
    ("obs-3","north","pending",19,"River bridge"),
    ("obs-4","south","reviewed",24,"Café garden"),
    ("obs-5","north","reviewed",17,"Hill + valley"),
)


def select(query, rows=DATA):
    """Query must be constructed by parse_query; fixed public teaching dataset."""
    matches=[]
    for ident,station,status,temp,label in rows:
        if query.station is not None and station!=query.station:
            continue
        if query.status is not None and status!=query.status:
            continue
        if query.min_c is not None and temp<query.min_c:
            continue
        if query.q is not None and query.q.casefold() not in label.casefold():
            continue
        matches.append((ident,station,status,temp,label))
    matches.sort(key=lambda r:r[0])
    if query.sort!="id":
        matches.sort(key=lambda r:r[3],reverse=query.sort=="-temperature")
    items=[item(r) for r in matches[:query.limit]]
    return {"items":items,"matched":len(matches),
            "truncated":len(matches)>query.limit}


def item(row):
    i,s,status,t,label=row
    return {"id":i,"station":s,"status":status,"temperature_c":t,
            "label":label,"href":observation_uri(i)}


class Collection(Quiet):
    def do_GET(self):
        path,sep,raw=self.path.partition("?")
        if path!="/observations":
            row=next((r for r in DATA if observation_uri(r[0])==path),None)
            if row is not None and not sep:
                self.reply(200,json.dumps(item(row)).encode(),
                           [("Content-Type","application/json"),("Cache-Control","no-store")])
            else:
                self.reply(404,b'{"error":"not found"}',
                           [("Content-Type","application/json")])
            return
        try:
            body=select(parse_query(raw))
            code=200
        except ValueError:
            body={"error":"invalid query"}
            code=400
        self.reply(code,json.dumps(body).encode(),
                   [("Content-Type","application/json"),
                    ("Cache-Control","no-store")])
