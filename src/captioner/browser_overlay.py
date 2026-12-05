"""Local HTTP + SSE server for OBS Browser Source bilingual and Persian RTL captions."""

from __future__ import annotations

import json
import logging
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


logger = logging.getLogger(__name__)

DEFAULT_BROWSER_HOST = "127.0.0.1"
DEFAULT_BROWSER_PORT = 8765


def _build_overlay_html(mode: str) -> str:
    """Return self-contained transparent HTML/CSS/JS for OBS Browser Source ('both', 'fa', or 'en')."""
    show_en = mode in ("both", "en")
    show_fa = mode in ("both", "fa")

    en_block = (
        '<div id="en-box" class="caption-line en-line" dir="ltr"></div>'
        if show_en
        else ""
    )
    fa_block = (
        '<div id="fa-box" class="caption-line fa-line" dir="rtl" lang="fa"></div>'
        if show_fa
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Live Captions ({mode})</title>
<style>
  * {{
    box-sizing: border-box;
  }}
  html, body {{
    margin: 0;
    padding: 0;
    width: 100%;
    height: 100%;
    background: transparent;
    overflow: hidden;
  }}
  .stage {{
    width: 100%;
    height: 100%;
    display: flex;
    align-items: flex-end;
    justify-content: center;
    padding: 20px 36px 28px 36px;
  }}
  .caption-card {{
    max-width: 92vw;
    min-width: 240px;
    padding: 14px 26px;
    border-radius: 14px;
    background: rgba(12, 15, 22, 0.84);
    border: 1px solid rgba(255, 255, 255, 0.14);
    box-shadow: 0 8px 28px rgba(0, 0, 0, 0.45);
    opacity: 0;
    transform: translateY(6px);
    transition: opacity 140ms ease, transform 140ms ease;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }}
  .caption-card.visible {{
    opacity: 1;
    transform: translateY(0);
  }}
  .caption-line {{
    white-space: pre-wrap;
    word-break: break-word;
    text-shadow: 0 2px 6px rgba(0, 0, 0, 0.85);
  }}
  .caption-line:empty {{
    display: none;
  }}
  .en-line {{
    font-family: "Noto Sans", "Inter", "Segoe UI", Arial, sans-serif;
    font-size: 28px;
    font-weight: 600;
    line-height: 1.35;
    color: #f4f7fc;
    text-align: center;
    unicode-bidi: plaintext;
  }}
  .fa-line {{
    font-family: "Vazirmatn", "Noto Sans Arabic", "Noto Naskh Arabic", "Tahoma", sans-serif;
    font-size: 32px;
    font-weight: 600;
    line-height: 1.55;
    color: {"#ffe48f" if show_en else "#ffffff"};
    text-align: center;
    direction: rtl;
    unicode-bidi: plaintext;
  }}
</style>
</head>
<body>
  <div class="stage">
    <div id="card" class="caption-card">
      {en_block}
      {fa_block}
    </div>
  </div>
  <script>
    const MODE = "{mode}";
    const card = document.getElementById("card");
    const enBox = document.getElementById("en-box");
    const faBox = document.getElementById("fa-box");

    function render(state) {{
      const en = (state && state.english) ? state.english : "";
      const fa = (state && state.persian) ? state.persian : "";
      if (enBox) enBox.textContent = en;
      if (faBox) faBox.textContent = fa;

      let hasText = false;
      if (MODE === "en") hasText = en.length > 0;
      else if (MODE === "fa") hasText = fa.length > 0;
      else hasText = (en.length > 0 || fa.length > 0);

      if (hasText) card.classList.add("visible");
      else card.classList.remove("visible");
    }}

    function connect() {{
      const es = new EventSource("/events");
      es.onmessage = (ev) => {{
        try {{
          render(JSON.parse(ev.data));
        }} catch (_err) {{}}
      }};
      es.onerror = () => {{
        es.close();
        setTimeout(connect, 1000);
      }};
    }}

    fetch("/state", {{ cache: "no-store" }})
      .then((r) => r.json())
      .then(render)
      .catch(() => {{}});
    connect();
  </script>
</body>
</html>
"""


class _QuietThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class BrowserOverlayServer:
    """Serves live caption overlays and SSE updates to OBS Browser Sources."""

    def __init__(self, host: str = DEFAULT_BROWSER_HOST, port: int = DEFAULT_BROWSER_PORT) -> None:
        self.host = host
        self._requested_port = port
        self._port = port

        self._lock = threading.Lock()
        self._english = ""
        self._persian = ""
        self._translate_enabled = False
        self._revision = 0
        self._clients: set[queue.SimpleQueue[str | None]] = set()
        self._stopping = False

        self._server: _QuietThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self._port

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self._port}"

    def snapshot_json(self) -> str:
        with self._lock:
            return json.dumps(
                {
                    "english": self._english,
                    "persian": self._persian,
                    "translate_enabled": self._translate_enabled,
                    "revision": self._revision,
                },
                ensure_ascii=False,
            )

    def publish(self, english: str, persian: str, *, translate_enabled: bool) -> None:
        with self._lock:
            if (
                english == self._english
                and persian == self._persian
                and translate_enabled == self._translate_enabled
            ):
                return
            self._english = english
            self._persian = persian
            self._translate_enabled = translate_enabled
            self._revision += 1
            payload = json.dumps(
                {
                    "english": english,
                    "persian": persian,
                    "translate_enabled": translate_enabled,
                    "revision": self._revision,
                },
                ensure_ascii=False,
            )
            clients = list(self._clients)
        for q in clients:
            q.put(payload)

    def _register_client(self) -> tuple[queue.SimpleQueue[str | None], str]:
        q: queue.SimpleQueue[str | None] = queue.SimpleQueue()
        with self._lock:
            self._clients.add(q)
            initial = json.dumps(
                {
                    "english": self._english,
                    "persian": self._persian,
                    "translate_enabled": self._translate_enabled,
                    "revision": self._revision,
                },
                ensure_ascii=False,
            )
        return (q, initial)

    def _unregister_client(self, q: queue.SimpleQueue[str | None]) -> None:
        with self._lock:
            self._clients.discard(q)

    def start(self) -> None:
        if self._server is not None:
            return
        overlay = self
        self._stopping = False

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                del format, args

            def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                path = self.path.split("?", 1)[0]
                if path in ("/", "/both"):
                    self._send_bytes(200, "text/html; charset=utf-8", _build_overlay_html("both").encode("utf-8"))
                    return
                if path == "/fa":
                    self._send_bytes(200, "text/html; charset=utf-8", _build_overlay_html("fa").encode("utf-8"))
                    return
                if path == "/en":
                    self._send_bytes(200, "text/html; charset=utf-8", _build_overlay_html("en").encode("utf-8"))
                    return
                if path == "/state":
                    self._send_bytes(200, "application/json; charset=utf-8", overlay.snapshot_json().encode("utf-8"))
                    return
                if path == "/events":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()

                    client_q, initial = overlay._register_client()
                    try:
                        self.wfile.write(f"data: {initial}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        while not overlay._stopping:
                            try:
                                item = client_q.get(timeout=15.0)
                            except queue.Empty:
                                self.wfile.write(b": keepalive\n\n")
                                self.wfile.flush()
                                continue
                            if item is None:
                                break
                            self.wfile.write(f"data: {item}\n\n".encode("utf-8"))
                            self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    finally:
                        overlay._unregister_client(client_q)
                    return

                self._send_bytes(404, "text/plain; charset=utf-8", b"Not Found")

        self._server = _QuietThreadingHTTPServer((self.host, self._requested_port), Handler)
        self._port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, name="browser-overlay", daemon=True)
        self._thread.start()
        logger.info(
            "OBS Browser Source overlay listening at %s/ (dual) and %s/fa (Persian RTL)",
            self.base_url,
            self.base_url,
        )

    def stop(self) -> None:
        self._stopping = True
        with self._lock:
            clients = list(self._clients)
        for q in clients:
            q.put(None)

        server = self._server
        self._server = None
        thread = self._thread
        self._thread = None
        if server is not None:
            try:
                server.shutdown()
            finally:
                server.server_close()
        if thread is not None:
            thread.join(timeout=1.5)
