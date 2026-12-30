#!/usr/bin/env python3
"""
ENT Key Reader — PC Receiver & Control Center (Wi-Fi / USB-ADB / Bluetooth SPP).
All formatting, byte-order, suffix, clipboard, auto-typing, and logging live here.
Zero external dependencies: Python 3 stdlib only (tkinter + http.server + socket + Win32 SendInput).
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

from formatter import BYTE_ORDERS, FORMATS, SUFFIXES, format_uid, normalize_uid_hex

APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"
SPP_UUID = "00001101-0000-1000-8000-00805F9B34FB"

DEFAULT_CONFIG = {
    "port": 8765,
    "format": "DEC",
    "byte_order": "BIG_ENDIAN",
    "suffix": "enter",
    "auto_type": True,
    "copy_clipboard": False,
    "enable_bt": True,
    "enable_adb": True,
    "debounce_ms": 1200,
    "token": "",
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    try:
        CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Win32 SendInput (layout-independent Unicode typing)
# ---------------------------------------------------------------------------

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_TAB = 0x09
VK_RETURN = 0x0D

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", INPUT_UNION)]


def _send_input_events(events: list[INPUT]) -> None:
    if not events or sys.platform != "win32":
        return
    arr = (INPUT * len(events))(*events)
    sent = ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))
    if sent != len(events):
        err = ctypes.GetLastError()
        raise OSError(f"SendInput sent {sent}/{len(events)} events (WinError {err})")


def type_text_windows(text: str, suffix: str) -> None:
    events: list[INPUT] = []
    for ch in text:
        code = ord(ch)
        events.append(
            INPUT(
                type=INPUT_KEYBOARD,
                union=INPUT_UNION(ki=KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)),
            )
        )
        events.append(
            INPUT(
                type=INPUT_KEYBOARD,
                union=INPUT_UNION(
                    ki=KEYBDINPUT(
                        wVk=0,
                        wScan=code,
                        dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                        time=0,
                        dwExtraInfo=0,
                    )
                ),
            )
        )
    if suffix in ("enter", "tab"):
        vk = VK_RETURN if suffix == "enter" else VK_TAB
        events.append(
            INPUT(type=INPUT_KEYBOARD, union=INPUT_UNION(ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=0, time=0, dwExtraInfo=0)))
        )
        events.append(
            INPUT(
                type=INPUT_KEYBOARD,
                union=INPUT_UNION(ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)),
            )
        )
    _send_input_events(events)


# ---------------------------------------------------------------------------
# Helpers: LAN IP discovery & ADB reverse
# ---------------------------------------------------------------------------

def get_lan_ips() -> list[str]:
    ips: set[str] = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                ips.add(ip)
    except OSError:
        pass
    return sorted(ips)


def get_primary_lan_ip() -> tuple[str, list[str]]:
    """Returns (primary_ip, other_ips), preferring real home/office LAN IPs over VPN/virtual adapters."""
    all_ips = get_lan_ips()
    default_ip = ""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            default_ip = s.getsockname()[0]
    except OSError:
        pass

    def score(ip: str) -> tuple[int, int]:
        # Higher priority (lower score) for real LAN Wi-Fi/Ethernet addresses
        is_virtual_gw = 1 if ip.endswith(".1") else 0
        if ip.startswith("192.168."):
            return (0, is_virtual_gw)
        if ip.startswith("10."):
            return (1, is_virtual_gw)
        if ip.startswith("172.") and ip != default_ip:
            return (3, is_virtual_gw)
        if ip == default_ip and not ip.startswith("100."):
            return (2, is_virtual_gw)
        if ip.startswith("100."):  # Tailscale / CGNAT
            return (4, is_virtual_gw)
        return (5, is_virtual_gw)

    if not all_ips:
        return default_ip, []

    ranked = sorted(all_ips, key=score)
    primary = ranked[0]
    others = [ip for ip in ranked[1:]]
    return primary, others


def find_adb() -> str | None:
    adb = shutil.which("adb")
    if adb:
        return adb
    candidates = [
        Path.home() / "AppData" / "Local" / "Android" / "Sdk" / "platform-tools" / "adb.exe",
    ]
    for env_var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        val = os.environ.get(env_var)
        if val:
            candidates.append(Path(val) / "platform-tools" / "adb.exe")
    for p in candidates:
        if p.exists():
            return str(p)
    return None


def setup_adb_reverse(port: int) -> tuple[bool, str]:
    adb = find_adb()
    if not adb:
        return False, "adb не найден (установите platform-tools или добавьте в PATH)"
    try:
        res = subprocess.run(
            [adb, "reverse", f"tcp:{port}", f"tcp:{port}"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        if res.returncode == 0:
            return True, f"активен (tcp:{port})"
        err = (res.stderr or res.stdout).strip()
        return False, err or "устройство не подключено"
    except Exception as exc:
        return False, f"ошибка adb: {exc}"


# ---------------------------------------------------------------------------
# Win32 Bluetooth SDP registration (Serial Port Profile 0x1101)
# ---------------------------------------------------------------------------

class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _SOCKADDR_BTH(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("addressFamily", ctypes.c_ushort),
        ("btAddr", ctypes.c_uint64),
        ("serviceClassId", _GUID),
        ("port", ctypes.c_uint32),
    ]


class _SOCKET_ADDRESS(ctypes.Structure):
    _fields_ = [
        ("lpSockaddr", ctypes.c_void_p),
        ("iSockaddrLength", ctypes.c_int),
    ]


class _CSADDR_INFO(ctypes.Structure):
    _fields_ = [
        ("LocalAddr", _SOCKET_ADDRESS),
        ("RemoteAddr", _SOCKET_ADDRESS),
        ("iSocketType", ctypes.c_int),
        ("iProtocol", ctypes.c_int),
    ]


class _WSAQUERYSETW(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("lpszServiceInstanceName", wintypes.LPWSTR),
        ("lpServiceClassId", ctypes.POINTER(_GUID)),
        ("lpVersion", ctypes.c_void_p),
        ("lpszComment", wintypes.LPWSTR),
        ("dwNameSpace", wintypes.DWORD),
        ("lpNSProviderId", ctypes.c_void_p),
        ("lpszContext", wintypes.LPWSTR),
        ("dwNumberOfProtocols", wintypes.DWORD),
        ("lpafpProtocols", ctypes.c_void_p),
        ("lpszQueryString", wintypes.LPWSTR),
        ("dwNumberOfCsAddrs", wintypes.DWORD),
        ("lpcsaBuffer", ctypes.POINTER(_CSADDR_INFO)),
        ("dwOutputFlags", wintypes.DWORD),
        ("lpBlob", ctypes.c_void_p),
    ]


class WindowsBtSdp:
    """Registers the SPP UUID in Windows SDP so Android can connect over RFCOMM."""

    def __init__(self, bt_addr_str: str, channel: int) -> None:
        self._registered = False
        self._guid = _GUID(
            0x00001101,
            0x0000,
            0x1000,
            (ctypes.c_ubyte * 8)(0x80, 0x00, 0x00, 0x80, 0x5F, 0x9B, 0x34, 0xFB),
        )
        self._sa = _SOCKADDR_BTH(
            addressFamily=32,  # AF_BTH
            btAddr=int(bt_addr_str.replace(":", ""), 16),
            serviceClassId=self._guid,
            port=channel,
        )
        self._cs = _CSADDR_INFO()
        self._cs.LocalAddr.lpSockaddr = ctypes.cast(ctypes.byref(self._sa), ctypes.c_void_p)
        self._cs.LocalAddr.iSockaddrLength = ctypes.sizeof(self._sa)
        self._cs.iSocketType = socket.SOCK_STREAM
        self._cs.iProtocol = 3  # BTHPROTO_RFCOMM

        self._qs = _WSAQUERYSETW()
        self._qs.dwSize = ctypes.sizeof(_WSAQUERYSETW)
        self._qs.lpszServiceInstanceName = "ENT Key Reader"
        self._qs.lpServiceClassId = ctypes.pointer(self._guid)
        self._qs.lpszComment = "NFC Card Reader SPP"
        self._qs.dwNameSpace = 16  # NS_BTH
        self._qs.dwNumberOfCsAddrs = 1
        self._qs.lpcsaBuffer = ctypes.pointer(self._cs)

        self._ws2 = ctypes.windll.ws2_32
        self._ws2.WSASetServiceW.argtypes = [ctypes.POINTER(_WSAQUERYSETW), ctypes.c_int, wintypes.DWORD]
        self._ws2.WSASetServiceW.restype = ctypes.c_int

    def register(self) -> tuple[bool, int]:
        if sys.platform != "win32":
            return True, 0
        rc = self._ws2.WSASetServiceW(ctypes.byref(self._qs), 0, 0)  # RNRSERVICE_REGISTER
        if rc == 0:
            self._registered = True
            return True, 0
        return False, int(self._ws2.WSAGetLastError())

    def unregister(self) -> None:
        if self._registered and sys.platform == "win32":
            try:
                self._ws2.WSASetServiceW(ctypes.byref(self._qs), 2, 0)  # RNRSERVICE_DELETE
            except Exception:
                pass
            self._registered = False


# ---------------------------------------------------------------------------
# Core Receiver Service (HTTP + Bluetooth SPP + ADB watcher)
# ---------------------------------------------------------------------------

class CardReceiverCore:
    def __init__(self, cfg: dict, on_scan, on_status, dry_run: bool = False) -> None:
        self.cfg = cfg
        self.on_scan = on_scan
        self.on_status = on_status
        self.dry_run = dry_run

        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._last_uid = ""
        self._last_ts = 0.0
        self._httpd: ThreadingHTTPServer | None = None
        self._bt_sock: socket.socket | None = None
        self._bt_sdp: WindowsBtSdp | None = None

    def process_raw_uid(self, raw_hex: str, source: str, techs: list[str] | None = None) -> dict:
        uid = normalize_uid_hex(raw_hex)
        if not uid:
            return {"ok": False, "error": "empty uid_hex"}

        now = time.monotonic()
        debounce_s = max(0, int(self.cfg.get("debounce_ms", 1200))) / 1000.0
        with self._lock:
            if uid == self._last_uid and (now - self._last_ts) < debounce_s:
                return {"ok": True, "deduplicated": True, "uid_hex": uid}
            self._last_uid = uid
            self._last_ts = now

        fmt = str(self.cfg.get("format", "DEC"))
        byte_order = str(self.cfg.get("byte_order", "BIG_ENDIAN"))
        suffix = str(self.cfg.get("suffix", "enter"))
        formatted = format_uid(uid, fmt, byte_order)

        typed = False
        error = ""
        if self.cfg.get("auto_type", True) and not self.dry_run:
            try:
                type_text_windows(formatted, suffix)
                typed = True
            except Exception as exc:
                error = str(exc)

        event = {
            "time": datetime.now().strftime("%H:%M:%S"),
            "source": source.upper(),
            "uid_hex": uid,
            "formatted": formatted,
            "format": fmt,
            "byte_order": byte_order,
            "suffix": suffix,
            "techs": techs or [],
            "typed": typed,
            "error": error,
        }
        self.on_scan(event)
        return {"ok": not error, "uid_hex": uid, "formatted": formatted, "typed": typed, "error": error}

    def start(self) -> None:
        port = int(self.cfg.get("port", 8765))
        self._start_http(port)
        if self.cfg.get("enable_adb", True):
            threading.Thread(target=self._adb_loop, args=(port,), daemon=True).start()
        if self.cfg.get("enable_bt", True):
            threading.Thread(target=self._bt_loop, daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
        if self._bt_sdp is not None:
            self._bt_sdp.unregister()
            self._bt_sdp = None
        if self._bt_sock is not None:
            try:
                self._bt_sock.close()
            except Exception:
                pass

    def _start_http(self, port: int) -> None:
        core = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:
                return

            def _send_json(self, code: int, payload: dict) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _authorized(self) -> bool:
                token = str(core.cfg.get("token", "")).strip()
                if not token:
                    return True
                return self.headers.get("X-ENT-Token", "").strip() == token

            def do_GET(self) -> None:
                if self.path == "/ping":
                    if not self._authorized():
                        self._send_json(401, {"ok": False, "error": "invalid token"})
                        return
                    self._send_json(200, {"ok": True, "service": "ent-key-reader", "mode": "thin-phone"})
                    return
                self._send_json(404, {"ok": False, "error": "not found"})

            def do_POST(self) -> None:
                if self.path not in ("/raw", "/key"):
                    self._send_json(404, {"ok": False, "error": "not found"})
                    return
                if not self._authorized():
                    self._send_json(401, {"ok": False, "error": "invalid token"})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    data = json.loads(self.rfile.read(length).decode("utf-8"))
                except Exception:
                    self._send_json(400, {"ok": False, "error": "invalid JSON"})
                    return

                uid_hex = str(data.get("uid_hex") or data.get("formatted") or "").strip()
                source = str(data.get("source", "wifi")).strip()
                techs = data.get("techs") if isinstance(data.get("techs"), list) else []
                res = core.process_raw_uid(uid_hex, source, [str(t) for t in techs])
                self._send_json(200 if res.get("ok") else 400, res)

        self._httpd = ThreadingHTTPServer(("0.0.0.0", port), Handler)
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()
        self.on_status("http", f"слушает 0.0.0.0:{port}")

    def _adb_loop(self, port: int) -> None:
        last = ""
        while not self._stop.is_set():
            ok, msg = setup_adb_reverse(port)
            if msg != last:
                self.on_status("usb", msg)
                last = msg
            self._stop.wait(10.0 if ok else 5.0)

    def _bt_loop(self) -> None:
        if not hasattr(socket, "AF_BLUETOOTH") or not hasattr(socket, "BTPROTO_RFCOMM"):
            self.on_status("bt", "не поддерживается в этой сборке Python")
            return
        sock = None
        last_err = None
        for ch in range(4, 31):
            candidate = None
            try:
                candidate = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
                candidate.bind((socket.BDADDR_ANY, ch))
                candidate.listen(1)
                sock = candidate
                break
            except OSError as exc:
                last_err = exc
                if candidate is not None:
                    try:
                        candidate.close()
                    except OSError:
                        pass
        if sock is None:
            self.on_status("bt", f"BT-адаптер недоступен: {last_err}")
            return

        self._bt_sock = sock
        addr, channel = sock.getsockname()
        if sys.platform == "win32":
            sdp = WindowsBtSdp(addr, channel)
            ok, wsa_err = sdp.register()
            if ok:
                self._bt_sdp = sdp
                self.on_status("bt", f"слушает RFCOMM канал {channel} ({addr}, SDP OK)")
            else:
                self.on_status("bt", f"слушает RFCOMM канал {channel} (SDP err={wsa_err})")
        else:
            self.on_status("bt", f"слушает RFCOMM канал {channel} ({addr})")

        while not self._stop.is_set():
            try:
                client, caddr = sock.accept()
            except OSError:
                break
            self.on_status("bt", f"подключён телефон {caddr}")
            threading.Thread(target=self._handle_bt_client, args=(client,), daemon=True).start()

    def _handle_bt_client(self, client: socket.socket) -> None:
        buf = b""
        try:
            while not self._stop.is_set():
                chunk = client.recv(1024)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    text = line.decode("utf-8", errors="ignore").strip()
                    if not text:
                        continue
                    try:
                        data = json.loads(text)
                        uid_hex = str(data.get("uid_hex", "")).strip()
                        techs = data.get("techs") if isinstance(data.get("techs"), list) else []
                        self.process_raw_uid(uid_hex, "bluetooth", [str(t) for t in techs])
                    except json.JSONDecodeError:
                        # Also accept plain raw hex string lines
                        self.process_raw_uid(text, "bluetooth", [])
        except OSError:
            pass
        finally:
            try:
                client.close()
            except OSError:
                pass
            if not self._stop.is_set():
                self.on_status("bt", "ожидание подключения телефона")


# ---------------------------------------------------------------------------
# Tkinter Desktop GUI
# ---------------------------------------------------------------------------

class EntReceiverApp:
    def __init__(self, root: tk.Tk, cfg: dict, dry_run: bool = False) -> None:
        self.root = root
        self.cfg = cfg
        self.events_q: queue.Queue = queue.Queue()
        self.last_raw_uid = ""
        self.primary_ip, self.other_ips = get_primary_lan_ip()

        self.root.title("ENT Key Reader")
        self.root.geometry("680x540")
        self.root.minsize(600, 460)

        self.core = CardReceiverCore(
            cfg=self.cfg,
            on_scan=lambda ev: self.events_q.put(("scan", ev)),
            on_status=lambda kind, msg: self.events_q.put(("status", (kind, msg))),
            dry_run=dry_run,
        )

        self._build_ui()
        self.core.start()
        self.root.after(80, self._poll_queue)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        pad = {"padx": 12, "pady": 6}

        # Top connection hero: exact IP + Port to enter in phone app
        conn_frame = ttk.LabelFrame(self.root, text="Введите в приложении на телефоне")
        conn_frame.pack(fill="x", padx=12, pady=(10, 6))

        ip_row = ttk.Frame(conn_frame)
        ip_row.pack(fill="x", padx=10, pady=(6, 4))

        ip_text = self.primary_ip or "не найден"
        ttk.Label(ip_row, text="IP:", font=("Segoe UI", 10)).pack(side="left", padx=(0, 6))
        ttk.Label(
            ip_row,
            text=ip_text,
            font=("Consolas", 18, "bold"),
            foreground="#1565C0",
        ).pack(side="left", padx=(0, 10))
        ttk.Button(ip_row, text="Копировать IP", command=self._copy_ip).pack(side="left", padx=(0, 18))

        ttk.Label(ip_row, text="Порт:", font=("Segoe UI", 10)).pack(side="left", padx=(0, 6))
        ttk.Label(
            ip_row,
            text=str(self.cfg["port"]),
            font=("Consolas", 16, "bold"),
        ).pack(side="left")

        if self.other_ips:
            ttk.Label(
                conn_frame,
                text=f"Другие IP: {', '.join(self.other_ips)}",
                font=("Segoe UI", 8),
                foreground="#6B7280",
            ).pack(anchor="w", padx=10, pady=(0, 4))

        # Compact status strip
        st_row = ttk.Frame(conn_frame)
        st_row.pack(fill="x", padx=10, pady=(2, 8))
        self.lbl_http = ttk.Label(st_row, text="Wi-Fi: ...", foreground="#6B7280")
        self.lbl_http.pack(side="left", padx=(0, 16))
        self.lbl_usb = ttk.Label(st_row, text="USB: ...", foreground="#6B7280")
        self.lbl_usb.pack(side="left", padx=(0, 16))
        self.lbl_bt = ttk.Label(st_row, text="BT: ...", foreground="#6B7280")
        self.lbl_bt.pack(side="left")

        # Last card preview
        prev_frame = ttk.LabelFrame(self.root, text="Последняя карта")
        prev_frame.pack(fill="x", **pad)

        self.lbl_formatted = ttk.Label(prev_frame, text="—", font=("Consolas", 22, "bold"), foreground="#1565C0")
        self.lbl_formatted.pack(anchor="w", padx=10, pady=(6, 0))
        self.lbl_raw = ttk.Label(prev_frame, text="RAW: —", font=("Consolas", 9), foreground="#6B7280")
        self.lbl_raw.pack(anchor="w", padx=10, pady=(0, 6))

        # Formatting settings
        cfg_frame = ttk.LabelFrame(self.root, text="Формат")
        cfg_frame.pack(fill="x", **pad)

        self.var_format = tk.StringVar(value=self.cfg["format"])
        self.var_order = tk.StringVar(value=self.cfg["byte_order"])
        self.var_suffix = tk.StringVar(value=self.cfg["suffix"])
        self.var_auto_type = tk.BooleanVar(value=bool(self.cfg["auto_type"]))
        self.var_clipboard = tk.BooleanVar(value=bool(self.cfg["copy_clipboard"]))

        ttk.Label(cfg_frame, text="Вид:").grid(row=0, column=0, sticky="w", padx=8, pady=6)
        self.cb_format = ttk.Combobox(cfg_frame, values=[k for k, _ in FORMATS], state="readonly", width=15)
        self.cb_format.set(self.cfg["format"])
        self.cb_format.grid(row=0, column=1, sticky="w", padx=4, pady=6)
        self.cb_format.bind("<<ComboboxSelected>>", self._on_settings_change)

        ttk.Label(cfg_frame, text="Байты:").grid(row=0, column=2, sticky="w", padx=12, pady=6)
        self.cb_order = ttk.Combobox(cfg_frame, values=[k for k, _ in BYTE_ORDERS], state="readonly", width=15)
        self.cb_order.set(self.cfg["byte_order"])
        self.cb_order.grid(row=0, column=3, sticky="w", padx=4, pady=6)
        self.cb_order.bind("<<ComboboxSelected>>", self._on_settings_change)

        ttk.Label(cfg_frame, text="Суффикс:").grid(row=0, column=4, sticky="w", padx=12, pady=6)
        self.cb_suffix = ttk.Combobox(cfg_frame, values=[k for k, _ in SUFFIXES], state="readonly", width=8)
        self.cb_suffix.set(self.cfg["suffix"])
        self.cb_suffix.grid(row=0, column=5, sticky="w", padx=4, pady=6)
        self.cb_suffix.bind("<<ComboboxSelected>>", self._on_settings_change)

        chk_row = ttk.Frame(cfg_frame)
        chk_row.grid(row=1, column=0, columnspan=6, sticky="w", padx=8, pady=2)
        ttk.Checkbutton(
            chk_row, text="Вводить в активное окно", variable=self.var_auto_type, command=self._on_settings_change
        ).pack(side="left", padx=(0, 16))
        ttk.Checkbutton(
            chk_row, text="В буфер обмена", variable=self.var_clipboard, command=self._on_settings_change
        ).pack(side="left")

        btn_row = ttk.Frame(cfg_frame)
        btn_row.grid(row=2, column=0, columnspan=6, sticky="w", padx=8, pady=(4, 8))
        ttk.Button(btn_row, text="Тест", command=self._send_test).pack(side="left", padx=(0, 8))
        ttk.Button(btn_row, text="Копировать", command=self._copy_last).pack(side="left", padx=(0, 8))
        ttk.Button(btn_row, text="Очистить", command=self._clear_log).pack(side="left")

        # Scan log table
        log_frame = ttk.LabelFrame(self.root, text="Журнал")
        log_frame.pack(fill="both", expand=True, padx=12, pady=(6, 12))

        cols = ("time", "source", "raw", "formatted", "status")
        self.tree = ttk.Treeview(log_frame, columns=cols, show="headings", height=9)
        self.tree.heading("time", text="Время")
        self.tree.heading("source", text="Канал")
        self.tree.heading("raw", text="RAW")
        self.tree.heading("formatted", text="Результат")
        self.tree.heading("status", text="Статус")
        self.tree.column("time", width=75, anchor="center")
        self.tree.column("source", width=80, anchor="center")
        self.tree.column("raw", width=150, anchor="w")
        self.tree.column("formatted", width=190, anchor="w")
        self.tree.column("status", width=120, anchor="w")
        self.tree.pack(fill="both", expand=True, padx=6, pady=6)

    def _on_settings_change(self, _event=None) -> None:
        self.cfg["format"] = self.cb_format.get()
        self.cfg["byte_order"] = self.cb_order.get()
        self.cfg["suffix"] = self.cb_suffix.get()
        self.cfg["auto_type"] = self.var_auto_type.get()
        self.cfg["copy_clipboard"] = self.var_clipboard.get()
        save_config(self.cfg)

        if self.last_raw_uid:
            formatted = format_uid(self.last_raw_uid, self.cfg["format"], self.cfg["byte_order"])
            self.lbl_formatted.config(text=formatted)

    def _send_test(self) -> None:
        self.core.process_raw_uid("1A2B3C4D", "test", ["Test"])

    def _copy_ip(self) -> None:
        if self.primary_ip:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.primary_ip)

    def _copy_last(self) -> None:
        val = self.lbl_formatted.cget("text")
        if val and val != "—":
            self.root.clipboard_clear()
            self.root.clipboard_append(val)

    def _clear_log(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self.events_q.get_nowait()
                if kind == "status":
                    src, msg = payload
                    if src == "http":
                        self.lbl_http.config(text="● Wi-Fi: готов", foreground="#2E7D32")
                    elif src == "usb":
                        ok = msg.startswith("активен")
                        short = "готов" if ok else "нет кабеля"
                        self.lbl_usb.config(
                            text=f"● USB: {short}",
                            foreground="#2E7D32" if ok else "#6B7280",
                        )
                    elif src == "bt":
                        ok = "слушает" in msg or "подключён" in msg
                        short = "подключён" if "подключён" in msg else ("готов" if "слушает" in msg else "выкл")
                        self.lbl_bt.config(
                            text=f"● BT: {short}",
                            foreground="#2E7D32" if ok else "#6B7280",
                        )
                elif kind == "scan":
                    self._handle_scan_event(payload)
        except queue.Empty:
            pass
        self.root.after(80, self._poll_queue)

    def _handle_scan_event(self, ev: dict) -> None:
        self.last_raw_uid = ev["uid_hex"]
        self.lbl_formatted.config(text=ev["formatted"])
        self.lbl_raw.config(text=f"RAW: {ev['uid_hex']}  ·  {ev['source']}")

        if self.cfg.get("copy_clipboard", False):
            self.root.clipboard_clear()
            self.root.clipboard_append(ev["formatted"])

        status = f"Ошибка" if ev["error"] else ("Введено" if ev["typed"] else "Показано")
        self.tree.insert("", 0, values=(ev["time"], ev["source"], ev["uid_hex"], ev["formatted"], status))
        children = self.tree.get_children()
        if len(children) > 50:
            self.tree.delete(children[-1])

    def _on_close(self) -> None:
        save_config(self.cfg)
        self.core.stop()
        self.root.destroy()


def run_headless(cfg: dict, dry_run: bool) -> int:
    def on_scan(ev: dict) -> None:
        print(
            f"[{ev['time']}] {ev['source']:<9} | raw={ev['uid_hex']} -> "
            f"{ev['formatted']} (fmt={ev['format']}, order={ev['byte_order']}, typed={ev['typed']})",
            flush=True,
        )

    def on_status(kind: str, msg: str) -> None:
        print(f"[{kind.upper()}] {msg}", flush=True)

    core = CardReceiverCore(cfg=cfg, on_scan=on_scan, on_status=on_status, dry_run=dry_run)
    core.start()
    print(f"ENT Key Reader (headless) | порт {cfg['port']} | IP: {', '.join(get_lan_ips())}", flush=True)
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        core.stop()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="ENT Key Reader — PC Receiver")
    parser.add_argument("--port", type=int, default=None, help="HTTP port (default from config.json or 8765)")
    parser.add_argument("--headless", action="store_true", help="Run without GUI")
    parser.add_argument("--no-type", action="store_true", help="Dry-run: do not type into active window")
    parser.add_argument("--no-adb", action="store_true", help="Disable automatic adb reverse")
    parser.add_argument("--no-bt", action="store_true", help="Disable Bluetooth SPP server")
    args = parser.parse_args()

    cfg = load_config()
    if args.port is not None:
        cfg["port"] = args.port
    if args.no_adb:
        cfg["enable_adb"] = False
    if args.no_bt:
        cfg["enable_bt"] = False

    if args.headless:
        return run_headless(cfg, dry_run=args.no_type)

    root = tk.Tk()
    EntReceiverApp(root, cfg, dry_run=args.no_type)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
