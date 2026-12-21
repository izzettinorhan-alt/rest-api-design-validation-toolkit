import http.client
import json
import unittest
from gateway_model import (strip_hop, ingress, next_max_forwards,
                           Origin, gateway_handler, server)


class Fields(unittest.TestCase):
    def test_named(self):
        self.assertEqual(strip_hop([("Connection","X-Hop"),
                                     ("x-hop","secret"),("ETag","v")]),
                         [("ETag","v")])

    def test_multiple(self):
        self.assertEqual(strip_hop([("Connection"," A, ,b"),
                                    ("a","1"),("Connection","C"),
                                    ("B","2"),("c","3")]),[])

    def test_known(self):
        self.assertEqual(strip_hop([("TE","trailers"),
                                    ("Keep-Alive","timeout=1"),
                                    ("Transfer-Encoding","chunked"),
                                    ("Proxy-Authorization","dummy")]),[])

    def test_preserve_repeated(self):
        self.assertEqual(strip_hop([("Set-Cookie","a=1"),("Set-Cookie","b=2")]),
                         [("Set-Cookie","a=1"),("Set-Cookie","b=2")])

    def test_bad_option(self):
        with self.assertRaises(ValueError):
            strip_hop([("Connection","bad option")])

    def test_bad_value(self):
        with self.assertRaises(ValueError):
            strip_hop([("X","a\r\nb")])

    def test_ingress(self):
        d=dict(ingress([("Forwarded","for=192.0.2.5"),
                        ("X-Forwarded-Proto","https"),("Accept","application/json"),
                        ("Host","untrusted")],"127.0.0.1","http"))
        self.assertEqual(d,{"Forwarded":"for=127.0.0.1;proto=http",
                            "Accept":"application/json","Via":"1.1 lab-gateway"})

    def test_ipv6(self):
        self.assertIn(("Forwarded",'for="[2001:db8::1]";proto=https'),
                      ingress([],"2001:db8::1","https"))

    def test_bad_scheme(self):
        with self.assertRaises(ValueError):
            ingress([],"127.0.0.1","ftp")

    def test_bad_peer(self):
        with self.assertRaises(ValueError):
            ingress([],"bogus","http")

    def test_max_zero(self):
        self.assertEqual(next_max_forwards("OPTIONS","0"),("respond",None))

    def test_max_decrement(self):
        self.assertEqual(next_max_forwards("TRACE","3"),("forward",2))

    def test_max_cap(self):
        self.assertEqual(next_max_forwards("OPTIONS","999"),("forward",100))

    def test_max_get(self):
        self.assertEqual(next_max_forwards("GET","0"),("ignore","0"))

    def test_max_invalid(self):
        with self.assertRaises(ValueError):
            next_max_forwards("OPTIONS","-1")


class Wire(unittest.TestCase):
    def exchange(self,path,headers=None):
        with server(Origin) as origin:
            with server(gateway_handler(origin)) as gateway:
                c=http.client.HTTPConnection("127.0.0.1",gateway,timeout=2)
                try:
                    c.request("GET",path,headers=headers or {})
                    r=c.getresponse()
                    return r.status,r.getheaders(),r.read()
                finally:
                    c.close()

    def test_request_boundary(self):
        status,_,body=self.exchange("/observe",
            {"Connection":"X-Hop","X-Hop":"private",
             "Forwarded":"for=192.0.2.4","Accept":"application/json"})
        self.assertEqual(status,200)
        d={n.lower():v for n,v in json.loads(body)}
        self.assertNotIn("x-hop",d)
        self.assertEqual(d["forwarded"],"for=127.0.0.1;proto=http")
        self.assertEqual(d["accept"],"application/json")
        self.assertEqual(d["via"],"1.1 lab-gateway")
        self.assertTrue(d["host"].startswith("127.0.0.1:"))

    def test_response_boundary(self):
        status,fields,body=self.exchange("/observe")
        d={n.lower():v for n,v in fields}
        self.assertEqual(status,200)
        self.assertNotIn("x-origin-hop",d)
        self.assertEqual(d["etag"],'"lab-v1"')
        self.assertEqual(int(d["content-length"]),len(body))
        self.assertEqual(d["via"],"1.1 lab-gateway")

    def test_timeout(self):
        self.assertEqual(self.exchange("/slow")[0],504)

    def test_bad_gateway(self):
        self.assertEqual(self.exchange("/broken")[0],502)

    def test_truncated(self):
        self.assertEqual(self.exchange("/truncated")[0],502)

    def test_origin_404(self):
        self.assertEqual(self.exchange("/missing")[0],404)

    def test_fixed_route(self):
        self.assertEqual(self.exchange("http://example.invalid/")[0],400)

    def test_body_refused(self):
        self.assertEqual(self.exchange("/observe",{"Content-Length":"1"})[0],400)

    def test_transfer_refused(self):
        self.assertEqual(self.exchange("/observe",{"Transfer-Encoding":"chunked"})[0],400)
