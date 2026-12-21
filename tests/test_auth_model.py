from dataclasses import replace
import http.client
import json
from pathlib import Path
import secrets
import ssl
import subprocess
import tempfile
import unittest

from auth_model import (ISSUER,AUDIENCE,REALM,Identity,TokenTable,authenticate,
                        fixture,tls_server)

NOW=1000
BASE=Identity("instrument-a","client-a",ISSUER,AUDIENCE,1100,900)

class AuthTests(unittest.TestCase):
    def setUp(self):
        self.table=TokenTable()
        self.token=self.table.issue(BASE)

    def check(self,token=None,now=NOW):
        return authenticate(["Bearer "+(token or self.token)],self.table,now)

    def test_valid(self):
        d=self.check()
        self.assertEqual((d.status,d.identity.subject),(200,"instrument-a"))

    def test_no_plain_token_key(self):
        self.assertNotIn(self.token,self.table._records)
        self.assertNotIn(self.token.encode(),self.table._records)

    def test_missing(self):
        d=authenticate(None,self.table,NOW)
        self.assertEqual((d.status,d.challenge),(401,REALM))

    def test_duplicate(self):
        d=authenticate(["Bearer "+self.token]*2,self.table,NOW)
        self.assertEqual(d.status,400)

    def test_wrong_scheme(self):
        d=authenticate(["Basic Zm9vOmJhcg=="],self.table,NOW)
        self.assertEqual((d.status,d.challenge),(401,REALM))

    def test_case(self):
        self.assertEqual(authenticate(["bEaReR "+self.token],self.table,NOW).status,200)

    def test_malformed(self):
        self.assertEqual(authenticate(["Bearer bad"],self.table,NOW).status,400)

    def test_unknown(self):
        self.assertEqual(self.check(secrets.token_urlsafe(32)).status,401)

    def test_expiration_boundary(self):
        self.assertEqual(self.check(now=1099).status,200)
        self.assertEqual(self.check(now=1100).status,401)

    def test_not_before(self):
        self.assertEqual(self.check(now=899).status,401)
        self.assertEqual(self.check(now=900).status,200)

    def test_audience(self):
        token=self.table.issue(replace(BASE,audience="https://other.example"))
        self.assertEqual(self.check(token).status,401)

    def test_issuer(self):
        token=self.table.issue(replace(BASE,issuer="https://other.example"))
        self.assertEqual(self.check(token).status,401)

    def test_revoked(self):
        self.table.revoke(self.token)
        d=self.check()
        self.assertEqual(d.status,401)
        self.assertIn('error="invalid_token"',d.challenge)

    def test_unavailable(self):
        self.table.available=False
        d=self.check()
        self.assertEqual((d.status,d.identity,d.challenge),(503,None,None))

    def test_context_not_token(self):
        self.assertNotIn(self.token,repr(self.check().identity))

class WireTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.cert=str(Path(cls.tmp.name)/"cert.pem")
        cls.key=str(Path(cls.tmp.name)/"key.pem")
        subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes",
                        "-days","1","-subj","/CN=localhost",
                        "-addext","subjectAltName=DNS:localhost",
                        "-keyout",cls.key,"-out",cls.cert],
                       check=True,capture_output=True,timeout=15)

    def setUp(self):
        self.table=TokenTable()
        self.token=self.table.issue(BASE)
        self.ctx=tls_server(fixture(self.table,lambda:NOW),self.cert,self.key)
        self.port=self.ctx.__enter__()
        self.addCleanup(self.ctx.__exit__,None,None,None)
        self.context=ssl.create_default_context(cafile=self.cert)

    def call(self,headers=None,path="/session"):
        c=http.client.HTTPSConnection("localhost",self.port,context=self.context,timeout=3)
        try:
            c.connect()
            version=c.sock.version()
            c.request("GET",path,headers=headers or {})
            r=c.getresponse();data=r.read()
            self.assertEqual(r.getheader("Cache-Control"),"no-store")
            self.assertNotIn(self.token.encode(),data)
            return r.status,dict(r.getheaders()),json.loads(data),version
        finally:c.close()

    def test_valid_tls(self):
        code,_,body,version=self.call({"Authorization":"Bearer "+self.token})
        self.assertEqual((code,body),(200,{"subject":"instrument-a","clientId":"client-a"}))
        self.assertIn(version,("TLSv1.2","TLSv1.3"))

    def test_untrusted_certificate(self):
        c=http.client.HTTPSConnection("localhost",self.port,context=ssl.create_default_context(),timeout=3)
        try:
            with self.assertRaises(ssl.SSLCertVerificationError):c.connect()
        finally:c.close()

    def test_wrong_hostname(self):
        c=http.client.HTTPSConnection("127.0.0.1",self.port,context=self.context,timeout=3)
        try:
            with self.assertRaises(ssl.SSLCertVerificationError):c.connect()
        finally:c.close()

    def test_missing(self):
        code,h,_,_=self.call()
        self.assertEqual(code,401)
        self.assertEqual(h["WWW-Authenticate"],REALM)

    def test_wrong_scheme(self):
        code,h,_,_=self.call({"Authorization":"Basic Zm9vOmJhcg=="})
        self.assertEqual((code,h["WWW-Authenticate"]),(401,REALM))

    def test_malformed(self):
        code,h,_,_=self.call({"Authorization":"Bearer bad"})
        self.assertEqual(code,400)
        self.assertIn("invalid_request",h["WWW-Authenticate"])

    def test_unknown(self):
        code,h,_,_=self.call({"Authorization":"Bearer "+secrets.token_urlsafe(32)})
        self.assertEqual(code,401)
        self.assertIn("invalid_token",h["WWW-Authenticate"])

    def test_revoked(self):
        self.table.revoke(self.token)
        self.assertEqual(self.call({"Authorization":"Bearer "+self.token})[0],401)

    def test_audience(self):
        token=self.table.issue(replace(BASE,audience="https://other.example"))
        self.assertEqual(self.call({"Authorization":"Bearer "+token})[0],401)

    def test_expired(self):
        token=self.table.issue(replace(BASE,expires=NOW))
        self.assertEqual(self.call({"Authorization":"Bearer "+token})[0],401)

    def test_authority_unavailable(self):
        self.table.available=False
        code,h,_,_=self.call({"Authorization":"Bearer "+self.token})
        self.assertEqual(code,503)
        self.assertNotIn("WWW-Authenticate",h)

    def test_query_rejected(self):
        self.assertEqual(self.call(path="/session?access_token="+self.token)[0],400)

    def test_forged_identity_header(self):
        code,_,body,_=self.call({"Authorization":"Bearer "+self.token,"X-Subject":"administrator"})
        self.assertEqual((code,body["subject"]),(200,"instrument-a"))

    def test_duplicate_auth(self):
        c=http.client.HTTPSConnection("localhost",self.port,context=self.context,timeout=3)
        try:
            c.putrequest("GET","/session")
            c.putheader("Authorization","Bearer "+self.token)
            c.putheader("Authorization","Bearer "+self.token)
            c.endheaders()
            r=c.getresponse();self.assertEqual(r.status,400)
            self.assertNotIn(self.token.encode(),r.read())
        finally:c.close()
