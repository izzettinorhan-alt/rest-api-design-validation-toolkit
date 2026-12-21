import unittest
from h2_model import Frame, read_frame, Credit, DynamicTable, MAX_WINDOW


class Frames(unittest.TestCase):
    def test_wire(self):
        self.assertEqual(Frame(0, 1, 3, b'abc').encode(),
                         bytes.fromhex('000003000100000003') + b'abc')

    def test_two_frames(self):
        a = Frame(0, 0, 1, b'hello')
        b = Frame(0, 1, 3, b'ok')
        wire = a.encode() + b.encode()
        frame, consumed = read_frame(wire)
        self.assertEqual((frame, consumed), (a, 14))
        self.assertEqual(read_frame(wire[consumed:])[0], b)

    def test_truncated_header(self):
        with self.assertRaises(EOFError):
            read_frame(b'12345678')

    def test_truncated_payload(self):
        with self.assertRaises(EOFError):
            read_frame(Frame(0, 1, 1, b'abc').encode()[:-1])

    def test_reserved_bit_ignored(self):
        f, _ = read_frame(bytes.fromhex('000000000180000001'))
        self.assertEqual(f.stream, 1)

    def test_bound(self):
        with self.assertRaises(ValueError):
            Frame(0, 0, 1, b'x' * 16385).encode()

    def test_parse_bound(self):
        with self.assertRaises(ValueError):
            read_frame(bytes.fromhex('004001000000000001'))


class Flow(unittest.TestCase):
    def setUp(self):
        self.c = Credit(connection=10, initial=6)
        self.c.open(1)
        self.c.open(3)

    def test_debit_both(self):
        self.c.data(1, 4)
        self.assertEqual((self.c.connection, self.c.streams), (6, {1: 2, 3: 6}))

    def test_stream_block(self):
        with self.assertRaises(ValueError):
            self.c.data(1, 7)
        self.assertEqual(self.c.connection, 10)

    def test_connection_block(self):
        self.c.data(1, 6)
        with self.assertRaises(ValueError):
            self.c.data(3, 5)

    def test_other_stream_progresses(self):
        self.c.data(1, 6)
        self.c.data(3, 4)
        self.assertEqual(self.c.connection, 0)

    def test_update_independent(self):
        self.c.data(1, 6)
        self.c.update(1, 6)
        self.assertEqual((self.c.connection, self.c.streams[1]), (4, 6))
        self.c.update(0, 6)
        self.assertEqual(self.c.connection, 10)

    def test_zero_end(self):
        self.c.data(1, 6)
        self.c.data(3, 4)
        self.c.data(1, 0, end=True)
        self.assertEqual(self.c.connection, 0)

    def test_reduction_negative(self):
        self.c.data(1, 6)
        self.c.change_initial(2)
        self.assertEqual((self.c.connection, self.c.streams), (4, {1: -4, 3: 2}))
        with self.assertRaises(ValueError):
            self.c.data(1, 1)
        self.c.update(1, 5)
        self.c.data(1, 1)
        self.assertEqual(self.c.streams[1], 0)

    def test_new_stream_initial(self):
        self.c.change_initial(3)
        self.c.open(5)
        self.assertEqual(self.c.streams[5], 3)

    def test_zero_increment(self):
        with self.assertRaises(ValueError):
            self.c.update(0, 0)

    def test_overflow(self):
        with self.assertRaises(ValueError):
            self.c.update(0, MAX_WINDOW)

    def test_settings_overflow_atomic(self):
        self.c.update(1, MAX_WINDOW - 6)
        with self.assertRaises(ValueError):
            self.c.change_initial(7)
        self.assertEqual(self.c.initial, 6)

    def test_duplicate_stream(self):
        with self.assertRaises(ValueError):
            self.c.open(1)


class Compression(unittest.TestCase):
    def test_octets(self):
        self.assertEqual(DynamicTable.cost(b'x', 'é'.encode()), 35)

    def test_newest_first(self):
        t = DynamicTable(100)
        t.insert(b'a', b'1')
        t.insert(b'b', b'2')
        self.assertEqual(t.lookup(62), (b'b', b'2'))
        self.assertEqual(t.lookup(63), (b'a', b'1'))

    def test_eviction(self):
        t = DynamicTable(68)
        for name in (b'a', b'b', b'c'):
            t.insert(name, b'1')
        self.assertEqual(t.entries, [(b'c', b'1'), (b'b', b'1')])
        self.assertEqual(t.size, 68)

    def test_oversize_clears(self):
        t = DynamicTable(34)
        t.insert(b'a', b'1')
        t.insert(b'long', b'value')
        self.assertEqual(t.size, 0)

    def test_resize_zero(self):
        t = DynamicTable(100)
        t.insert(b'a', b'1')
        t.resize(0)
        self.assertEqual(t.entries, [])

    def test_invalid_index(self):
        t = DynamicTable(100)
        for i in (0, 61, 62, 100):
            with self.subTest(i=i), self.assertRaises(ValueError):
                t.lookup(i)

    def test_duplicate(self):
        t = DynamicTable(100)
        t.insert(b'a', b'1')
        t.insert(b'a', b'1')
        self.assertEqual(t.size, 68)


if __name__ == '__main__':
    unittest.main()
