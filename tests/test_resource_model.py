import http.client
import json
import unittest
from resource_model import (checked_id, observation_uri, station_uri,
                            membership_uri, Observation, Registry, sample,
                            handler, server, STATION_REL, OBSERVATIONS_REL)


class Identity(unittest.TestCase):
    def test_id(self):
        self.assertEqual(checked_id("obs-7"),"obs-7")

    def test_invalid(self):
        for value in ("","OBS-7","7obs","a/b","a%2Fb","a?b","a#b",
                      "a b","a"*33,None,"ä"):
            with self.subTest(value=value),self.assertRaises(ValueError):
                checked_id(value)

    def test_uri(self):
        self.assertEqual(observation_uri("obs-7"),"/observations/obs-7")
        self.assertEqual(station_uri("north"),"/stations/north")
        self.assertEqual(membership_uri("north"),"/stations/north/observations")

    def test_identity_across_membership(self):
        a=sample("north").observations["obs-7"].representation()
        b=sample("south").observations["obs-7"].representation()
        self.assertEqual(a["links"][0],b["links"][0])
        self.assertNotEqual(a["links"][1],b["links"][1])

    def test_duplicate_id(self):
        with self.assertRaises(ValueError):
            Registry(["north"],[Observation("obs-7","north",19),
                                Observation("obs-7","north",20)])

    def test_unknown_station(self):
        with self.assertRaises(ValueError):
            Registry(["north"],[Observation("obs-7","south",19)])

    def test_membership(self):
        self.assertEqual([o.identifier for o in sample().membership("south")],["obs-8"])
        self.assertEqual([o.identifier for o in sample("south").membership("south")],
                         ["obs-7","obs-8"])

    def test_empty(self):
        self.assertEqual(sample().membership("empty"),[])

    def test_unknown(self):
        with self.assertRaises(KeyError):
            sample().membership("unknown")

    def test_alias(self):
        self.assertEqual(sample().resolve("/records/obs-7"),
                         (308,None,[("Location","/observations/obs-7")]))

    def test_exact_paths(self):
        for p in ("/observations/OBS-7","/observations/obs-7/",
                  "/observations/obs-7?x=1","/observations/obs%2D7",
                  "/observations/obs-7/extra"):
            with self.subTest(p=p):
                self.assertEqual(sample().resolve(p)[0],404)

    def test_unknown_alias(self):
        self.assertEqual(sample().resolve("/records/unknown")[0],404)


class Wire(unittest.TestCase):
    def request(self,port,path):
        c=http.client.HTTPConnection("127.0.0.1",port,timeout=2)
        try:
            c.request("GET",path)
            r=c.getresponse()
            return r.status,dict(r.getheaders()),r.read()
        finally:
            c.close()

    def test_canonical(self):
        with server(handler(sample())) as port:
            code,headers,body=self.request(port,"/observations/obs-7")
            self.assertEqual(code,200)
            self.assertEqual(json.loads(body)["links"][0]["href"],"/observations/obs-7")
            self.assertEqual(headers["Content-Type"],"application/json")

    def test_redirect_follow(self):
        with server(handler(sample())) as port:
            code,headers,body=self.request(port,"/records/obs-7")
            self.assertEqual((code,body),(308,b""))
            self.assertEqual(headers["Location"],"/observations/obs-7")
            self.assertEqual(self.request(port,headers["Location"])[0],200)

    def test_station_link(self):
        with server(handler(sample())) as port:
            data=json.loads(self.request(port,"/stations/north")[2])
            link=next(l for l in data["links"] if l["rel"]==OBSERVATIONS_REL)
            items=json.loads(self.request(port,link["href"])[2])["items"]
            self.assertEqual([i["id"] for i in items],["obs-7"])

    def test_observation_relationship(self):
        with server(handler(sample())) as port:
            data=json.loads(self.request(port,"/observations/obs-7")[2])
            link=next(l for l in data["links"] if l["rel"]==STATION_REL)
            self.assertEqual(json.loads(self.request(port,link["href"])[2])["id"],"north")

    def test_empty_vs_missing(self):
        with server(handler(sample())) as port:
            code,_,body=self.request(port,"/stations/empty/observations")
            self.assertEqual((code,json.loads(body)["items"]),(200,[]))
            self.assertEqual(self.request(port,"/stations/unknown/observations")[0],404)

    def test_not_normalized(self):
        with server(handler(sample())) as port:
            self.assertEqual(self.request(port,"/observations/OBS-7")[0],404)
            self.assertEqual(self.request(port,"/observations/obs%2D7")[0],404)
