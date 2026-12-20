"""Single-request cleartext HTTP/2 demonstration with curl.

Only a controlled loopback peer. Not a general server, request decoder,
TLS endpoint, multiplexing implementation or security test.
"""
import json
import socket
import subprocess
import threading
from h2_model import Frame, read_frame

PREFACE = b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n'


def exact(conn, length):
    data = bytearray()
    while len(data) < length:
        piece = conn.recv(length - len(data))
        if not piece:
            raise EOFError("peer closed")
        data.extend(piece)
    return bytes(data)


def receive(conn):
    header = exact(conn, 9)
    size = int.from_bytes(header[:3], 'big')
    if size > 16384:
        raise ValueError("fixture limit exceeded")
    return read_frame(header + exact(conn, size))[0]


def probe():
    events = []
    failures = []
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        listener.settimeout(5)
        port = listener.getsockname()[1]

        def serve():
            try:
                with listener.accept()[0] as conn:
                    conn.settimeout(5)
                    if exact(conn, len(PREFACE)) != PREFACE:
                        raise ValueError('unexpected client preface')
                    events.append('client preface matched')
                    conn.sendall(Frame(4, 0, 0, b'').encode())
                    for _ in range(30):
                        f = receive(conn)
                        events.append(dict(kind=f.kind, flags=f.flags,
                                           stream=f.stream, length=len(f.payload)))
                        if f.kind == 4 and not f.flags & 1:
                            conn.sendall(Frame(4, 1, 0, b'').encode())
                        if f.kind == 1:
                            if (f.stream != 1 or f.flags & 5 != 5):
                                raise ValueError('unsupported request fixture')
                            # HPACK static entry 8: :status 200.
                            conn.sendall(Frame(1, 4, 1, b'\x88').encode()
                                         + Frame(0, 1, 1, b'observation').encode())
                            events.append('sent HEADERS and final DATA on stream 1')
                            return
                    raise ValueError('request not received')
            except Exception as exc:
                failures.append(repr(exc))

        thread = threading.Thread(target=serve)
        thread.start()
        try:
            result = subprocess.run(
                ['curl', '--noproxy', '*', '--http2-prior-knowledge',
                 '--max-time', '5', '--silent', '--show-error',
                 '--write-out', '\n%{http_version} %{http_code}',
                 f'http://127.0.0.1:{port}/observation'],
                capture_output=True, text=True, timeout=8)
        finally:
            thread.join(6)
        if thread.is_alive() or failures:
            raise RuntimeError(f'fixture failure: {failures}')
        if result.returncode or result.stdout != 'observation\n2 200':
            raise RuntimeError(f'curl result: {result}')
    return {'curl_exit': result.returncode, 'curl_output': result.stdout,
            'events': events}


if __name__ == '__main__':
    print(json.dumps(probe(), indent=2))
