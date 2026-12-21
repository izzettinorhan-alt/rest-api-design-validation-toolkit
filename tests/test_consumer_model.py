from copy import deepcopy
import http.client
import json
import unittest

from consumer_model import (Client,load_document,check_examples,ContractError,
                            TransportFailure)
from contract_model import fixture,verify_response
from gateway_model import Quiet,server

BODY={"id":"obs-2","station":"north","temperatureC":11.3}
GET="/observations/{id}";POST="/observations"

class ExampleTests(unittest.TestCase):
    def setUp(self):self.doc=load_document()
    def test_count(self):self.assertEqual(check_examples(self.doc),9)
    def test_bad_request_example(self):
        e=self.doc["paths"][POST]["post"]["requestBody"]["content"]["application/json"]["examples"]["create"]
        e["value"].pop("station")
        with self.assertRaises(ContractError):check_examples(self.doc)
    def test_bad_response_example(self):
        e=self.doc["paths"][GET]["get"]["responses"]["200"]["content"]["application/json"]["examples"]["existing"]
        e["value"]={"wrong":True}
        with self.assertRaises(ContractError):check_examples(self.doc)
    def test_bad_header_example(self):
        self.doc["paths"][POST]["post"]["responses"]["201"]["headers"]["Location"]["example"]="https://example.org"
        with self.assertRaises(ContractError):check_examples(self.doc)
    def test_missing_example(self):
        del self.doc["paths"][GET]["get"]["responses"]["404"]["content"]["application/json"]["examples"]
        with self.assertRaises(ContractError):check_examples(self.doc)
    def test_external_example(self):
        self.doc["paths"][GET]["get"]["responses"]["200"]["content"]["application/json"]["examples"]["existing"]={"externalValue":"https://example.org"}
        with self.assertRaises(ContractError):check_examples(self.doc)

class ClientTests(unittest.TestCase):
    def setUp(self):self.doc=load_document()

    def test_create_read(self):
        with server(fixture(self.doc)) as p:
            create,read=Client(p,self.doc).create_and_read(BODY)
        self.assertEqual((create.status,read.status),(201,200))
        self.assertEqual(read.body,BODY)
    def test_missing(self):
        with server(fixture(self.doc)) as p:
            self.assertEqual(Client(p,self.doc).get("missing").status,404)
    def test_conflict(self):
        with server(fixture(self.doc)) as p:
            c=Client(p,self.doc);c.create(BODY)
            result,follow=c.create_and_read(BODY)
            self.assertEqual((result.status,follow),(409,None))
    def test_invalid_not_sent(self):
        with server(fixture(self.doc)) as p:
            c=Client(p,self.doc)
            with self.assertRaises(ValueError):c.create({"id":"obs-2"})
            self.assertEqual(c.get("obs-2").status,404)
    def test_invalid_identifier(self):
        with self.assertRaises(ValueError):Client(10000,self.doc).get("../x")

    def raw(self,p,method,path,body=None,media="application/json"):
        c=http.client.HTTPConnection("127.0.0.1",p,timeout=2)
        try:
            c.request(method,path,body,headers={"Content-Type":media})
            r=c.getresponse();return r.status,dict(r.getheaders()),json.loads(r.read())
        finally:c.close()

    def test_all_documented_response_examples(self):
        with server(fixture(self.doc)) as p:
            cases=[
                ("GET","/observations/obs-1",GET,None,"application/json",200,"existing"),
                ("GET","/observations/missing",GET,None,"application/json",404,"missing"),
                ("POST",POST,POST,json.dumps(BODY),"application/json",201,"created"),
                ("POST",POST,POST,json.dumps(BODY),"application/json",409,"conflict"),
                ("POST",POST,POST,'{"id":"bad"}',"application/json",400,"invalid"),
                ("POST",POST,POST,json.dumps(BODY),"text/plain",415,"media"),
            ]
            for method,path,template,body,media,status,name in cases:
                with self.subTest(name=name):
                    got,h,value=self.raw(p,method,path,body,media)
                    self.assertEqual(got,status)
                    op=self.doc["paths"][template][method.lower()]
                    res=op["responses"][str(status)]
                    self.assertEqual(value,res["content"]["application/json"]["examples"][name]["value"])
                    self.assertTrue(verify_response(self.doc,method,template,got,h,value))
                    for key,rule in res.get("headers",{}).items():self.assertEqual(h[key],rule["example"])

    def fault(self,status,body,headers):
        payload=json.dumps(body).encode()
        class Fault(Quiet):
            def do_GET(self):self.reply(status,payload,headers)
            do_POST=do_GET
        return Fault
    def test_wrong_identity(self):
        with server(self.fault(200,BODY,[("Content-Type","application/json")])) as p:
            with self.assertRaises(ContractError):Client(p,self.doc).get("obs-1")
    def test_bad_media(self):
        with server(self.fault(200,BODY,[("Content-Type","text/plain")])) as p:
            with self.assertRaises(ContractError):Client(p,self.doc).get("obs-2")
    def test_redirect(self):
        with server(self.fault(302,{},[("Content-Type","application/json"),("Location","https://example.org")])) as p:
            with self.assertRaises(ContractError):Client(p,self.doc).get("obs-2")
    def test_foreign_location(self):
        with server(self.fault(201,BODY,[("Content-Type","application/json"),("Location","https://example.org")])) as p:
            with self.assertRaises(ContractError):Client(p,self.doc).create(BODY)
    def test_wrong_location(self):
        with server(self.fault(201,BODY,[("Content-Type","application/json"),("Location","/observations/obs-x")])) as p:
            with self.assertRaises(ContractError):Client(p,self.doc).create(BODY)
    def test_size(self):
        with server(self.fault(200,BODY,[("Content-Type","application/json")])) as p:
            with self.assertRaises(ContractError):Client(p,self.doc,limit=5).get("obs-2")
    def test_duplicate_header(self):
        with server(self.fault(200,BODY,[("Content-Type","application/json"),("Content-Type","application/json")])) as p:
            with self.assertRaises(ContractError):Client(p,self.doc).get("obs-2")
    def test_unexpected_status(self):
        with server(self.fault(503,{"code":"unavailable"},[("Content-Type","application/json")])) as p:
            with self.assertRaises(ContractError):Client(p,self.doc).get("obs-2")
    def test_no_retry_after_lost_post(self):
        attempts=[]
        class Loss(Quiet):
            def do_POST(self):
                attempts.append(1)
                self.close_connection=True
        with server(Loss) as p:
            with self.assertRaises(TransportFailure):Client(p,self.doc).create(BODY)
        self.assertEqual(len(attempts),1)
    def test_bad_json(self):
        class Bad(Quiet):
            def do_GET(self):self.reply(200,b'{',[("Content-Type","application/json")])
        with server(Bad) as p:
            with self.assertRaises(ContractError):Client(p,self.doc).get("obs-2")
    def test_truncated(self):
        class Bad(Quiet):
            def do_GET(self):
                self.send_response_only(200);self.send_header("Content-Type","application/json")
                self.send_header("Content-Length","100");self.send_header("Connection","close")
                self.end_headers();self.wfile.write(b"{}");self.close_connection=True
        with server(Bad) as p:
            with self.assertRaises((ContractError,TransportFailure)):Client(p,self.doc).get("obs-2")

    def test_missing_location(self):
        with server(self.fault(201,BODY,[("Content-Type","application/json")])) as p:
            with self.assertRaises(ContractError):Client(p,self.doc).create(BODY)

    def test_follow_representation_mismatch(self):
        class Changed(Quiet):
            def do_POST(self):
                self.reply(201,json.dumps(BODY).encode(),
                           [("Content-Type","application/json"),("Location","/observations/obs-2")])
            def do_GET(self):
                self.reply(200,json.dumps(dict(BODY,temperatureC=8)).encode(),
                           [("Content-Type","application/json")])
        with server(Changed) as p:
            with self.assertRaises(ContractError):Client(p,self.doc).create_and_read(BODY)
