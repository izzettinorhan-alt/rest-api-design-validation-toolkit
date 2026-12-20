"""Bounded synthetic pagination model: offset, live keyset, snapshot handles."""
from dataclasses import dataclass
import json
import re
import secrets
import threading
import time
from urllib.parse import parse_qsl, urlencode
from gateway_model import Quiet, server
from resource_model import checked_id


@dataclass(frozen=True)
class Row:
    sequence: int
    identifier: str
    station: str

    @property
    def key(self):
        return self.sequence,self.identifier


def ordered(rows,station=None):
    return sorted((r for r in rows if station is None or r.station==station),
                  key=lambda r:r.key)


def checked_limit(limit):
    if type(limit) is not int or not 1<=limit<=5:
        raise ValueError("invalid limit")


def offset_page(rows,offset,limit):
    checked_limit(limit)
    if type(offset) is not int or offset<0:
        raise ValueError("invalid offset")
    return ordered(rows)[offset:offset+limit]


def live_page(rows,after,limit):
    checked_limit(limit)
    return [r for r in ordered(rows)
            if after is None or r.key>after][:limit]


class CursorError(ValueError):
    pass


class CapacityError(RuntimeError):
    pass


@dataclass(frozen=True)
class Continuation:
    rows: tuple
    position: int
    station: str | None
    limit: int
    expires: float


class SnapshotPager:
    """Process-local immutable snapshots; not durable storage or authorization."""
    def __init__(self,clock=time.monotonic,ttl=60,capacity=128):
        if ttl<=0 or capacity<1:
            raise ValueError("invalid configuration")
        self.clock,self.ttl,self.capacity=clock,ttl,capacity
        self.tokens={}
        self.lock=threading.Lock()

    def page(self,rows,station=None,limit=2,cursor=None):
        checked_limit(limit)
        if station is not None:
            checked_id(station)
        with self.lock:
            now=self.clock()
            self.tokens={k:v for k,v in self.tokens.items() if now<v.expires}
            if cursor is None:
                if len(rows)>1000:
                    raise CapacityError("snapshot row limit")
                snapshot=tuple(ordered(rows,station))
                if len({r.identifier for r in snapshot})!=len(snapshot):
                    raise ValueError("duplicate identifier")
                c=Continuation(snapshot,0,station,limit,now+self.ttl)
            else:
                c=self.tokens.get(cursor)
                if c is None or (station,limit)!=(c.station,c.limit):
                    raise CursorError("invalid or expired cursor")
            end=c.position+limit
            items=list(c.rows[c.position:end])
            token=None
            if end<len(c.rows):
                if len(self.tokens)>=self.capacity:
                    raise CapacityError("cursor capacity")
                token=secrets.token_urlsafe(18)
                while token in self.tokens:
                    token=secrets.token_urlsafe(18)
                self.tokens[token]=Continuation(c.rows,end,station,limit,c.expires)
            return items,token


def parse_request(raw):
    if len(raw)>256 or not raw.isascii() or re.search(r"%(?![0-9a-fA-F]{2})",raw):
        raise ValueError("invalid query")
    pairs=parse_qsl(raw,keep_blank_values=True,strict_parsing=True,
                    encoding="utf-8",errors="strict",max_num_fields=3)
    params={}
    for name,val in pairs:
        if name not in {"station","limit","cursor"} or name in params or not val:
            raise ValueError("invalid query")
        params[name]=val
    if "limit" in params:
        if not re.fullmatch(r"[1-5]",params["limit"]):
            raise ValueError("invalid limit")
        params["limit"]=int(params["limit"])
    if "cursor" in params and not re.fullmatch(r"[A-Za-z0-9_-]{24}",params["cursor"]):
        raise CursorError("invalid or expired cursor")
    return params


ROWS=[Row(10,"obs-a","north"),Row(20,"obs-b","north"),
      Row(20,"obs-c","north"),Row(30,"obs-d","south"),Row(40,"obs-e","south")]


def handler(rows,pager):
    class Paged(Quiet):
        def do_GET(self):
            path,_,raw=self.path.partition("?")
            if path!="/observations":
                code,body=404,{"error":"not found"}
            else:
                try:
                    params=parse_request(raw)
                    items,token=pager.page(rows,**params)
                    link=None
                    if token is not None:
                        q={"limit":params.get("limit",2),"cursor":token}
                        if "station" in params:
                            q["station"]=params["station"]
                        link=path+"?"+urlencode(q)
                    code,body=200,{"items":[r.identifier for r in items],"next":link}
                except CursorError:
                    code,body=400,{"error":"invalid or expired cursor"}
                except ValueError:
                    code,body=400,{"error":"invalid query"}
                except CapacityError:
                    code,body=503,{"error":"pagination capacity"}
            self.reply(code,json.dumps(body).encode(),
                       [("Content-Type","application/json"),("Cache-Control","no-store")])
    return Paged
