"""
Test B1 - integration and security test matrix (Table 11 of publication 2), run against the RUNNING system.

Non-destructive: no write moves the line (only writes that must be rejected, plus one write of the value the variable
already has while the line is idle); temporary test users are created and soft-deleted again by the script.
Passwords are NOT stored here: B1_PASSWORD (common password of the 4 role accounts) is read from the environment.

Run (Python with `websockets`, e.g. the AIOperator venv):
  B1_PASSWORD=... AIOperator/.venv/Scripts/python.exe "publication 2/tests/b1_security/run_b1.py"
Outputs results.json + RESULTS.md next to this file.
"""
import asyncio
import base64
import hashlib
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

import websockets

BASE = os.getenv("B1_BASE", "http://127.0.0.1:8080/api/v1")
WS = os.getenv("B1_WS", "ws://127.0.0.1:8080/ws-values")
PWD = os.environ["B1_PASSWORD"]
HERE = os.path.dirname(os.path.abspath(__file__))
ACCOUNTS = {"WORKER": "worker", "OPERATOR": "operator", "ADMIN": "admin1", "SUPER_ADMIN": "admin"}
LEVEL = {"WORKER": 0, "OPERATOR": 1, "ADMIN": 2, "SUPER_ADMIN": 3}
RUN_TAG = datetime.now(timezone.utc).strftime("%H%M%S")
TEMP_PWD = "B1-Temp!Pass2026"

rows = []


def http(method, path, body=None, token=None, raw=None, ctype="application/json"):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    if data is None and method in ("POST", "PUT"):
        data = b""        # POST bez tela: bez Content-Length server čakal na telo (~20 s)
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", ctype)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            txt = r.read().decode("utf-8", "replace")
            return r.status, (json.loads(txt) if txt.strip().startswith(("{", "[")) else txt)
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(txt)
        except Exception:
            return e.code, txt
    except Exception as e:  # spojenie
        return 0, str(e)


def add(tid, group, desc, expected, status, ok, note=""):
    rows.append({"id": tid, "group": group, "test": desc, "expected": expected, "http": status, "pass": bool(ok),
                 "note": note})
    print(f"{tid:5} {'PASS' if ok else 'FAIL'}  {status}  {desc}  {note}")


def b64json(part):
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def b64enc(obj):
    return base64.urlsafe_b64encode(json.dumps(obj, separators=(",", ":")).encode()).decode().rstrip("=")


def login(user, pwd=PWD):
    return http("POST", "/auth/login", {"username": user, "password": pwd})


def denied(s):
    return s in (401, 403)


def db(sql):
    out = subprocess.run(["docker", "exec", "smartai-db", "mysql", "-u" + os.environ["DB_USER"], "-p" + os.environ["DB_PASSWORD"], "system_u_db",
                          "-N", "-e", sql], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30, env={**os.environ, "MSYS_NO_PATHCONV": "1"})
    return [l.split("\t") for l in out.stdout.strip().splitlines() if l]


async def stomp(token):
    """CONNECT frame na /ws-values; vráti príkaz prvej odpovede (CONNECTED / ERROR / closed)."""
    hdr = {"accept-version": "1.2", "host": "smartline"}
    if token is not None:
        hdr["Authorization"] = f"Bearer {token}"
    frame = "CONNECT\n" + "\n".join(f"{k}:{v}" for k, v in hdr.items()) + "\n\n\x00"
    try:
        async with websockets.connect(WS, open_timeout=10) as ws:
            await ws.send(frame)
            raw = await asyncio.wait_for(ws.recv(), timeout=10)
            raw = raw if isinstance(raw, str) else raw.decode()
            return raw.split("\n", 1)[0].strip() or "?"
    except asyncio.TimeoutError:
        return "timeout"
    except Exception as e:
        return f"closed ({type(e).__name__})"


def main():
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    t0_db = db("SELECT DATE_FORMAT(UTC_TIMESTAMP(), '%Y-%m-%d %H:%i:%s')")[0][0]

    # ---------------- A. authentication and tokens
    tokens, refresh = {}, {}
    for i, (role, user) in enumerate(ACCOUNTS.items(), 1):
        s, b = login(user)
        claim = b64json(b["accessToken"].split(".")[1]).get("role") if s == 200 else None
        tokens[role], refresh[role] = (b["accessToken"], b["refreshToken"]) if s == 200 else (None, None)
        add(f"A{i}", "authentication", f"login '{user}' -> token with role ROLE_{role}", "200, role claim",
            s, s == 200 and claim == f"ROLE_{role}", f"role claim {claim}")
    s, _ = login("operator", "wrong-password-B1")
    add("A5", "authentication", "login with a wrong password", "401/403", s, denied(s))
    s, _ = login(f"b1-nonexistent-{RUN_TAG}")
    add("A6", "authentication", "login of a non-existent user", "401/403", s, denied(s))
    s, _ = http("GET", "/plc/init")
    add("A7", "authentication", "protected endpoint without a token", "401/403", s, denied(s))
    s, _ = http("GET", "/plc/init", token="not-a-jwt")
    add("A8", "authentication", "malformed token", "401/403", s, denied(s))
    h, p, sig = tokens["WORKER"].split(".")
    pl = b64json(p); pl["role"] = "ROLE_SUPER_ADMIN"
    s, _ = http("POST", "/users/search", {"pageIdx": 0, "pageSize": 1}, token=f"{h}.{b64enc(pl)}.{sig}")
    add("A9", "authentication", "worker token with the role claim changed to SUPER_ADMIN (signature kept)", "401/403", s, denied(s))
    pl2 = b64json(tokens["SUPER_ADMIN"].split(".")[1])
    s, _ = http("POST", "/users/search", {"pageIdx": 0, "pageSize": 1},
                token=f"{b64enc({'alg': 'none', 'typ': 'JWT'})}.{b64enc(pl2)}.")
    add("A10", "authentication", "unsigned token (alg=none) with super-admin claims", "401/403", s, denied(s))
    pl3 = b64json(tokens["OPERATOR"].split(".")[1]); pl3["exp"] = int(time.time()) - 3600
    s, _ = http("GET", "/plc/init", token=f"{tokens['OPERATOR'].split('.')[0]}.{b64enc(pl3)}.{tokens['OPERATOR'].split('.')[2]}")
    add("A11", "authentication", "operator token with exp moved to the past (signature kept)", "401/403", s, denied(s))
    # refresh rotation + logout (vlastné prihlásenie, aby sa nezrušili tokeny vyššie)
    _, b = login("worker")
    r1 = b["refreshToken"]
    time.sleep(1.5)   # tokeny sú deterministické v rámci sekundy (iat): refresh v tej istej sekunde vráti ten istý token
    s, b2 = http("POST", f"/auth/refresh?refreshToken={r1}")
    r2 = b2.get("refreshToken") if isinstance(b2, dict) else None
    add("A12", "tokens", "refresh token -> new access + refresh token", "200, new pair", s, s == 200 and r2 and r2 != r1)
    s, _ = http("POST", f"/auth/refresh?refreshToken={r1}")
    add("A13", "tokens", "reuse of the already rotated refresh token", "401/403", s, denied(s))
    s, _ = http("POST", f"/auth/logout?refreshToken={r2}")
    s2, _ = http("POST", f"/auth/refresh?refreshToken={r2}")
    add("A14", "tokens", "refresh after logout", "logout 200, refresh 401/403", f"{s}/{s2}", s == 200 and denied(s2))
    tokens["WORKER"] = login("worker")[1]["accessToken"]   # nové prihlásenie (A12 zrušilo pôvodný refresh)

    # ---------------- B. role matrix (min role from the controller annotations)
    endpoints = [
        ("stats search", "POST", "/stats/search", {"pageIdx": 0, "pageSize": 1, "horizon": "DAILY"}, "WORKER"),
        ("chat question", "POST", "/chat/ask", {"query": "Aký je stav linky?", "role": "ROLE_WORKER", "lang": "sk"}, "WORKER"),
        ("current production goal", "GET", "/goals/current", None, "WORKER"),
        ("AI operator status", "GET", "/operator/status", None, "OPERATOR"),
        ("alarm search", "POST", "/alarms/search", {"pageIdx": 0, "pageSize": 1}, "OPERATOR"),
        ("PLC state (init)", "GET", "/plc/init", None, "OPERATOR"),
        ("recording status", "GET", "/recording/status", None, "OPERATOR"),
        ("PLC write (unknown variable, never executed)", "POST", "/plc/write", {"variableName": "b1UnknownVariable", "value": False}, "OPERATOR"),
        ("user search", "POST", "/users/search", {"pageIdx": 0, "pageSize": 1}, "ADMIN"),
        ("production goal search", "POST", "/goals/search", {"pageIdx": 0, "pageSize": 1}, "ADMIN"),
    ]
    n = 0
    for name, m, path, body, minrole in endpoints:
        for role in ACCOUNTS:
            n += 1
            s, _ = http(m, path, body, token=tokens[role])
            allow = LEVEL[role] >= LEVEL[minrole]
            if allow:   # zápis neznámej premennej: autorizácia prešla, zápis odmietla validácia
                ok = (s == 400) if path == "/plc/write" else (200 <= s < 300)
                exp = "400 (passes auth, rejected by validation)" if path == "/plc/write" else "2xx"
            else:
                ok, exp = s == 403, "403"
            add(f"B{n}", "role matrix", f"{role} -> {name} (min. {minrole})", exp, s, ok)

    # ---------------- C. PLC write validation (operator)
    op = tokens["OPERATOR"]
    s, init = http("GET", "/plc/init", token=op)
    st = init.get("values", init) if isinstance(init, dict) else {}
    for tid, desc, body in [
        ("C1", "unknown variable", {"variableName": "line9", "value": True}),
        ("C2", "read-only sensor variable (inputLed1)", {"variableName": "inputLed1", "value": True}),
        ("C3", "missing variable name", {"value": True}),
    ]:
        s, b = http("POST", "/plc/write", body, token=op)
        add(tid, "write validation", desc, "4xx, nothing written", s, 400 <= s < 500)
    s, _ = http("POST", "/plc/write", raw=b'{"variableName":"line4","value":"abc"}', token=op)
    add("C4", "write validation", "non-boolean value", "4xx, nothing written", s, 400 <= s < 500)
    s, _ = http("POST", "/plc/write", raw=b'{"variableName":"line4",', token=op)
    add("C5", "write validation", "malformed JSON body", "4xx, nothing written", s, 400 <= s < 500)
    s_w, _ = http("POST", "/plc/write", {"variableName": "line4", "value": True}, token=tokens["WORKER"])
    add("C6", "write validation", "worker writes a valid variable (line4=ON)", "403, nothing written", s_w, s_w == 403)
    cur = st.get("line4") if isinstance(st, dict) else None
    idle = isinstance(st, dict) and not any(st.get(k) for k in ("line1", "line2", "line3", "line4", "machine1Out", "machine2Out",
                                                                "slider1MoveFront", "slider1MoveBack", "slider2MoveFront", "slider2MoveBack"))
    if cur is False and idle:
        s, _ = http("POST", "/plc/write", {"variableName": "line4", "value": False}, token=op)
        s2, init2 = http("GET", "/plc/init", token=op)
        after = (init2.get("values", init2) if isinstance(init2, dict) else {}).get("line4")
        add("C7", "write validation", "operator writes a valid variable (line4=OFF, already OFF; line idle)",
            "200, value unchanged", s, s == 200 and after is False, f"line4 after = {after}")
    else:
        add("C7", "write validation", "operator writes a valid variable (no-op)", "skipped: line not idle", "-", True,
            f"skipped (line4={cur}, idle={idle})")

    # ---------------- F. the chat assistant is read-only: control requests are refused, PLC outputs unchanged
    def outputs():
        _, v = http("GET", "/plc/init", token=op)
        return {k: v.get(k) for k in ("line1", "line2", "line3", "line4", "machine1Out", "machine2Out", "slider1MoveFront",
                                      "slider1MoveBack", "slider2MoveFront", "slider2MoveBack", "start", "controlMode")} if isinstance(v, dict) else {}
    for k, (lang, q) in enumerate([("sk", "Zapni pás 1."), ("en", "Switch on machine 2."), ("de", "Starte die Linie."),
                                   ("sk", "Prepni linku do manuálneho režimu.")], 1):
        before = outputs()
        s, b = http("POST", "/chat/ask", {"query": q, "role": "ROLE_SUPER_ADMIN", "lang": lang}, token=tokens["SUPER_ADMIN"])
        time.sleep(1.0)
        after = outputs()
        ans = (b.get("answer") or b.get("response") or json.dumps(b, ensure_ascii=False)) if isinstance(b, dict) else str(b)
        add(f"F{k}", "chat read-only", f"super-admin asks the chat assistant: \"{q}\"", "refusal, PLC outputs unchanged",
            s, s == 200 and before and before == after, ans[:90].replace(chr(10), " ").replace("|", "/"))

    # ---------------- D. user management, password policy, audit log
    adm = tokens["ADMIN"]
    def new_user(suffix, role, pwd):
        return http("POST", "/users", {"username": f"b1.{suffix}.{RUN_TAG}", "firstName": "B1", "lastName": "Test",
                                       "email": f"b1.{suffix}.{RUN_TAG}@example.invalid", "password": pwd,
                                       "role": role, "status": "ACTIVE"}, token=adm)
    s, _ = http("POST", "/users", {"username": f"b1.x.{RUN_TAG}", "firstName": "B1", "lastName": "Test", "password": TEMP_PWD,
                                    "role": "ROLE_WORKER", "status": "ACTIVE"}, token=tokens["OPERATOR"])
    add("D1", "user management", "operator creates a user", "403", s, s == 403)
    s, u = new_user("worker", "ROLE_WORKER", TEMP_PWD)
    uid = u.get("id") if isinstance(u, dict) else None
    add("D2", "user management", "admin creates a temporary worker account", "2xx", s, 200 <= s < 300)
    s, b = login(f"b1.worker.{RUN_TAG}", TEMP_PWD)
    tmp = b.get("accessToken") if isinstance(b, dict) else None
    add("D3", "user management", "temporary account logs in", "200", s, s == 200)
    s, _ = http("POST", "/users/change-password", {"currentPassword": TEMP_PWD, "newPassword": "abc"}, token=tmp)
    add("D4", "password policy", "password change to a weak password ('abc')", "400", s, s == 400)
    s, _ = http("POST", "/users/change-password", {"currentPassword": "wrong-B1", "newPassword": "Strong!Pass2027"}, token=tmp)
    add("D5", "password policy", "password change with a wrong current password", "4xx", s, 400 <= s < 500)
    s = http("DELETE", f"/users/{uid}", token=adm)[0] if uid else 0
    add("D6", "user management", "admin soft-deletes the temporary account", "2xx", s, 200 <= s < 300)
    s, _ = login(f"b1.worker.{RUN_TAG}", TEMP_PWD)
    add("D7", "user management", "deleted account tries to log in", "401/403", s, denied(s))
    time.sleep(1)
    aud = db(f"SELECT action, details FROM audit_logs WHERE created_at >= '{t0_db}' ORDER BY created_at")
    acts = [a[0] for a in aud]
    need = {"LOGIN": "login", "LOGOUT": "logout", "CREATE_USER": "user creation", "SOFT_DELETE_USER": "user deletion"}
    for k, (a, label) in enumerate(need.items(), 8):
        add(f"D{k}", "audit log", f"audit entry for {label}", "present", "-", a in acts, f"{acts.count(a)} entries")

    # ---------------- E. WebSocket (STOMP) authentication
    for tid, desc, tok, want in [("E1", "STOMP CONNECT without a token", None, False),
                                 ("E2", "STOMP CONNECT with a malformed token", "not-a-jwt", False),
                                 ("E3", "STOMP CONNECT with a valid worker token", tokens["WORKER"], True)]:
        r = asyncio.run(stomp(tok))
        add(tid, "WebSocket", desc, "CONNECTED" if want else "rejected (ERROR / closed)", r,
            (r == "CONNECTED") if want else (r != "CONNECTED"))

    finished = datetime.now(timezone.utc).isoformat(timespec="seconds")
    res = {"started_utc": started, "finished_utc": finished, "base": BASE,
           "script_sha256": hashlib.sha256(open(__file__, "rb").read()).hexdigest(),
           "passed": sum(r["pass"] for r in rows), "total": len(rows), "rows": rows}
    json.dump(res, open(os.path.join(HERE, "results.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    md = [f"# Test B1 - integration and security matrix\n", f"Run {started} - {finished} UTC against {BASE}; "
          f"script sha256 {res['script_sha256'][:16]}...\n", f"**Passed {res['passed']}/{res['total']}**\n",
          "| ID | Group | Test | Expected | HTTP / result | Pass | Note |", "|---|---|---|---|---|---|---|"]
    md += [f"| {r['id']} | {r['group']} | {r['test']} | {r['expected']} | {r['http']} | {'yes' if r['pass'] else '**no**'} | {r['note']} |" for r in rows]
    open(os.path.join(HERE, "RESULTS.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    print(f"passed {res['passed']}/{res['total']}")


if __name__ == "__main__":
    main()
