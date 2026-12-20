"""SQLite-backed single-operation replay laboratory; not a production service."""
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import re
import sqlite3
from uuid import uuid4

from gateway_model import Quiet
from problem_model import strict_decode

KEY = re.compile(r'"([A-Za-z0-9_-]{1,64})"')
STATION = re.compile(r"[a-z][a-z0-9-]{0,31}")
TARGET = "/observations"


class Mismatch(Exception):
    pass


class Capacity(Exception):
    pass


class InjectedFailure(Exception):
    pass


@dataclass(frozen=True)
class Result:
    status: int
    location: str
    body: bytes
    replayed: bool


def key_value(fields):
    if not fields or len(fields) != 1:
        raise ValueError("one quoted key required")
    match = KEY.fullmatch(fields[0])
    if not match:
        raise ValueError("outside key profile")
    return match[1]


def validate(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 4096:
        raise ValueError("body limit")
    obj = strict_decode(raw)
    if (not isinstance(obj, dict) or set(obj) != {"station", "temperatureC"}
            or not isinstance(obj["station"], str)
            or not STATION.fullmatch(obj["station"])
            or type(obj["temperatureC"]) not in (int, float)
            or not -90 <= obj["temperatureC"] <= 70):
        raise ValueError("invalid observation")
    return obj


class Store:
    def __init__(self, path, capacity=32):
        self.path = str(path)
        self.capacity = capacity
        with closing(self.connect()) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS observations (
              id TEXT PRIMARY KEY, actor TEXT NOT NULL, body BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS receipts (
              actor TEXT NOT NULL, operation TEXT NOT NULL, idem_key TEXT NOT NULL,
              fingerprint TEXT NOT NULL, status INTEGER NOT NULL,
              location TEXT NOT NULL, body BLOB NOT NULL,
              PRIMARY KEY(actor, operation, idem_key)
            );
            """)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=3, isolation_level=None)
        db.execute("PRAGMA synchronous=FULL")
        return db

    def create(self, actor, key, raw, *, fail_after_insert=False):
        # The fixed operation includes method, target and representation media policy.
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key):
            raise ValueError("invalid key")
        reading = validate(raw)
        operation = "POST /observations application/json v1"
        digest = hashlib.sha256(raw).hexdigest()
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                old = db.execute(
                    "SELECT fingerprint,status,location,body FROM receipts "
                    "WHERE actor=? AND operation=? AND idem_key=?",
                    (actor,operation,key)).fetchone()
                if old:
                    if old[0] != digest:
                        raise Mismatch()
                    result = Result(old[1],old[2],old[3],True)
                else:
                    count = db.execute("SELECT count(*) FROM receipts").fetchone()[0]
                    if count >= self.capacity:
                        raise Capacity()
                    ident = "obs-" + uuid4().hex
                    location = TARGET + "/" + ident
                    body = json.dumps(dict(reading, id=ident), separators=(",",":"),
                                      allow_nan=False).encode()
                    db.execute("INSERT INTO observations VALUES (?,?,?)",(ident,actor,body))
                    if fail_after_insert:
                        raise InjectedFailure()
                    db.execute("INSERT INTO receipts VALUES (?,?,?,?,?,?,?)",
                               (actor,operation,key,digest,201,location,body))
                    result = Result(201,location,body,False)
                db.commit()
                return result
            except BaseException:
                db.rollback()
                raise

    def get(self, actor, ident):
        with closing(self.connect()) as db:
            row = db.execute("SELECT body FROM observations WHERE actor=? AND id=?",
                             (actor,ident)).fetchone()
            return row[0] if row else None

    def counts(self):
        with closing(self.connect()) as db:
            return tuple(db.execute(
                "SELECT (SELECT count(*) FROM observations),"
                "(SELECT count(*) FROM receipts)").fetchone())


def fixture(store, actor="instrument-a", *, drop_new_reply=False):
    """Actor is trusted fixture configuration, not a client-authentication scheme."""
    class Registry(Quiet):
        def error(self, status, code):
            body = json.dumps({"type":"https://registry.example/problems/"+code,
                               "status":status,"title":code}).encode()
            self.reply(status,body,[("Content-Type","application/problem+json"),
                                   ("Cache-Control","no-store")])

        def do_POST(self):
            if self.path != TARGET:
                self.error(404,"not-found")
                return
            try:
                key = key_value(self.headers.get_all("Idempotency-Key"))
            except ValueError:
                self.error(400,"invalid-key")
                return
            if self.headers.get_all("Content-Type") != ["application/json"]:
                self.error(415,"unsupported-media")
                return
            lengths = self.headers.get_all("Content-Length")
            if (self.headers.get_all("Transfer-Encoding") or not lengths
                    or len(lengths)!=1 or not re.fullmatch(r"[0-9]{1,4}",lengths[0])
                    or not 0 < int(lengths[0]) <= 4096):
                self.error(400,"invalid-length")
                return
            self.connection.settimeout(2)
            try:
                raw = self.rfile.read(int(lengths[0]))
                if len(raw)!=int(lengths[0]):
                    raise ValueError("incomplete")
                result=store.create(actor,key,raw)
            except (ValueError,TimeoutError,RecursionError):
                self.error(400,"invalid-reading")
                return
            except Mismatch:
                self.error(422,"key-payload-mismatch")
                return
            except Capacity:
                self.error(503,"receipt-capacity")
                return
            except sqlite3.OperationalError:
                # Conservative failure; do not assert that no change occurred.
                self.error(503,"storage-unavailable")
                return
            if drop_new_reply and not result.replayed:
                self.close_connection=True
                return
            self.reply(result.status,result.body,[("Content-Type","application/json"),
                       ("Location",result.location),("Cache-Control","no-store")])

        def do_GET(self):
            match=re.fullmatch(r"/observations/(obs-[0-9a-f]{32})",self.path)
            body=store.get(actor,match[1]) if match else None
            if body is None:
                self.error(404,"not-found")
            else:
                self.reply(200,body,[("Content-Type","application/json"),
                                    ("Cache-Control","no-store")])
    return Registry
