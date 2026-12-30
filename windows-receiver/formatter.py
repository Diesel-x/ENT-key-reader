"""Card UID formatting logic (lives solely on the PC side)."""

from __future__ import annotations

FORMATS: list[tuple[str, str]] = [
    ("DEC", "DEC (десятичный, напр. 439041101)"),
    ("DEC_10", "DEC-10 (с ведущими нулями, 10 цифр)"),
    ("HEX", "HEX (напр. 1A2B3C4D)"),
    ("HEX_COLON", "HEX с двоеточиями (1A:2B:3C:4D)"),
    ("W26_PAIR", "Wiegand-26 (FC,ID)"),
    ("W26_DEC", "Wiegand-26 (24-бит DEC)"),
    ("W34_PAIR", "Wiegand-34 (FC,ID)"),
]

BYTE_ORDERS: list[tuple[str, str]] = [
    ("BIG_ENDIAN", "Прямой порядок байт (Big-Endian)"),
    ("LITTLE_ENDIAN", "Обратный порядок байт (Little-Endian)"),
]

SUFFIXES: list[tuple[str, str]] = [
    ("enter", "Enter"),
    ("tab", "Tab"),
    ("none", "Без суффикса"),
]


def normalize_uid_hex(raw_hex: str) -> str:
    return "".join(ch for ch in raw_hex.upper() if ch in "0123456789ABCDEF")


def _last_bytes_to_int(data: bytes, count: int) -> int:
    chunk = data[-count:] if len(data) > count else data
    return int.from_bytes(chunk, byteorder="big", signed=False)


def format_uid(raw_hex: str, fmt: str = "DEC", byte_order: str = "BIG_ENDIAN") -> str:
    cleaned = normalize_uid_hex(raw_hex)
    if not cleaned:
        return ""
    if len(cleaned) % 2 == 1:
        cleaned = "0" + cleaned

    data = bytes.fromhex(cleaned)
    if byte_order == "LITTLE_ENDIAN":
        data = data[::-1]

    if fmt == "HEX":
        return data.hex().upper()
    if fmt == "HEX_COLON":
        return ":".join(f"{b:02X}" for b in data)
    if fmt == "DEC":
        return str(int.from_bytes(data, byteorder="big", signed=False))
    if fmt == "DEC_10":
        val = str(int.from_bytes(data, byteorder="big", signed=False))
        return val.zfill(10) if len(val) < 10 else val
    if fmt == "W26_PAIR":
        v = _last_bytes_to_int(data, 3) & 0xFFFFFF
        facility = (v >> 16) & 0xFF
        card_id = v & 0xFFFF
        return f"{facility:03d},{card_id:05d}"
    if fmt == "W26_DEC":
        v = _last_bytes_to_int(data, 3) & 0xFFFFFF
        return str(v)
    if fmt == "W34_PAIR":
        v = _last_bytes_to_int(data, 4) & 0xFFFFFFFF
        facility = (v >> 16) & 0xFFFF
        card_id = v & 0xFFFF
        return f"{facility:05d},{card_id:05d}"
    return data.hex().upper()
