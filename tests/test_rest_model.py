import json
import unittest
from rest_model import (follow, entry, cache_policy, handler, server,
                        retrieve, selected_observation, OBSERVATION_REL as REL)


class Links(unittest.TestCase):
    def test_selected(self):
        self.assertEqual(follow(entry("/observations/7"),REL),"/observations/7")

    def test_changed_route(self):
        self.assertEqual(follow(entry("/records/7"),REL),"/records/7")

    def test_absent(self):
        with self.assertRaises(ValueError):
            follow({"links":[]},REL)

    def test_ambiguous(self):
        link=entry("/records/7")["links"][0]
        with self.assertRaises(ValueError):
            follow({"links":[link,link]},REL)

    def test_wrong_relation(self):
        with self.assertRaises(ValueError):
            follow(entry("/records/7"),"self")

    def test_wrong_method(self):
        d=entry("/records/7")
        d["links"][0]["method"]="POST"
        with self.assertRaises(ValueError):
            follow(d,REL)

    def test_external(self):
        for p in ("https://example.invalid/x","//example.invalid/x",
                  "/../x","/x?foo=1","/x#part","/x/%2e","/x\\y"):
            with self.subTest(p=p), self.assertRaises(ValueError):
                follow(entry(p),REL)

    def test_bad_type(self):
        with self.assertRaises(ValueError):
            follow({"links":"bad"},REL)

    def test_unknown_relation_ignored(self):
        d=entry("/records/7")
        d["links"].insert(0,{"rel":"unknown","href":"/other"})
        self.assertEqual(follow(d,REL),"/records/7")

    def test_safe_path_only(self):
        with self.assertRaises(ValueError):
            handler("/registry")


class CachePolicy(unittest.TestCase):
    def test_public(self):
        self.assertEqual(cache_policy("public_snapshot"),"public, max-age=30")

    def test_private(self):
        self.assertEqual(cache_policy("user_view"),"private, no-cache")

    def test_sensitive(self):
        self.assertEqual(cache_policy("sensitive"),"no-store")

    def test_unknown(self):
        with self.assertRaises(KeyError):
            cache_policy("unclassified")


class Wire(unittest.TestCase):
    def test_client_follows_two_layouts(self):
        for path in ("/observations/7","/records/7"):
            with self.subTest(path=path), server(handler(path)) as port:
                o=selected_observation(port)
                self.assertEqual(o["observation_id"],"obs-7")
                self.assertEqual(o["links"][0]["href"],path)

    def test_stale_hardcoded_route(self):
        with server(handler("/records/7")) as port:
            self.assertEqual(retrieve(port,"/observations/7")[0],404)
            self.assertEqual(selected_observation(port)["observation_id"],"obs-7")

    def test_direct_first_request(self):
        with server(handler("/records/7")) as port:
            r=retrieve(port,"/records/7")
            self.assertEqual(r[:3],(200,"application/json","public, max-age=30"))
            self.assertEqual(json.loads(r[3])["temperature_c"],19)

    def test_entry_policy(self):
        with server(handler("/records/7")) as port:
            self.assertEqual(retrieve(port,"/registry")[:3],
                             (200,"application/json","no-store"))

    def test_independent_instances(self):
        with server(handler("/records/7")) as a, server(handler("/records/7")) as b:
            self.assertEqual(retrieve(a,"/records/7"),retrieve(b,"/records/7"))
