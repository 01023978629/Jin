"""One ephemeral loopback relay per CLI job. Never give the CLI a real API key."""
import contextlib
import http.client
import http.server
import json
import secrets
import threading
import claude_meter as meter


def clean(x):
    if isinstance(x, list):
        return [clean(i) for i in x]
    if isinstance(x, dict):
        return {k:clean(v) for k,v in x.items() if k != "cache_control"}
    return x


def payload(body):
    src = json.loads(body)
    if src.get("model") != meter.MODEL or not src.get("stream"):
        raise ValueError("unsupported model")
    if any(t.get("type","custom") != "custom" for t in src.get("tools", [])):
        raise ValueError("paid server tools disabled")
    data = {k:clean(src[k]) for k in ("model","messages","system","tools","tool_choice","stream","temperature","stop_sequences") if k in src}
    data.update(max_tokens=min(8192, int(src["max_tokens"])), service_tier="standard_only")
    return json.dumps(data, ensure_ascii=False).encode()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_POST(self):
        gate = self.server
        self.connection.settimeout(120)
        token = self.headers.get("x-api-key","")
        if not secrets.compare_digest(token,gate.token) or self.path.split("?")[0] != "/v1/messages":
            self.send_error(403)
            return
        upstream = None
        sent = False
        try:
            size = int(self.headers.get("Content-Length",0))
            if not 0 < size <= 32_000_000:
                raise ValueError("size")
            data = payload(self.rfile.read(size))
            ident = meter.reserve()
            upstream = http.client.HTTPSConnection("api.anthropic.com", timeout=120)
            upstream.request("POST","/v1/messages",data,{"Content-Type":"application/json",
                "anthropic-version":"2023-06-01","x-api-key":gate.key})
            res = upstream.getresponse()
            if res.status != 200:
                if res.status in (400,401,403,404,413,429):
                    meter.settle(ident,dict(input_tokens=0,output_tokens=0))
                gate.error = "Anthropic HTTP %d" % res.status
                self.send_error(400)
                return
            self.send_response(200)
            self.send_header("Content-Type","text/event-stream")
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            sent = True
            usage = {}
            final = False
            for line in res:
                if line.startswith(b"data:"):
                    event = json.loads(line[5:])
                    kind = event.get("type")
                    if kind == "message_start":
                        usage.update(event["message"]["usage"])
                    elif kind == "message_delta":
                        usage.update(event["usage"])
                        final = "output_tokens" in event["usage"]
                    elif kind == "message_stop" and final:
                        meter.settle(ident,usage)
                        gate.finished += 1
                self.wfile.write(line)
        except Exception as exc:
            gate.error = str(exc) if isinstance(exc, PermissionError) and not exc.errno else "예산 또는 API 응답 확인 실패"
            if not sent:
                self.send_error(403)
        finally:
            if upstream:
                upstream.close()


@contextlib.contextmanager
def relay(key):
    with http.server.HTTPServer(("127.0.0.1",0),Handler) as gate:
        gate.key = key
        gate.token = "sk-ant-local-" + secrets.token_hex(32)
        gate.error = ""
        gate.finished = 0
        gate.handle_error = lambda *args: None
        worker = threading.Thread(target=gate.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        try:
            yield gate
        finally:
            gate.shutdown()
            worker.join()

