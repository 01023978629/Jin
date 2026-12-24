"""Local-only credential enrollment UI; never displays a stored credential."""
import base64
import hashlib

SCRIPT = """
const form = document.querySelector("form");
const field = document.querySelector("input");
const accept = document.querySelector("button");
const status = document.querySelector("#status");
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!form.reportValidity() || accept.disabled) return;
  accept.disabled = true;
  status.textContent = "저장 중…";
  const body = JSON.stringify({key: field.value});
  field.value = "";
  try {
    const result = await fetch("/api/claude-api-key", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body, cache: "no-store", redirect: "error"
    });
    if (result.ok) {
      status.textContent = "등록했습니다. API 요청은 보내지 않았습니다.";
      field.disabled = true;
      return;
    }
    status.textContent = result.status === 409 ? "이미 등록된 키가 있습니다. 기존 키는 변경하지 않았습니다." :
      result.status === 400 ? "Claude API 키 형식이 맞지 않습니다." : "저장하지 못했습니다. PC에서 Jin을 다시 열어 주세요.";
  } catch {
    status.textContent = "Jin에 연결하지 못했습니다.";
  }
  accept.disabled = false;
});
""".strip()

PAGE = """<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Jin · Claude API 키 등록</title><main>
<h1>Jin · Claude API 키 등록</h1>
<p>Claude Console에서 만든 API 키를 아래에 붙여넣으세요. Windows 자격 증명 관리자에만 저장합니다.</p>
<p>등록만으로 API가 실행되거나 비용이 청구되지 않습니다. 기존 구독 설정도 바뀌지 않습니다.</p>
<form method="post" autocomplete="off">
<label>Claude API 키 <input type="password" required minlength="20" maxlength="512" autocomplete="off" spellcheck="false"></label>
<button type="submit">등록</button></form>
<p id="status" role="status"></p>
<p><a href="/">Jin으로 돌아가기</a></p>
</main><script>""" + SCRIPT + """</script></html>"""

CSP = ("default-src 'none'; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'none'; script-src 'sha256-" +
       base64.b64encode(hashlib.sha256(SCRIPT.encode("utf-8")).digest()).decode("ascii") + "'")
