"""HTTP 응답과 JSON 요청 본문을 처리하는 핸들러 믹스인."""

import json

MAX_BODY = 2 * 1024 * 1024          # 2MB — 브라우저 상태 한 덩어리면 충분합니다


class ResponseMixin:
    # ── 응답 도우미 ──
    def _send(self, status, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _json(self, obj, status=200):
        self._send(status, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def _err(self, status, code, message, extra=None):
        body = {"ok": False, "error": code, "message": message}
        if extra:
            body.update(extra)
        self._json(body, status)

    def _read_body(self):
        """POST 본문을 한 번만 읽어 둡니다 (keep-alive 연결에서 본문이 남아
        다음 요청의 요청줄을 망치는 일을 막습니다)."""
        if getattr(self, "_raw", None) is not None:
            return self._raw
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0:
            self._raw = b""
            return self._raw
        if n > MAX_BODY:
            self._raw = None
            raise ValueError("본문이 너무 큽니다")
        self._raw = self.rfile.read(n) or b""
        return self._raw

    def _body(self):
        raw = self._read_body()
        if not raw or not raw.strip():
            return {}
        doc = json.loads(raw.decode("utf-8"))
        if not isinstance(doc, dict):
            raise ValueError("JSON 객체가 아닙니다")
        return doc
