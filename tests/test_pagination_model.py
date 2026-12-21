import unittest
import http.client
import json
from pagination_model import (Row,ROWS,offset_page,live_page,SnapshotPager,
                              CursorError,CapacityError,parse_request,handler,server)


def ids(rows):
    return [r.identifier for r in rows]


class OffsetAndLive(unittest.TestCase):
    def test_offset_insert_duplicate(self):
        first=offset_page(ROWS,0,2)
        changed=[Row(5,"obs-z","north")]+ROWS
        second=offset_page(changed,2,2)
        self.assertEqual(ids(first),["obs-a","obs-b"])
        self.assertEqual(ids(second),["obs-b","obs-c"])

    def test_offset_delete_skip(self):
        first=offset_page(ROWS,0,2)
        second=offset_page(ROWS[1:],2,2)
        self.assertEqual(ids(first+second),["obs-a","obs-b","obs-d","obs-e"])

    def test_live_tie(self):
        first=live_page(ROWS,None,2)
        second=live_page(ROWS,first[-1].key,2)
        self.assertEqual(ids(second),["obs-c","obs-d"])

    def test_live_insert_before(self):
        first=live_page(ROWS,None,2)
        second=live_page([Row(5,"obs-z","north")]+ROWS,first[-1].key,2)
        self.assertEqual(ids(second),["obs-c","obs-d"])

    def test_live_insert_after(self):
        first=live_page(ROWS,None,2)
        changed=ROWS+[Row(25,"obs-z","north")]
        self.assertEqual(ids(live_page(changed,first[-1].key,2)),["obs-c","obs-z"])

    def test_live_moving_key(self):
        first=live_page(ROWS,None,2)
        moved=[Row(35,"obs-a","north")]+ROWS[1:]
        self.assertIn("obs-a",ids(live_page(moved,first[-1].key,5)))

    def test_invalid_limit(self):
        with self.assertRaises(ValueError):
            offset_page(ROWS,0,0)


class Snapshot(unittest.TestCase):
    def setUp(self):
        self.now=100
        self.p=SnapshotPager(clock=lambda:self.now,ttl=10)

    def test_snapshot_mutations(self):
        a,t=self.p.page(ROWS)
        changed=[Row(5,"obs-z","north")]+ROWS[2:]
        b,t=self.p.page(changed,cursor=t)
        c,t=self.p.page(changed,cursor=t)
        self.assertEqual(ids(a+b+c),ids(ROWS))
        self.assertIsNone(t)

    def test_terminal_empty(self):
        self.assertEqual(self.p.page([],limit=2),([],None))

    def test_exact_end(self):
        self.assertIsNone(self.p.page(ROWS,limit=5)[1])

    def test_scope(self):
        _,t=self.p.page(ROWS,station="north")
        with self.assertRaises(CursorError):
            self.p.page(ROWS,station="south",cursor=t)

    def test_limit(self):
        _,t=self.p.page(ROWS)
        with self.assertRaises(CursorError):
            self.p.page(ROWS,limit=3,cursor=t)

    def test_expire_boundary(self):
        _,t=self.p.page(ROWS)
        self.now=110
        with self.assertRaises(CursorError):
            self.p.page(ROWS,cursor=t)

    def test_no_extension(self):
        _,t=self.p.page(ROWS)
        self.now=109
        _,t2=self.p.page(ROWS,cursor=t)
        self.now=110
        with self.assertRaises(CursorError):
            self.p.page(ROWS,cursor=t2)

    def test_retry_same_items(self):
        _,t=self.p.page(ROWS)
        self.assertEqual(self.p.page([],cursor=t)[0],self.p.page(ROWS,cursor=t)[0])

    def test_unknown(self):
        with self.assertRaises(CursorError):
            self.p.page(ROWS,cursor="unknown")

    def test_capacity(self):
        p=SnapshotPager(capacity=1,clock=lambda:self.now,ttl=10)
        p.page(ROWS)
        with self.assertRaises(CapacityError):
            p.page(ROWS)
        self.now=110
        self.assertIsNotNone(p.page(ROWS)[1])

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            self.p.page(ROWS+[ROWS[0]])

    def test_parse_invalid(self):
        for raw in ("limit=0","limit=1&limit=2","x=1","cursor=bad","station="):
            with self.subTest(raw=raw),self.assertRaises(ValueError):
                parse_request(raw)


class Wire(unittest.TestCase):
    def request(self,port,path):
        c=http.client.HTTPConnection("127.0.0.1",port,timeout=2)
        try:
            c.request("GET",path)
            r=c.getresponse()
            return r.status,json.loads(r.read())
        finally:
            c.close()

    def test_follow(self):
        with server(handler(ROWS,SnapshotPager())) as port:
            code,a=self.request(port,"/observations")
            self.assertEqual(code,200)
            _,b=self.request(port,a["next"])
            _,c=self.request(port,b["next"])
            self.assertEqual(a["items"]+b["items"]+c["items"],ids(ROWS))
            self.assertIsNone(c["next"])

    def test_snapshot_wire(self):
        rows=list(ROWS)
        with server(handler(rows,SnapshotPager())) as port:
            _,a=self.request(port,"/observations")
            rows[:]=[Row(5,"obs-z","north")]
            _,b=self.request(port,a["next"])
            self.assertEqual(b["items"],["obs-c","obs-d"])

    def test_invalid(self):
        with server(handler(ROWS,SnapshotPager())) as port:
            self.assertEqual(self.request(port,"/observations?cursor=bad")[0],400)

    def test_expired(self):
        now=[0]
        with server(handler(ROWS,SnapshotPager(clock=lambda:now[0],ttl=10))) as port:
            _,a=self.request(port,"/observations")
            now[0]=10
            self.assertEqual(self.request(port,a["next"])[0],400)

    def test_capacity(self):
        with server(handler(ROWS,SnapshotPager(capacity=1))) as port:
            self.assertEqual(self.request(port,"/observations")[0],200)
            self.assertEqual(self.request(port,"/observations")[0],503)

    def test_station_scope(self):
        with server(handler(ROWS,SnapshotPager())) as port:
            _,a=self.request(port,"/observations?station=north")
            self.assertEqual(self.request(port,a["next"])[1]["items"],["obs-c"])
            self.assertEqual(self.request(port,a["next"].replace("north","south"))[0],400)
