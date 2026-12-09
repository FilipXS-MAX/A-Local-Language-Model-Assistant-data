"""
End-to-end evaluation of the chatbot through POST /api/v1/chat/ask.

Logs in, warms the model up, then sends the questions from questions.json
(SK/EN/DE) and stores the answer, the HTTP status and the response time.
Only reads - nothing is written to the PLC.

Usage (stack must be running; defaults match docker-compose.yml):
    python nlp_eval/run_ask_eval.py                 # factual subset (10 intents x 3 languages)
    python nlp_eval/run_ask_eval.py --all           # all 90 questions
    python nlp_eval/run_ask_eval.py --repeats 3     # repeat for latency statistics

Output: nlp_eval/ask_results.json and nlp_eval/ask_results.md (table for the
manual factual check: reference value from the DB vs. chatbot answer).
"""
import argparse
import json
import os
import statistics
import time
import urllib.error
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))


def post(url, body, token=None, timeout=300):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8")), time.perf_counter() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:500], time.perf_counter() - t0
    except Exception as e:  # timeout, connection refused ...
        return 0, f"{type(e).__name__}: {e}", time.perf_counter() - t0


def main():
    ap = argparse.ArgumentParser()
    # 127.0.0.1 instead of localhost: Windows tries IPv6 (::1) first and every new
    # connection then waits ~21 s for a timeout, which would distort the latency
    ap.add_argument("--base", default="http://127.0.0.1:8080")
    ap.add_argument("--user", default=os.environ.get("ASK_USER"))
    ap.add_argument("--password", default=os.environ.get("ASK_PASSWORD"))
    ap.add_argument("--role", default="ROLE_SUPER_ADMIN")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--questions", default="questions.json", help="question file in nlp_eval/")
    ap.add_argument("--tag", default="", help="suffix of the output files, e.g. heldout")
    args = ap.parse_args()

    suffix = f"_{args.tag}" if args.tag else ""
    data = json.load(open(os.path.join(HERE, args.questions), encoding="utf-8"))
    items = data["items"] if args.all else [i for i in data["items"] if i["qid"] in data.get("factual_subset", [])]
    if args.limit:
        items = items[: args.limit]

    st, body, dt = post(f"{args.base}/api/v1/auth/login", {"username": args.user, "password": args.password}, timeout=30)
    if st != 200:
        raise SystemExit(f"Login failed: HTTP {st} {body}")
    token = body["accessToken"]
    print(f"Logged in as {args.user} ({dt:.2f} s)")

    # warm-up: the first request loads gemma3 into GPU memory (can take ~30-60 s)
    st, body, dt = post(f"{args.base}/api/v1/chat/ask", {"query": "Hello", "role": args.role, "lang": "en"}, token)
    print(f"Warm-up: HTTP {st} in {dt:.1f} s")

    records = []
    for run in range(args.repeats):
        for n, it in enumerate(items, 1):
            st, body, dt = post(f"{args.base}/api/v1/chat/ask",
                                {"query": it["query"], "role": args.role, "lang": it["lang"]}, token)
            answer = body.get("answer") if isinstance(body, dict) else body
            records.append({"run": run, "id": it["id"], "qid": it["qid"], "lang": it["lang"],
                            "category": it["category"], "query": it["query"], "http": st,
                            "answer": answer, "seconds": round(dt, 2)})
            print(f"[{run + 1}/{args.repeats}] {n}/{len(items)} {it['id']} HTTP {st} {dt:.1f} s")

    json.dump({"created": datetime.now().isoformat(timespec="seconds"), "base": args.base,
               "user": args.user, "records": records},
              open(os.path.join(HERE, f"ask_results{suffix}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    ok = [r for r in records if r["http"] == 200]
    out = [f"# Chatbot end-to-end run ({datetime.now():%Y-%m-%d %H:%M})", "",
           f"Requests: {len(records)}, HTTP 200: {len(ok)}, failed: {len(records) - len(ok)}"]
    if ok:
        s = [r["seconds"] for r in ok]
        out.append(f"Latency [s]: mean {statistics.mean(s):.2f}, median {statistics.median(s):.2f}, "
                   f"min {min(s):.2f}, max {max(s):.2f}"
                   + (f", sd {statistics.stdev(s):.2f}" if len(s) > 1 else ""))
    out += ["", "| ID | Question | Chatbot answer | Reference value (DB) | Number OK | Unit OK | Entity OK |",
            "|---|---|---|---|---|---|---|"]
    for r in records:
        a = str(r["answer"]).replace("\n", " ").replace("|", "/")
        out.append(f"| {r['id']} | {r['query']} | {a} |  |  |  |  |")
    open(os.path.join(HERE, f"ask_results{suffix}.md"), "w", encoding="utf-8").write("\n".join(out) + "\n")
    print("\n".join(out[:4]))


if __name__ == "__main__":
    main()
