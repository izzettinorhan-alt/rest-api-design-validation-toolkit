"""Local negative transport experiment; deliberately no QUIC server."""
import json
import socket
import subprocess
import time


def probe():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sink:
        sink.bind(('127.0.0.1', 0))
        sink.settimeout(0.2)
        port = sink.getsockname()[1]
        start = time.monotonic()
        cmd = ['curl', '--noproxy', '*', '--http3-only', '--max-time', '2',
               '--silent', '--show-error', '--write-out',
               '%{http_code}', f'https://127.0.0.1:{port}/observation']
        datagrams = []
        with subprocess.Popen(cmd, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as process:
            deadline = start + 5
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    payload, peer = sink.recvfrom(65535)
                    datagrams.append(len(payload))
                except socket.timeout:
                    pass
            out, err = process.communicate(timeout=3)
            result = dict(exit=process.returncode, http_code=out,
                          stderr=err.strip(), udp_payload_lengths=datagrams)
        if result['exit'] != 28 or out != '000' or not datagrams:
            raise RuntimeError(str(result))
        return result


if __name__ == '__main__':
    print(json.dumps(probe(), indent=2))
