import http.client
import json
import unittest
from collection_model import parse_query,select,Collection,server


def ids(result):
    return [i["id"] for i in result["items"]]


class Grammar(unittest.TestCase):
    def test_defaults(self):
        q=parse_query("")
        self.assertEqual((q.limit,q.sort),(3,"id"))

    def test_valid(self):
        q=parse_query("station=north&min_c=-3&limit=5&sort=-temperature")
        self.assertEqual((q.station,q.min_c,q.limit,q.sort),("north",-3,5,"-temperature"))

    def test_invalid(self):
        for raw in ("x=1","station=","station=north&station=south",
                    "station=north&st%61tion=north","limit=0","limit=6",
                    "limit=01","min_c=1.5","min_c=101","sort=sql",
                    "status=ok","station=NORTH","q=%GG","q=%FF",
                    "q=%","q=%00","q=+","q="+("x"*41),"q=x&",
                    "q", "q="+("x"*513),"q=é"):
            with self.subTest(raw=raw),self.assertRaises(ValueError):
                parse_query(raw)

    def test_encoded_plus(self):
        self.assertEqual(parse_query("q=%2B").q,"+")
        self.assertEqual(parse_query("q=River+bank").q,"River bank")

    def test_utf8(self):
        self.assertEqual(parse_query("q=Caf%C3%A9").q,"Café")


class Selection(unittest.TestCase):
    def test_default_cap(self):
        d=select(parse_query(""))
        self.assertEqual((ids(d),d["matched"],d["truncated"]),(["obs-1","obs-2","obs-3"],5,True))

    def test_and(self):
        self.assertEqual(ids(select(parse_query("station=north&status=reviewed&min_c=19"))),["obs-1"])

    def test_empty(self):
        d=select(parse_query("station=unknown"))
        self.assertEqual(d,{"items":[],"matched":0,"truncated":False})

    def test_min_inclusive(self):
        self.assertEqual(ids(select(parse_query("min_c=19&limit=5"))),
                         ["obs-1","obs-2","obs-3","obs-4"])

    def test_casefold(self):
        self.assertEqual(ids(select(parse_query("q=RIVER"))),["obs-1","obs-3"])

    def test_unicode(self):
        self.assertEqual(ids(select(parse_query("q=CAF%C3%89"))),["obs-4"])
        self.assertEqual(ids(select(parse_query("q=cafe"))),[])

    def test_sort_ties(self):
        self.assertEqual(ids(select(parse_query("sort=temperature&limit=5"))),
                         ["obs-5","obs-1","obs-3","obs-2","obs-4"])
        self.assertEqual(ids(select(parse_query("sort=-temperature&limit=5"))),
                         ["obs-4","obs-2","obs-1","obs-3","obs-5"])

    def test_tie_not_input_order(self):
        from collection_model import DATA
        self.assertEqual(select(parse_query("sort=-temperature&limit=5")),
                         select(parse_query("sort=-temperature&limit=5"),reversed(DATA)))

    def test_limit_after_filter(self):
        d=select(parse_query("station=south&limit=1"))
        self.assertEqual((ids(d),d["matched"],d["truncated"]),(["obs-2"],2,True))

    def test_literal_plus(self):
        self.assertEqual(ids(select(parse_query("q=%2B"))),["obs-5"])


class Wire(unittest.TestCase):
    def request(self,path):
        with server(Collection) as port:
            c=http.client.HTTPConnection("127.0.0.1",port,timeout=2)
            try:
                c.request("GET",path)
                r=c.getresponse()
                return r.status,r.getheader("Content-Type"),json.loads(r.read())
            finally:
                c.close()

    def test_filter(self):
        status,media,d=self.request("/observations?station=north&status=reviewed")
        self.assertEqual((status,media,ids(d)),(200,"application/json",["obs-1","obs-5"]))

    def test_invalid(self):
        self.assertEqual(self.request("/observations?limit=999")[0],400)

    def test_empty(self):
        status,_,d=self.request("/observations?station=unknown")
        self.assertEqual((status,ids(d)),(200,[]))

    def test_unknown_path(self):
        self.assertEqual(self.request("/unknown")[0],404)

    def test_duplicate(self):
        self.assertEqual(self.request("/observations?limit=1&limit=2")[0],400)

    def test_encoded_search(self):
        status,_,d=self.request("/observations?q=Caf%C3%A9")
        self.assertEqual((status,ids(d)),(200,["obs-4"]))

    def test_item_link(self):
        _,_,d=self.request("/observations?limit=1")
        status,_,detail=self.request(d["items"][0]["href"])
        self.assertEqual((status,detail["id"]),(200,"obs-1"))
