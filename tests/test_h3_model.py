import unittest
from h3_model import (encode_varint, decode_varint, encode_frame,
                      decode_frame, stream_kind, request_not_processed,
                      Dependencies, early_policy, retry_425, LIMIT)


class Integers(unittest.TestCase):
    def test_widths(self):
        for n,w in ((0,1),(63,1),(64,2),(16383,2),(16384,4),
                    (2**30-1,4),(2**30,8),(LIMIT,8)):
            with self.subTest(n=n):
                wire = encode_varint(n)
                self.assertEqual(len(wire),w)
                self.assertEqual(decode_varint(wire),(n,w))

    def test_known_encoding(self):
        self.assertEqual(encode_varint(15293), bytes.fromhex("7bbd"))

    def test_wider_encoding(self):
        self.assertEqual(decode_varint(bytes.fromhex("4025")), (37,2))

    def test_invalid_values(self):
        for n in (-1,LIMIT+1):
            with self.subTest(n=n), self.assertRaises(ValueError):
                encode_varint(n)

    def test_truncation(self):
        for wire in (b'', b'\x40', b'\x80\x00', b'\xc0'+b'\x00'*6):
            with self.subTest(wire=wire), self.assertRaises(EOFError):
                decode_varint(wire)

    def test_offset(self):
        self.assertEqual(decode_varint(b'X\x40\x40Y',1),(64,3))
        with self.assertRaises(ValueError):
            decode_varint(b'X',2)


class Frames(unittest.TestCase):
    def test_data(self):
        self.assertEqual(encode_frame(0,b'abc'),b'\x00\x03abc')

    def test_two_frames(self):
        a=encode_frame(1,b'field')
        b=encode_frame(0,b'body')
        kind,payload,end=decode_frame(a+b)
        self.assertEqual((kind,payload,end),(1,b'field',len(a)))
        self.assertEqual(decode_frame(a+b,end),(0,b'body',len(a+b)))

    def test_empty(self):
        self.assertEqual(decode_frame(encode_frame(0,b'')),(0,b'',2))

    def test_unknown_envelope(self):
        wire=encode_frame(99,b'x')
        self.assertEqual(decode_frame(wire),(99,b'x',len(wire)))

    def test_truncated(self):
        with self.assertRaises(EOFError):
            decode_frame(b'\x00\x03ab')

    def test_limits(self):
        with self.assertRaises(ValueError):
            encode_frame(0,b'x'*65537)
        with self.assertRaises(ValueError):
            decode_frame(b'\x00'+encode_varint(65537))


class StreamRules(unittest.TestCase):
    def test_classes(self):
        self.assertEqual([stream_kind(n) for n in range(4)],
                         [('client','bidirectional'),('server','bidirectional'),
                          ('client','unidirectional'),('server','unidirectional')])

    def test_sequence(self):
        self.assertEqual(stream_kind(12),('client','bidirectional'))

    def test_threshold(self):
        self.assertFalse(request_not_processed(4,8))
        self.assertTrue(request_not_processed(8,8))
        self.assertTrue(request_not_processed(12,8))

    def test_zero(self):
        self.assertTrue(request_not_processed(0,0))

    def test_invalid_ids(self):
        for n in (1,2,3,-1,LIMIT+1):
            with self.subTest(n=n), self.assertRaises(ValueError):
                request_not_processed(n,8)

    def test_invalid_threshold(self):
        with self.assertRaises(ValueError):
            request_not_processed(0,3)


class QpackAvailability(unittest.TestCase):
    def test_no_dependency(self):
        self.assertTrue(Dependencies(0).section(0,0))

    def test_blocked(self):
        d=Dependencies(2)
        self.assertFalse(d.section(0,3))
        self.assertEqual(d.blocked,{0:3})
        self.assertEqual(d.insertions(2),[])
        self.assertEqual(d.insertions(3),[0])

    def test_independent_ready(self):
        d=Dependencies(1)
        d.section(0,3)
        self.assertTrue(d.section(4,0))

    def test_limit(self):
        d=Dependencies(1)
        d.section(0,3)
        with self.assertRaises(ValueError):
            d.section(4,4)
        self.assertEqual(d.blocked,{0:3})

    def test_zero_limit(self):
        with self.assertRaises(ValueError):
            Dependencies(0).section(0,1)

    def test_cancel(self):
        d=Dependencies(1)
        d.section(0,3)
        d.cancel(0)
        self.assertFalse(d.section(4,2))
        self.assertEqual(d.insertions(3),[4])

    def test_monotonic(self):
        d=Dependencies(1)
        d.insertions(4)
        with self.assertRaises(ValueError):
            d.insertions(3)

    def test_ready_order(self):
        d=Dependencies(2)
        d.section(4,2)
        d.section(0,1)
        self.assertEqual(d.insertions(2),[0,4])


class EarlyData(unittest.TestCase):
    def test_reject(self):
        self.assertEqual(early_policy(True,False),'425')

    def test_approved(self):
        self.assertEqual(early_policy(True,True),'proceed')

    def test_normal(self):
        self.assertEqual(early_policy(False,False),'proceed')

    def test_retry(self):
        self.assertEqual(retry_425(True,True),'retry_after_handshake')

    def test_no_body_replay(self):
        self.assertEqual(retry_425(True,False),'review')

    def test_not_early(self):
        self.assertEqual(retry_425(False,True),'review')
