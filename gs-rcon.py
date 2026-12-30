#!/usr/bin/env python3
"""gs-rcon.py - a small RCON client that speaks the three dialects game servers use.

  source     Source RCON over TCP. ARK: Survival Ascended / Evolved, CS2 and other
             Source-engine servers, Rust when it runs with +rcon.web 0.
  minecraft  Minecraft Java RCON over TCP (server.properties: enable-rcon=true).
  rustws     Rust's WebSocket RCON, the one you get with +rcon.web 1.

Python 3.8+ standard library only. No pip install, no dependencies.

Examples
  gs-rcon.py --host 127.0.0.1 --port 28016 --pass secret --proto rustws "playerlist"
  gs-rcon.py --host 127.0.0.1 --port 25575 --pass secret --proto minecraft "list"
  gs-rcon.py --host 127.0.0.1 --port 27020 --pass secret --proto source "SaveWorld"

Exit codes: 0 ok, 1 authentication failed, 2 could not connect,
            3 connected but the server did not answer, 4 bad arguments.
"""

import argparse
import base64
import hashlib
import json
import os
import socket
import struct
import sys
import time

# Source / Minecraft packet types
SERVERDATA_RESPONSE_VALUE = 0
SERVERDATA_EXECCOMMAND = 2
SERVERDATA_AUTH_RESPONSE = 2
SERVERDATA_AUTH = 3


def die(code, msg):
    sys.stderr.write("gs-rcon: %s\n" % msg)
    sys.exit(code)


def pack_packet(req_id, ptype, body):
    payload = struct.pack("<ii", req_id, ptype) + body.encode("utf-8") + b"\x00\x00"
    return struct.pack("<i", len(payload)) + payload


def recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("server closed the connection")
        buf += chunk
    return buf


def read_packet(sock):
    (length,) = struct.unpack("<i", recv_exact(sock, 4))
    if length < 10 or length > 4 * 1024 * 1024:
        raise ValueError("bad packet length %d" % length)
    data = recv_exact(sock, length)
    req_id, ptype = struct.unpack("<ii", data[:8])
    body = data[8:-2].decode("utf-8", "replace")
    return req_id, ptype, body


class SocketRcon:
    """Source and Minecraft RCON, which share a packet layout."""

    def __init__(self, host, port, password, proto, timeout):
        self.host, self.port = host, port
        self.password = password
        self.proto = proto
        self.timeout = timeout
        self.sock = None
        self.next_id = 2

    def connect(self):
        self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        self.sock.settimeout(self.timeout)

    def authenticate(self):
        auth_id = 1
        self.sock.sendall(pack_packet(auth_id, SERVERDATA_AUTH, self.password))
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            try:
                req_id, ptype, _body = read_packet(self.sock)
            except socket.timeout:
                die(3, "connected to %s:%d but it did not answer the login" % (self.host, self.port))
            if ptype == SERVERDATA_AUTH_RESPONSE:
                if req_id == -1:
                    die(1, "wrong RCON password")
                return True
            # some servers send an empty response value before the auth reply
        die(3, "no auth response from %s:%d" % (self.host, self.port))

    def command(self, text):
        cmd_id = self.next_id
        self.next_id += 1
        self.sock.sendall(pack_packet(cmd_id, SERVERDATA_EXECCOMMAND, text))
        chunks = []
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            try:
                req_id, ptype, body = read_packet(self.sock)
            except socket.timeout:
                break
            except ConnectionError:
                break
            if ptype != SERVERDATA_RESPONSE_VALUE:
                continue
            if req_id not in (cmd_id, -1):
                continue
            if body == "":
                # Source sends an empty terminator after a split reply
                if chunks:
                    break
                continue
            chunks.append(body)
            if self.proto == "minecraft":
                break
            # give a split Source reply a moment to finish
            self.sock.settimeout(0.25)
        self.sock.settimeout(self.timeout)
        return "".join(chunks)

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass


class WebSocketRcon:
    """Rust's WebSocket RCON: ws://host:port/<password>, JSON messages."""

    def __init__(self, host, port, password, timeout):
        self.host, self.port = host, port
        self.password = password
        self.timeout = timeout
        self.sock = None

    def connect(self):
        self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        self.sock.settimeout(self.timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        path = "/" + self.password
        request = (
            "GET %s HTTP/1.1\r\n"
            "Host: %s:%d\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: %s\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n" % (path, self.host, self.port, key)
        )
        self.sock.sendall(request.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("server closed during the WebSocket handshake")
            head += chunk
            if len(head) > 65536:
                raise ConnectionError("handshake response too large")
        status = head.split(b"\r\n", 1)[0].decode("latin-1")
        if "101" not in status:
            die(1, "WebSocket handshake refused: %s" % status)
        accept = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
        ).decode()
        if accept not in head.decode("latin-1"):
            raise ConnectionError("server sent a bad Sec-WebSocket-Accept")

    def _send_frame(self, payload, opcode=0x1):
        data = payload.encode("utf-8") if isinstance(payload, str) else payload
        header = bytearray()
        header.append(0x80 | opcode)
        length = len(data)
        mask_bit = 0x80
        if length < 126:
            header.append(mask_bit | length)
        elif length < (1 << 16):
            header.append(mask_bit | 126)
            header += struct.pack(">H", length)
        else:
            header.append(mask_bit | 127)
            header += struct.pack(">Q", length)
        mask = os.urandom(4)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(bytes(header) + masked)

    def _read_frame(self):
        first = recv_exact(self.sock, 2)
        fin = first[0] & 0x80
        opcode = first[0] & 0x0F
        masked = first[1] & 0x80
        length = first[1] & 0x7F
        if length == 126:
            (length,) = struct.unpack(">H", recv_exact(self.sock, 2))
        elif length == 127:
            (length,) = struct.unpack(">Q", recv_exact(self.sock, 8))
        mask = recv_exact(self.sock, 4) if masked else None
        data = recv_exact(self.sock, length) if length else b""
        if mask:
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        return fin, opcode, data

    def command(self, text):
        msg = json.dumps({"Identifier": 1, "Message": text, "Name": "gs-ops-kit"})
        self._send_frame(msg)
        deadline = time.time() + self.timeout
        parts = []
        while time.time() < deadline:
            try:
                fin, opcode, data = self._read_frame()
            except socket.timeout:
                break
            if opcode == 0x8:
                break
            if opcode == 0x9:
                self._send_frame(data, opcode=0xA)
                continue
            if opcode not in (0x1, 0x0):
                continue
            try:
                payload = json.loads(data.decode("utf-8", "replace"))
            except ValueError:
                parts.append(data.decode("utf-8", "replace"))
                if fin:
                    break
                continue
            parts.append(str(payload.get("Message", "")))
            if fin:
                break
        return "".join(parts)

    def close(self):
        try:
            if self.sock:
                self._send_frame(b"", opcode=0x8)
                self.sock.close()
        except OSError:
            pass


def main(argv):
    ap = argparse.ArgumentParser(add_help=True, description="Send one RCON command and print the reply.")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--pass", dest="password", default="")
    ap.add_argument("--proto", choices=["source", "minecraft", "rustws"], default="source")
    ap.add_argument("--timeout", type=float, default=5.0)
    ap.add_argument("--json", action="store_true", help="print a JSON object instead of plain text")
    ap.add_argument("--quiet", action="store_true", help="print nothing, only set the exit code")
    ap.add_argument("command", nargs="+")
    args = ap.parse_args(argv)

    text = " ".join(args.command)
    if args.port <= 0:
        die(4, "invalid --port")

    if args.proto == "rustws":
        client = WebSocketRcon(args.host, args.port, args.password, args.timeout)
    else:
        client = SocketRcon(args.host, args.port, args.password, args.proto, args.timeout)

    try:
        client.connect()
    except (ConnectionRefusedError, socket.timeout, OSError) as exc:
        die(2, "cannot connect to %s:%d (%s)" % (args.host, args.port, exc))

    try:
        if isinstance(client, SocketRcon):
            client.authenticate()
        reply = client.command(text)
    except (ConnectionError, ValueError, OSError) as exc:
        die(2, "connection problem: %s" % exc)
    finally:
        client.close()

    if args.json:
        print(json.dumps({"ok": True, "proto": args.proto, "command": text, "response": reply}))
    elif not args.quiet:
        if reply:
            print(reply)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
