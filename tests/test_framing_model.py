from http.client import HTTPConnection
from threading import Thread
import socket
import unittest
from framing_model import (
    parse_response, FramingError, Incomplete, make_framing_server
)

def message(fields=b"", body=b"", status=b"200 OK"):
    return b"HTTP/1.1 "+status+b"\r\n"+fields+b"\r\n"+body

class OfflineFramingTests(unittest.TestCase):
    def test_fixed_length(self):
        r=parse_response(message(b"Content-Length: 3\r\n",b"abc"))
        self.assertEqual((r.body,r.mode),(b"abc","length"))
    def test_utf8_byte_count(self):
        b="é".encode()
        self.assertEqual(parse_response(message(b"Content-Length: 2\r\n",b)).body,b)
    def test_fragmented_header(self):
        with self.assertRaises(Incomplete):
            parse_response(b"HTTP/1.1 200 OK\r\nContent-Len")
    def test_fragmented_body(self):
        with self.assertRaises(Incomplete):
            parse_response(message(b"Content-Length: 3\r\n",b"a"))
    def test_body_eof_truncated(self):
        with self.assertRaises(FramingError):
            parse_response(message(b"Content-Length: 3\r\n",b"a"),eof=True)
    def test_concatenated_responses(self):
        a=message(b"Content-Length: 1\r\n",b"a")
        b=message(b"Content-Length: 1\r\n",b"b")
        first=parse_response(a+b)
        second=parse_response((a+b)[first.consumed:])
        self.assertEqual((first.body,second.body),(b"a",b"b"))
        self.assertEqual(first.consumed,len(a))
    def test_head_no_body(self):
        h=message(b"Content-Length: 9\r\n")
        r=parse_response(h,"HEAD")
        self.assertEqual((r.body,r.consumed),(b"",len(h)))
    def test_204_no_body(self):
        r=parse_response(message(status=b"204 No Content"))
        self.assertEqual(r.mode,"no-body")
    def test_304_no_body(self):
        r=parse_response(message(b"Content-Length: 30\r\n",status=b"304 Not Modified"))
        self.assertEqual(r.body,b"")
    def test_100_interim(self):
        a=message(status=b"100 Continue")
        b=message(b"Content-Length: 2\r\n",b"ok")
        r=parse_response(a+b)
        self.assertEqual(r.status,100)
        self.assertEqual(parse_response((a+b)[r.consumed:]).body,b"ok")
    def test_chunked(self):
        r=parse_response(message(b"Transfer-Encoding: chunked\r\n",b"2\r\nab\r\n1\r\nc\r\n0\r\n\r\n"))
        self.assertEqual((r.body,r.mode),(b"abc","chunked"))
    def test_chunked_incomplete(self):
        with self.assertRaises(Incomplete):
            parse_response(message(b"Transfer-Encoding: chunked\r\n",b"2\r\na"))
    def test_chunked_eof_missing_end(self):
        with self.assertRaises(FramingError):
            parse_response(message(b"Transfer-Encoding: chunked\r\n",b"1\r\na\r\n"),eof=True)
    def test_unsupported_extension(self):
        with self.assertRaises(FramingError):
            parse_response(message(b"Transfer-Encoding: chunked\r\n",b"1;x=y\r\na\r\n0\r\n\r\n"))
    def test_invalid_chunk_terminator(self):
        with self.assertRaises(FramingError):
            parse_response(message(b"Transfer-Encoding: chunked\r\n",b"1\r\naXX"))
    def test_close_delimited(self):
        data=message(body=b"abc")
        with self.assertRaises(Incomplete):
            parse_response(data)
        self.assertEqual(parse_response(data,eof=True).body,b"abc")
    def test_duplicate_length_unsupported(self):
        with self.assertRaises(FramingError):
            parse_response(message(b"Content-Length: 1\r\nContent-Length: 1\r\n",b"a"))
    def test_conflicting_framing_rejected(self):
        with self.assertRaises(FramingError):
            parse_response(message(b"Content-Length: 0\r\nTransfer-Encoding: chunked\r\n"))
    def test_invalid_length(self):
        with self.assertRaises(FramingError):
            parse_response(message(b"Content-Length: -1\r\n"))
    def test_body_limit(self):
        with self.assertRaises(FramingError):
            parse_response(message(b"Content-Length: 70000\r\n"))
    def test_header_limit(self):
        with self.assertRaises(FramingError):
            parse_response(message(b"X-Lab: "+b"a"*9000+b"\r\n"))
    def test_field_whitespace_rejected(self):
        with self.assertRaises(FramingError):
            parse_response(message(b"Content-Length : 0\r\n"))
    def test_connect_transition(self):
        with self.assertRaises(FramingError):
            parse_response(message(),"CONNECT")

class FramingWireTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=make_framing_server()
        cls.thread=Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)
    def connection(self):
        return HTTPConnection("127.0.0.1",self.server.server_port,timeout=3)
    def raw(self,path,method="GET"):
        with socket.create_connection(("127.0.0.1",self.server.server_port),timeout=3) as c:
            c.sendall(f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode())
            parts=[]
            while block:=c.recv(4096):
                parts.append(block)
        return b"".join(parts)
    def test_raw_fixed(self):
        r=parse_response(self.raw("/framing/fixed"),eof=True)
        self.assertEqual((r.body,r.mode),(b"observation","length"))
    def test_raw_chunks(self):
        data=self.raw("/framing/chunks")
        r=parse_response(data,eof=True)
        self.assertEqual((r.body,r.mode,r.consumed),(b"alphabeta","chunked",len(data)))
    def test_raw_head(self):
        data=self.raw("/framing/fixed","HEAD")
        r=parse_response(data,"HEAD",eof=True)
        self.assertEqual((r.body,r.consumed),(b"",len(data)))
    def test_raw_204(self):
        data=self.raw("/framing/empty")
        r=parse_response(data,eof=True)
        self.assertEqual(r.consumed,len(data))
        self.assertNotIn(b"content-length",dict(r.fields))
    def test_persistent_mixed(self):
        c=self.connection()
        try:
            c.request("GET","/framing/chunks")
            r=c.getresponse()
            self.assertEqual(r.read(),b"alphabeta")
            sock=c.sock
            self.assertIsNotNone(sock)
            c.request("GET","/framing/fixed")
            r=c.getresponse()
            self.assertEqual(r.read(),b"observation")
            self.assertIs(c.sock,sock)
        finally:
            c.close()
    def test_unhandled_content_closes(self):
        c=self.connection()
        try:
            c.request("GET","/framing/fixed",body=b"a")
            r=c.getresponse()
            self.assertEqual(r.status,400)
            r.read()
            self.assertIsNone(c.sock)
        finally:
            c.close()

if __name__=="__main__":
    unittest.main()
