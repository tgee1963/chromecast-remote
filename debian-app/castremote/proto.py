"""Minimal protobuf encoder/decoder, enough for the Android TV Remote v2 protocol."""
from __future__ import annotations

import asyncio

MAX_MESSAGE = 1 << 20


def _varint(value: int) -> bytes:
    value &= (1 << 64) - 1
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def field(number: int, value: int | str | bytes) -> bytes:
    """One encoded field. Nested messages are passed as their encoded bytes."""
    if isinstance(value, int):
        return _varint(number << 3) + _varint(value)
    if isinstance(value, str):
        value = value.encode()
    return _varint(number << 3 | 2) + _varint(len(value)) + value


def delimited(message: bytes) -> bytes:
    return _varint(len(message)) + message


class Message:
    """Decoded message: field number -> first value (int, or bytes if length-delimited)."""

    def __init__(self, data: bytes):
        self.fields: dict[int, int | bytes] = {}
        self._data = data
        self._pos = 0
        while self._pos < len(data):
            key = self._read_varint()
            number, wire = key >> 3, key & 7
            if wire == 0:
                value = self._read_varint()
            elif wire == 1:
                self._take(8)
                continue
            elif wire == 2:
                value = self._take(self._read_varint())
            elif wire == 5:
                self._take(4)
                continue
            else:
                raise ValueError(f"Unsupported wire type {wire}")
            self.fields.setdefault(number, value)

    def _take(self, length: int) -> bytes:
        end = self._pos + length
        if end > len(self._data):
            raise ValueError("Message is cut short")
        part = self._data[self._pos:end]
        self._pos = end
        return part

    def _read_varint(self) -> int:
        result = shift = 0
        while True:
            byte = self._take(1)[0]
            result |= (byte & 0x7F) << shift
            if not byte & 0x80:
                return result
            shift += 7
            if shift > 63:
                raise ValueError("Bad varint")

    def __contains__(self, number: int) -> bool:
        return number in self.fields

    def int(self, number: int, default: int = 0) -> int:
        value = self.fields.get(number)
        return value if isinstance(value, int) else default

    def str(self, number: int) -> str:
        value = self.fields.get(number)
        return value.decode(errors="replace") if isinstance(value, bytes) else ""

    def message(self, number: int) -> Message:
        value = self.fields.get(number)
        return Message(value if isinstance(value, bytes) else b"")


async def read_delimited(reader: asyncio.StreamReader) -> Message:
    length = shift = 0
    while True:
        byte = (await reader.readexactly(1))[0]
        length |= (byte & 0x7F) << shift
        if not byte & 0x80:
            break
        shift += 7
        if shift > 35:
            raise ValueError("Bad length prefix")
    if length > MAX_MESSAGE:
        raise ValueError("Message too large")
    return Message(await reader.readexactly(length))
