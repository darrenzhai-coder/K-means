"""极简 Firefox WebDriver BiDi 客户端（纯标准库，无第三方依赖）。

背景：本机网络下载 Playwright Chromium 过慢（~14KB/s），且 snap Firefox 的
Marionette 命令在受限容器中不响应 NewSession；但 Firefox 的 WebDriver BiDi
（`--remote-debugging-port`）工作正常。本模块实现最小 WebSocket + BiDi 协议，
用于自动化交互、JS 求值与整页截图。

用法示例：
    with BidiSession(width=1600, height=1100) as s:
        s.navigate("file:///path/index.html")
        s.wait_js("window.LAB && LAB.version")
        s.js("LAB.finish(); return true;")
        s.screenshot("shot.png", full_page=True)
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time

FIREFOX = "/snap/firefox/current/usr/lib/firefox/firefox"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _WebSocket:
    """够用即可的 WebSocket 客户端（文本帧 + ping/pong + 分片重组）。"""

    def __init__(self, host: str, port: int, timeout: float = 30.0, path: str = "/session"):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket 握手失败")
            resp += chunk
        status = resp.split(b"\r\n", 1)[0]
        if b"101" not in status:
            raise ConnectionError(f"WebSocket 握手失败: {status!r}")
        expect = base64.b64encode(hashlib.sha1(
            (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        if expect.encode() not in resp:
            raise ConnectionError("WebSocket Accept 校验失败")

    def _send_frame(self, payload: bytes, opcode: int = 0x1):
        mask = os.urandom(4)
        n = len(payload)
        header = bytearray([0x80 | opcode])
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def _recv_exact(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("WebSocket 连接关闭")
            buf += chunk
        return buf

    def recv_message(self) -> str:
        fragments = []
        while True:
            b1, b2 = self._recv_exact(2)
            fin = b1 & 0x80
            opcode = b1 & 0x0F
            masked = b2 & 0x80
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            data = self._recv_exact(length)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if opcode == 0x9:  # ping → pong
                self._send_frame(data, 0xA)
                continue
            if opcode == 0xA:  # pong
                continue
            if opcode == 0x8:  # close
                raise ConnectionError("WebSocket 被对端关闭")
            fragments.append(data)
            if fin:
                return b"".join(fragments).decode("utf-8")

    def send_json(self, obj: dict):
        self._send_frame(json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def close(self):
        try:
            self._send_frame(b"", 0x8)
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass


class BidiSession:
    """启动无头 Firefox（BiDi）并封装常用操作。"""

    def __init__(self, width: int = 1600, height: int = 1100,
                 startup_timeout: float = 60.0):
        self.width = width
        self.height = height
        self.startup_timeout = startup_timeout
        self.port = _free_port()
        self.profile_dir = tempfile.mkdtemp(prefix="ffbidi-")
        self.proc = None
        self.ws = None
        self.context = None
        self._id = 0
        self._log = None

    # ---------- 生命周期 ----------
    def start(self):
        os.makedirs(self.profile_dir, exist_ok=True)
        log_path = os.path.join(self.profile_dir, "firefox.log")
        self._log = open(log_path, "wb")
        env = dict(os.environ)
        env["MOZ_HEADLESS"] = "1"
        env["HOME"] = env.get("HOME", "/tmp")
        self.proc = subprocess.Popen(
            [FIREFOX, "--headless", f"--remote-debugging-port={self.port}",
             "--no-remote", "--profile", self.profile_dir,
             f"--window-size={self.width},{self.height}", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=self._log, env=env)
        deadline = time.time() + self.startup_timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                err = open(log_path, "rb").read().decode("utf-8", "ignore")[-600:]
                raise RuntimeError("Firefox 启动失败: " + err)
            try:
                self.ws = _WebSocket("127.0.0.1", self.port)
                break
            except OSError:
                time.sleep(0.4)
        if self.ws is None:
            raise RuntimeError("无法连接 Firefox BiDi WebSocket")
        self._cmd("session.new", {"capabilities": {}})
        tree = self._cmd("browsingContext.getTree", {})
        self.context = tree["contexts"][0]["context"]
        self.set_viewport(self.width, self.height)
        return self

    def __enter__(self):
        return self.start()

    def close(self):
        try:
            self._cmd("browser.close", {})
        except Exception:
            pass
        try:
            self.ws.close()
        except Exception:
            pass
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self._log:
            self._log.close()
        shutil.rmtree(self.profile_dir, ignore_errors=True)

    def __exit__(self, *exc):
        self.close()

    # ---------- 协议 ----------
    def _cmd(self, method: str, params: dict | None = None):
        self._id += 1
        want = self._id
        self.ws.send_json({"id": want, "method": method, "params": params or {}})
        while True:
            msg = json.loads(self.ws.recv_message())
            if msg.get("id") != want:
                continue  # 事件帧
            if msg.get("type") == "error":
                raise RuntimeError(f"BiDi {method} 失败: {msg.get('error')} {msg.get('message')}")
            return msg.get("result", {})

    # ---------- 便捷操作 ----------
    def set_viewport(self, width: int, height: int):
        try:
            self._cmd("browsingContext.setViewport",
                      {"context": self.context,
                       "viewport": {"width": width, "height": height}})
        except RuntimeError:
            pass

    def navigate(self, url: str, wait: str = "complete"):
        return self._cmd("browsingContext.navigate",
                         {"context": self.context, "url": url, "wait": wait})

    def js(self, expression: str, await_promise: bool = False):
        res = self._cmd("script.evaluate", {
            "expression": expression,
            "target": {"context": self.context},
            "awaitPromise": await_promise,
        })
        if res.get("type") == "exception":
            raise RuntimeError("页面 JS 异常: " + json.dumps(res.get("exceptionDetails"), ensure_ascii=False))
        return res.get("result", {}).get("value")

    def wait_js(self, expression: str, timeout: float = 20.0, interval: float = 0.2):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if self.js(f"!!({expression})"):
                    return True
            except RuntimeError:
                pass
            time.sleep(interval)
        raise TimeoutError(f"等待 JS 条件超时: {expression}")

    def console_errors(self):
        return self.js("window.__LAB_ERRORS__ || []")

    def screenshot(self, path: str, full_page: bool = True):
        params = {"context": self.context, "origin": "document"} if full_page else \
                 {"context": self.context, "origin": "viewport"}
        try:
            data = self._cmd("browsingContext.captureScreenshot", params)["data"]
        except RuntimeError:
            if not full_page:
                raise
            self.js("window.scrollTo(0,0)")
            data = self._cmd("browsingContext.captureScreenshot",
                            {"context": self.context})["data"]
        with open(path, "wb") as fh:
            fh.write(base64.b64decode(data))
        return path


if __name__ == "__main__":
    import sys
    url = sys.argv[1] if len(sys.argv) > 1 else "about:blank"
    out = sys.argv[2] if len(sys.argv) > 2 else "bidi-shot.png"
    with BidiSession(1400, 900) as s:
        s.navigate(url)
        s.wait_js("document.readyState === 'complete'")
        print("title =", s.js("document.title"))
        print("dims  =", s.js("[innerWidth,innerHeight,document.body.scrollHeight]"))
        s.screenshot(out)
        print("saved:", out, os.path.getsize(out), "bytes")
