"""Standalone Midea BLE v1 provisioning protocol (MIT; see LICENSE)."""
from __future__ import annotations

import asyncio
import re
from hashlib import md5
from secrets import token_bytes

from cryptography.hazmat.primitives import padding, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

WRITE_UUID = '0000ff81-0000-1000-8000-00805f9b34fb'
REPLY_UUID = '0000ff82-0000-1000-8000-00805f9b34fb'
BOOTSTRAP = b'xhdiwjnchekd4d51'
MANUFACTURER = 0x06A8


class ProtocolError(Exception):
    pass


def encrypt(data: bytes, key: bytes) -> bytes:
    pad = padding.PKCS7(128).padder()
    cipher = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return cipher.update(pad.update(data) + pad.finalize()) + cipher.finalize()


def decrypt(data: bytes, key: bytes) -> bytes:
    if not data or len(data) % 16:
        raise ProtocolError('Invalid encrypted response')
    try:
        cipher = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
        pad = padding.PKCS7(128).unpadder()
        return pad.update(cipher.update(data) + cipher.finalize()) + pad.finalize()
    except ValueError:
        raise ProtocolError('Invalid encrypted response') from None


def encode_frame(seq: int, cmd: int, data: bytes, key: bytes) -> bytes:
    enc = encrypt(data, key)
    if not 1 <= seq <= 255 or len(enc) + 4 > 255:
        raise ProtocolError('Invalid frame length or sequence')
    content = bytes([len(enc) + 4, seq, cmd]) + enc
    return b'\xaa\x55' + content + bytes([-sum(content) & 255])


class FrameBuffer:
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, chunk: bytes) -> list[bytes]:
        self.buffer.extend(chunk)
        if len(self.buffer) > 2048:
            raise ProtocolError('Receive buffer overflow')
        frames = []
        while len(self.buffer) >= 3:
            size = self.buffer[2] + 2
            if self.buffer[:2] != b'\xaa\x55' or size < 22 or (size - 6) % 16:
                raise ProtocolError('Invalid frame header')
            if len(self.buffer) < size:
                break
            frame = bytes(self.buffer[:size])
            del self.buffer[:size]
            if sum(frame[2:]) & 255:
                raise ProtocolError('Invalid frame checksum')
            frames.append(frame)
        return frames


def validate_wifi(ssid: str, password: str) -> None:
    if not 1 <= len(ssid.encode('utf-8')) <= 32 or '\0' in ssid:
        raise ValueError('SSID must contain 1–32 UTF-8 bytes and no NUL')
    if not 8 <= len(password.encode('utf-8')) <= 63 or '\0' in password:
        raise ValueError('Password must contain 8–63 UTF-8 bytes and no NUL')


def wifi_payload(ssid: str, password: str, address: str, mode: int = 2) -> bytes:
    validate_wifi(ssid, password)
    if mode not in (1, 2):
        raise ValueError('Invalid setup mode')
    if not re.fullmatch(r'(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}', address):
        raise ValueError('Expected a Bluetooth MAC address (Linux)')
    mac = bytes.fromhex(address.replace(':', ''))
    ssid_bytes, password_bytes = ssid.encode(), password.encode()
    random_code = token_bytes(2) + md5(mac + password_bytes).digest()[:14]
    return (bytes([mode]) + mac + bytes([0, len(ssid_bytes), len(password_bytes)])
            + ssid_bytes + password_bytes + random_code + bytes(5))


def parse_serial(body: bytes) -> str:
    if len(body) < 33 or body[0] != 0 or not re.fullmatch(rb'[A-Za-z0-9]{32}', body[1:33]):
        raise ProtocolError('Invalid device information')
    return body[1:33].decode('ascii')


def network_status(body: bytes) -> tuple[int, int] | None:
    if len(body) >= 3 and body[0] == 1:
        return body[1], body[2]
    return None


class Session:
    """One connected Bleak client; no Internet or cloud API calls."""
    def __init__(self, client):
        self.client = client
        self.seq = 0
        self.key = None
        self.buffer = FrameBuffer()
        self.replies = asyncio.Queue(maxsize=128)
        self.statuses = asyncio.Queue(maxsize=128)
        self.failure = None

    def receive(self, _, data):
        try:
            for frame in self.buffer.feed(data):
                queue = self.statuses if frame[4] == 0x0D else self.replies
                queue.put_nowait(frame)
        except (ProtocolError, asyncio.QueueFull):
            self.failure = ProtocolError('Invalid or excessive BLE responses')
            for queue in (self.replies, self.statuses):
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(self.failure)

    async def request(self, cmd, data, key):
        if self.failure:
            raise self.failure
        self.seq = self.seq % 255 + 1
        frame = encode_frame(self.seq, cmd, data, key)
        async with asyncio.timeout(30):
            for offset in range(0, len(frame), 20):
                await self.client.write_gatt_char(WRITE_UUID, frame[offset:offset+20], response=True)
        async with asyncio.timeout(12):
            while True:
                reply = await self.replies.get()
                if isinstance(reply, Exception):
                    raise reply
                if reply[4] == cmd:
                    self.seq = reply[3]
                    return decrypt(reply[5:-1], key)

    async def handshake(self):
        await self.client.start_notify(REPLY_UUID, self.receive)
        peer = await self.request(1, b'\x01' + bytes(9), BOOTSTRAP)
        if len(peer) != 66 or peer[:2] != b'\x01\x02':
            raise ProtocolError('Unexpected public-key response')
        try:
            public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b'\x04' + peer[2:])
        except ValueError:
            raise ProtocolError('Invalid peer public key') from None
        private = ec.generate_private_key(ec.SECP256R1())
        key = private.exchange(ec.ECDH(), public)[:16]
        own = private.public_key().public_bytes(serialization.Encoding.X962,
                                                  serialization.PublicFormat.UncompressedPoint)[1:]
        ack = await self.request(1, b'\x02\x02' + own + encrypt(b'midea_blekeyc', key), BOOTSTRAP)
        if len(ack) < 3 or ack[0] != 2 or ack[2] != 0:
            raise ProtocolError('Handshake rejected')
        self.key = key

    async def device_serial(self):
        return parse_serial(await self.request(0x63, bytes(19), self.key))

    async def configure_wifi(self, payload):
        ack = await self.request(0x69, payload, self.key)
        if not ack:
            raise ProtocolError('Empty Wi-Fi acknowledgement')
        return ack[0]

    async def wait_network(self, timeout=75):
        async with asyncio.timeout(timeout):
            while True:
                frame = await self.statuses.get()
                if isinstance(frame, Exception):
                    raise frame
                status = network_status(decrypt(frame[5:-1], self.key))
                if status is None:
                    continue
                stage, error = status
                print(f'Network status: stage={stage}, error={error}', flush=True)
                if error or stage == 4:
                    return stage, error
