"""Persistent optimistic concurrency lab, one JSON variant; not a general HTTP stack."""
from contextlib import closing
from dataclasses import dataclass
import json
import re
import sqlite3
from uuid import uuid4

from gateway_model import Quiet
from conditional_model import condition_status, parse_tags, valid_body, INITIAL

TARGET = "/drafts/local-a"


@dataclass(frozen=True)
class Snapshot:
    generation: str
    revision: int
    body: bytes

    @property
    def tag(self):
        return f'"{self.generation}-v{self.revision}"'


class RevisionStore:
    def __init__(self, path):
        self.path = str(path)
        with closing(self.connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS drafts (
                       id TEXT PRIMARY KEY, generation TEXT NOT NULL,
                       revision INTEGER NOT NULL, body BLOB NOT NULL)""")
            db.execute("INSERT OR IGNORE INTO drafts VALUES (?,?,?,?)",
                       ("local-a", uuid4().hex, 1, INITIAL))

    def connect(self):
        db=sqlite3.connect(self.path, isolation_level=None, timeout=3)
        db.execute("PRAGMA synchronous=FULL")
        return db

    @staticmethod
    def snapshot(db):
        row=db.execute("SELECT generation,revision,body FROM drafts WHERE id=?",
                       ("local-a",)).fetchone()
        return Snapshot(*row) if row else None

    def get(self):
        with closing(self.connect()) as db:
            return self.snapshot(db)

    def replace(self, body, if_match, if_none_match=None):
        if not isinstance(body,bytes) or len(body)>4096 or not valid_body(body):
            return 400,None
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                old=self.snapshot(db)
                if old is None:
                    return 404,None
                if if_match is None:
                    return 428,None
                # Concrete revision required by the teaching write policy.
                if parse_tags(if_match)==("*",):
                    return 400,None
                failed=condition_status("PUT",old.tag,if_match,if_none_match)
                if failed:
                    return failed,None
                cursor=db.execute(
                    "UPDATE drafts SET body=?,revision=revision+1 "
                    "WHERE id=? AND generation=? AND revision=?",
                    (body,"local-a",old.generation,old.revision))
                if cursor.rowcount!=1:
                    return 412,None
                new=self.snapshot(db)
                db.commit()
                return 204,new
            finally:
                if db.in_transaction:
                    db.rollback()


def fixture(store, *, drop_success=False):
    class Registry(Quiet):
        def respond(self,code,body=b"",tag=None):
            # Deliberately omit Content-Length on 204 and 304.
            self.send_response_only(code)
            if tag is not None:
                self.send_header("ETag",tag)
            self.send_header("Cache-Control","private, no-cache" if code in (200,304) else "no-store")
            if code==200 or body:
                self.send_header("Content-Type","application/json")
            if code not in (204,304):
                self.send_header("Content-Length",str(len(body)))
            self.send_header("Connection","close")
            self.end_headers()
            self.close_connection=True
            if body and self.command!="HEAD":
                try:
                    self.wfile.write(body)
                except (BrokenPipeError,ConnectionResetError):
                    pass

        def conditions(self):
            fields=[]
            for name in ("If-Match","If-None-Match"):
                values=self.headers.get_all(name)
                fields.append(",".join(values) if values else None)
            return fields

        def supported(self):
            # This profile handles entity-tag conditions only.
            return all(self.headers.get(name) is None for name in
                       ("If-Unmodified-Since","If-Modified-Since","If-Range","Range"))

        def do_GET(self):
            if self.path!=TARGET:
                self.respond(404)
                return
            if not self.supported():
                self.respond(400)
                return
            try:
                old=store.get()
                if old is None:
                    self.respond(404)
                    return
                code=condition_status(self.command,old.tag,*self.conditions())
            except ValueError:
                self.respond(400)
                return
            self.respond(code or 200,old.body if code is None else b"",
                         old.tag if code in (None,304) else None)

        do_HEAD=do_GET

        def do_PUT(self):
            if self.path!=TARGET:
                self.respond(404)
                return
            if not self.supported():
                self.respond(400)
                return
            if (self.headers.get_all("Content-Type")!=["application/json"]
                    or self.headers.get_all("Content-Encoding")):
                self.respond(415)
                return
            lengths=self.headers.get_all("Content-Length")
            if (self.headers.get_all("Transfer-Encoding") or not lengths
                    or len(lengths)!=1 or not re.fullmatch(r"[0-9]{1,4}",lengths[0])):
                self.respond(400)
                return
            if int(lengths[0])>4096:
                self.respond(413)
                return
            self.connection.settimeout(2)
            try:
                body=self.rfile.read(int(lengths[0]))
                if len(body)!=int(lengths[0]):
                    self.respond(400)
                    return
                code,new=store.replace(body,*self.conditions())
            except (ValueError,TimeoutError):
                self.respond(400)
                return
            except sqlite3.OperationalError:
                self.respond(503)
                return
            if code==204 and drop_success:
                self.close_connection=True
                return
            self.respond(code,b'{"error":"retrieve ETag and send If-Match"}' if code==428 else b"",
                         new.tag if new else None)
    return Registry
