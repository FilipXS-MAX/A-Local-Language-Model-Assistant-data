"""End-to-end response time of POST /api/v1/chat/ask (Tables 9 and 10 of publication 2), run once on the frozen system.

Six categories of Table 9, 10 requests per category, English, one request at a time
without concurrent load. The time is measured on the client (wall clock from sending the request to receiving the complete
answer) on the same machine as the server. Order: 10 rounds, each round goes once through the six categories (round-robin,
so that a slow drift of the server affects all categories equally). One warm-up request before the measurement is stored
but not counted.

Run from nlp_eval/ (stack running, AI operator off):
  ../AISummarizer/.venv/Scripts/python.exe run_latency.py
Output: publication 2/tests/latency/ (results.json, RESULTS.md).
"""
import hashlib
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "publication 2", "tests", "latency")
sys.path.insert(0, HERE)
from run_ask_eval import post  # noqa: E402

BASE = "http://127.0.0.1:8080"
USER, PASSWORD = os.environ["ASK_USER"], os.environ["ASK_PASSWORD"]
ROUNDS = 10

CATEGORIES = [  # (key, label, questions used in the rounds; two alternating forms where Table 9 gives two)
    ("conversational", "Conversational (NONE)", ["How are you?"]),
    ("pieces", "Pieces produced (DATABASE, specific day / today)",
     ["How many pieces were produced on 19 June 2026?", "How many pieces were produced today?"]),
    ("alarms", "Alarms (DATABASE, specific date)", ["What alarms were triggered on 1 October 2026?"]),
    ("live_state", "Live line state (PLC_LIVE)", ["What is the current state of the line?"]),
    ("operating_hours", "Operating hours (DATABASE, specific day)", ["How many operating hours did machine 1 have on 19 June 2026?"]),
    ("forecast", "Production forecast (PREDICTION)", ["What production is expected within the next 24 hours?"]),
]


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def login():
    st, body, _ = post(f"{BASE}/api/v1/auth/login", {"username": USER, "password": PASSWORD}, timeout=30)
    if st != 200:
        sys.exit(f"login failed: HTTP {st} {body}")
    return body["accessToken"], time.time()


def ask(q, token):
    st, body, dt = post(f"{BASE}/api/v1/chat/ask", {"query": q, "role": "ROLE_SUPER_ADMIN", "lang": "en"}, token)
    return st, (body.get("answer") if isinstance(body, dict) else str(body)), dt


def summary(values):
    ms = [v * 1000 for v in values]
    return {"n": len(ms), "mean": round(statistics.mean(ms), 1), "sd": round(statistics.stdev(ms), 1),
            "median": round(statistics.median(ms), 1), "min": round(min(ms)), "max": round(max(ms))}


def main():
    os.makedirs(OUT, exist_ok=True)
    freeze = {p: sha(os.path.join(ROOT, p)) for p in
              ["AISummarizer/main.py", "AISummarizer/question_scope.py", "AISummarizer/period_rules.py", "AISummarizer/known_words.txt"]}
    token, t_login = login()
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    st, ans, dt = ask("Hello", token)
    warmup = {"request": "Hello", "http": st, "seconds": round(dt, 3), "response": ans}
    rows = []
    for rnd in range(ROUNDS):
        if time.time() - t_login > 600:
            token, t_login = login()
        for key, label, qs in CATEGORIES:
            q = qs[rnd % len(qs)]
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            st, ans, dt = ask(q, token)
            rows.append({"round": rnd + 1, "category": key, "request": q, "http": st, "seconds": round(dt, 3),
                         "time_utc": now, "response": ans})
            print(f"{rnd + 1:2d} {key:16s} {st} {dt * 1000:7.0f} ms", flush=True)
    finished = datetime.now(timezone.utc).isoformat(timespec="seconds")
    stats = {key: summary([r["seconds"] for r in rows if r["category"] == key]) for key, _, _ in CATEGORIES}
    stats["total"] = summary([r["seconds"] for r in rows])
    res = {"started_utc": started, "finished_utc": finished, "endpoint": "POST /api/v1/chat/ask", "language": "en",
           "rounds": ROUNDS, "order": "round-robin over the six categories", "freeze_sha256": freeze,
           "warmup": warmup, "rows": rows, "stats_ms": stats,
           "http_errors": sum(r["http"] != 200 for r in rows)}
    json.dump(res, open(os.path.join(OUT, "results.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    md = ["# End-to-end response time of `POST /api/v1/chat/ask` (Tables 9 and 10)", "",
          f"Run {started} - {finished} UTC, frozen code (SHA-256 in results.json -> freeze_sha256), English, "
          f"{ROUNDS} requests per category, sequential, round-robin order, client-side wall clock on the server machine. "
          f"One warm-up request (not counted): {warmup['seconds'] * 1000:.0f} ms. HTTP errors: {res['http_errors']}.", "",
          "## Measured values (ms)", "", "| Category | Example question | Measured values (ms) |", "|---|---|---|"]
    for key, label, qs in CATEGORIES:
        vals = ", ".join(f"{r['seconds'] * 1000:.0f}" for r in rows if r["category"] == key)
        md.append(f"| {label} | {' / '.join(qs)} | {vals} |")
    md += ["", "## Summary (ms)", "", "| Category | n | Mean | SD | Median | Min | Max |", "|---|---|---|---|---|---|---|"]
    for key, label, _ in CATEGORIES + [("total", "Total", None)]:
        s = stats[key]
        md.append(f"| {label} | {s['n']} | {s['mean']} | {s['sd']} | {s['median']} | {s['min']} | {s['max']} |")
    md += ["", "## Answers (first round)", ""]
    for r in rows[:len(CATEGORIES)]:
        md.append(f"- **{r['request']}** -> {r['response']!r}")
    open(os.path.join(OUT, "RESULTS.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    print(json.dumps(stats, indent=1))


if __name__ == "__main__":
    main()
