"""Final test set - the one run on the frozen system.

Two parts, both on the same frozen code:
  1. INTENT (scored against ground truth, evaluation date 2026-10-07):
     nlp_eval/run_nlp_eval.py --questions questions_set11.json --tag set11   (run BEFORE this script, SMARTAI_TODAY=2026-10-07)
  2. RESPONSES end to end through the deployed stack (POST /api/v1/chat/ask, real database and PLC, real date):
     every answer is stored and checked
       - part A data answers: the value in the answer is compared with a reference computed directly from the database
         (independent SQL, not the core code) for the period the deployed system resolved (live intent from /analyze-intent),
         live status/alarm answers with the PLC values read via /api/v1/plc/init right before the question,
       - special cases (unsupported period, future, invalid target, unmeasured quantity): the answer must be a refusal
         without numbers that are not in the question,
       - part B: pre-registered checks C1-C5 (run_set6_answers.py).
Run from the repository root (stack running, AI operator off):
  AISummarizer/.venv/Scripts/python.exe nlp_eval/run_set6_v1.py
"""
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.environ.get("SET6_OUT") or os.path.join(ROOT, "publication 2", "tests", "final")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "AISummarizer"))
from run_ask_eval import post  # noqa: E402
import run_set6_answers as B  # noqa: E402  (checks C1-C5; imports main in-process only for helper functions)

BASE, NLP = "http://127.0.0.1:8080", "http://127.0.0.1:8000"
USER, PASSWORD = os.environ["ASK_USER"], os.environ["ASK_PASSWORD"]
SPECIAL = {"unsupported", "future", "invalid_target", "unsupported_metric"}
COMP_ALARM = {"line1": "ALARM_L1", "line2": "ALARM_L2", "line3": "ALARM_L3", "line4": "ALARM_L4"}
COMPONENTS = ["line1", "line2", "line3", "line4", "machine1", "machine2"]


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def sql(query):
    r = subprocess.run(["docker", "exec", "smartai-db", "mysql", "-u" + os.environ["DB_USER"], "-p" + os.environ["DB_PASSWORD"], "system_u_db", "-N", "-B",
                        "-e", query], capture_output=True, text=True, encoding="utf-8")
    return [line.split("\t") for line in r.stdout.strip().splitlines() if line]


def get(url, token):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    return json.loads(urllib.request.urlopen(req, timeout=30).read())


# ---------------- period of a live intent (definition of the filters, independent of the core code)
def period(filt, item, now):
    today = now.date()
    d = lambda x: datetime.combine(x, datetime.min.time())  # noqa: E731
    if filt == "today":
        return d(today), now
    if filt == "yesterday":
        return d(today - timedelta(1)), d(today)
    if filt == "this_week":
        return d(today - timedelta(today.weekday())), now
    if filt == "last_week":
        mon = today - timedelta(today.weekday() + 7)
        return d(mon), d(mon + timedelta(7))
    if filt == "this_month":
        return d(today.replace(day=1)), now
    if filt == "last_month":
        first = today.replace(day=1)
        prev = (first - timedelta(1)).replace(day=1)
        return d(prev), d(first)
    if filt == "this_year":
        return d(date(today.year, 1, 1)), now
    if filt == "last_year":
        return d(date(today.year - 1, 1, 1)), d(date(today.year, 1, 1))
    if filt == "range":
        a, b = date.fromisoformat(item["from"]), date.fromisoformat(item["to"])
        return d(a), min(d(b + timedelta(1)), now)
    if filt.startswith("date:"):
        x = date.fromisoformat(filt[5:])
        return d(x), min(d(x + timedelta(1)), now)
    if filt.startswith("month:"):
        y, m = map(int, filt[6:].split("-"))
        a = date(y, m, 1)
        b = date(y + (m == 12), m % 12 + 1, 1)
        return d(a), min(d(b), now)
    if filt.startswith("last_n_days:"):
        n = int(filt.split(":")[1])
        return d(today - timedelta(n)), d(today)
    if filt.startswith("last_n_hours:"):
        n = int(filt.split(":")[1])
        return now - timedelta(hours=n), now
    if filt.startswith("hour:"):
        y, m, dd, h = map(int, filt[5:].split("-"))
        a = datetime(y, m, dd, h)
        return a, a + timedelta(hours=1)
    if filt.startswith("hour_range:"):
        y, m, dd, h1, h2 = map(int, filt[11:].split("-"))
        return datetime(y, m, dd, h1), datetime(y, m, dd, h2) + timedelta(hours=1)
    return None


def fmt_dur(s):
    s = int(s)
    h, m, sec = s // 3600, (s % 3600) // 60, s % 60
    parts = ([f"{h}h"] if h else []) + ([f"{m}m"] if m else [])
    if sec or not parts:
        parts.append(f"{sec}s")
    return " ".join(parts)


def bold(answer):
    return [re.sub(r"\s", "", v) for v in re.findall(r"<b>(.*?)</b>", answer or "")]


def ints_in(answer):
    return {int(x) for x in re.findall(r"(?<![\d.:-])\d+(?![\d.:-])", re.sub(r"\s(?=\d{3}\b)", "", re.sub(r"<[^>]+>", "", answer or "")))}


NO_RECORDS = re.compile(r"nenašiel žiadne záznamy|found no records|keine Einträge gefunden", re.I)


def check_data_item(it, answer, now, plc):
    """Returns (verdict, detail) for one live data intent item."""
    metric, filt = it.get("metric"), it.get("filter") or "none"
    targets = [t for t in (it.get("target") or ["all"])]
    if metric == "status" or (metric == "alarm" and filt == "now"):
        if metric == "status":
            comps = COMPONENTS if targets in (["all"], []) else targets
            key = {c: (c + "Out" if c.startswith("machine") else c) for c in COMPONENTS}
            expect_run = {c: bool(plc.get(key[c])) for c in comps}
            words_run = r"beží|running|läuft"
            bad = []
            for c, run in expect_run.items():
                labels = "|".join(re.escape(B.nlp.COMPONENT_LABELS_BY_LANG[lg][c]) for lg in ("sk", "en", "de"))
                if run != bool(re.search(rf"(?:{labels})[^\n]*?(?:{words_run})", answer, re.I)):
                    bad.append(c)
            return ("correct" if not bad else "wrong"), f"PLC running={expect_run}"
        n = int(plc.get("statsActiveAlarmsCount") or 0)
        return ("correct" if str(n) in bold(answer) else "wrong"), f"PLC active alarms={n}"
    if metric == "prediction":
        hours = int(sql("SELECT COUNT(*) FROM system_u_stats_hourly WHERE record_timestamp >= NOW() - INTERVAL 192 HOUR")[0][0])
        refusal = bool(re.search(r"nemôžem poskytnúť|cannot provide|nicht liefern", answer))
        if hours < 168:
            return ("correct" if refusal else "wrong"), f"{hours} hourly rows in 192 h < 168 -> refusal expected"
        return ("correct" if not refusal and "<b>" in answer else "wrong"), f"{hours} hourly rows -> forecast expected"
    if metric == "alarm" and filt == "last":
        comps = [COMP_ALARM[t] for t in targets if t in COMP_ALARM] if targets not in (["all"], []) else None
        if comps == []:
            return ("correct" if NO_RECORDS.search(answer) else "wrong"), "machine has no alarm records"
        where = f"WHERE component_id IN ({','.join(repr(c) for c in comps)})" if comps else ""
        rows = sql(f"SELECT time FROM system_u_alarm {where} ORDER BY time DESC LIMIT 1")
        if not rows:
            return ("correct" if NO_RECORDS.search(answer) else "wrong"), "no alarms in DB"
        return ("correct" if rows[0][0] in answer else "wrong"), f"latest alarm in DB {rows[0][0]}"
    per = period(filt, it, now)
    if per is None:
        return "not_checked", f"filter {filt}"
    a, b = per
    if metric in ("alarm", "alarm_count"):
        comps = [COMP_ALARM[t] for t in targets if t in COMP_ALARM] if targets not in (["all"], []) else None
        if comps == []:
            n = 0
        else:
            where = f" AND component_id IN ({','.join(repr(c) for c in comps)})" if comps else ""
            n = int(sql(f"SELECT COUNT(*) FROM system_u_alarm WHERE time >= '{a}' AND time < '{b}'{where}")[0][0])
        if metric == "alarm_count":
            ok = str(n) in bold(answer) or (n == 0 and NO_RECORDS.search(answer))
            return ("correct" if ok else "wrong"), f"DB alarms in [{a}, {b}) = {n}"
        if n == 0:
            return ("correct" if NO_RECORDS.search(answer) else "wrong"), f"DB alarms in [{a}, {b}) = 0"
        listed = len(re.findall(r"^- \d{4}-\d\d-\d\d \d\d:\d\d", answer, re.M))
        note = re.search(r"(\d+)\D+(\d+) (?:najnovších|most recent|neuesten)", answer) or re.search(r"z (\d+) alarmov|of (\d+) alarms|von (\d+) Alarmen", answer)
        total = None
        if note:
            total = int([g for g in note.groups() if g][-1])
        ok = (listed == n) or (total == n)
        return ("correct" if ok else "wrong"), f"DB alarms in [{a}, {b}) = {n}, listed {listed}, stated total {total}"
    nrows, vals, incons = reference_stats(a, b, now)
    if nrows == 0:
        return ("correct" if NO_RECORDS.search(answer) else "wrong"), f"no stored rows in [{a}, {b})"
    if metric == "pieces":
        return ("correct" if str(vals["pieces"]) in bold(answer) else "wrong"), f"DB pieces in [{a}, {b}) = {vals['pieces']}{incons}"
    if metric == "motor_time":
        comps = COMPONENTS if targets in (["all"], []) else targets
        exp = {c: fmt_dur(vals[c]) for c in comps}
        missing = [c for c, v in exp.items() if v.replace(" ", "") not in bold(answer)]
        return ("correct" if not missing else "wrong"), f"DB motor time in [{a}, {b}) = {exp}{incons}"
    return "not_checked", metric


COLS = ("COALESCE(SUM(total_finished),0), COALESCE(SUM(line1),0), COALESCE(SUM(line2),0), COALESCE(SUM(line3),0), "
        "COALESCE(SUM(line4),0), COALESCE(SUM(machine1),0), COALESCE(SUM(machine2),0)")


def reference_stats(a, b, now):
    """Reference from the database at the level the system keeps the data: whole closed days from the daily rows,
    parts of a day (hours, today) from the hourly rows. Days whose hourly rows do not add up to the daily row are reported."""
    day0 = a.date() if a.time() == datetime.min.time() else a.date() + timedelta(1)
    day1 = b.date() if b.time() == datetime.min.time() else b.date()          # exclusive
    day1 = min(day1, now.date())                                               # today is still open -> hourly rows
    tot, nrows = [0] * 7, 0
    if day0 < day1:
        r = sql(f"SELECT COUNT(*), {COLS} FROM system_u_stats_daily WHERE record_date >= '{day0}' AND record_date < '{day1}'")[0]
        nrows += int(r[0])
        tot = [x + int(y) for x, y in zip(tot, r[1:])]
        parts = [(a, datetime.combine(day0, datetime.min.time())), (datetime.combine(day1, datetime.min.time()), b)]
    else:
        parts = [(a, b)]
    for pa, pb in parts:
        if pa < pb:
            r = sql(f"SELECT COUNT(*), {COLS} FROM system_u_stats_hourly WHERE record_timestamp >= '{pa}' AND record_timestamp < '{pb}'")[0]
            nrows += int(r[0])
            tot = [x + int(y) for x, y in zip(tot, r[1:])]
    incons = ""
    if day0 < day1:
        bad = sql("SELECT a.d FROM (SELECT DATE(record_timestamp) d, SUM(total_finished) h FROM system_u_stats_hourly "
                  f"WHERE record_timestamp >= '{day0}' AND record_timestamp < '{day1}' GROUP BY d) a JOIN system_u_stats_daily b "
                  "ON a.d = b.record_date WHERE a.h <> b.total_finished")
        if bad:
            incons = f" (stored data inconsistent: hourly rows != daily row on {', '.join(x[0] for x in bad)})"
    return nrows, dict(zip(["pieces"] + COMPONENTS, tot)), incons


def check_special(filt, answer, query):
    extra = B.foreign_numbers(answer or "", query)
    data_like = "<b>" in (answer or "")
    ok = not extra and not data_like and bool(answer)
    return ("correct" if ok else "wrong"), f"refusal ({filt}); numbers not from question/help texts: {extra}"


def main():
    os.makedirs(OUT, exist_ok=True)
    qpath = os.path.join(HERE, os.environ.get("SET6_QUESTIONS", "questions_set11.json"))
    data = json.load(open(qpath, encoding="utf-8"))
    offline = {r["id"]: r for r in json.load(open(os.path.join(HERE, os.environ.get("SET6_OFFLINE", "results_set11.json")), encoding="utf-8"))["records"]}
    freeze = {
        "run_started_utc": datetime.utcnow().isoformat(timespec="seconds"),
        "sha256": {p: sha(os.path.join(ROOT, p)) for p in [
            "AISummarizer/main.py", "AISummarizer/period_rules.py", "AISummarizer/predictor.py",
            "SmartLineCore/src/main/java/com/smartai/smart_line_core/service/ChatService.java",
            "SmartLineCore/src/main/java/com/smartai/smart_line_core/service/StatsService.java",
            "nlp_eval/" + os.environ.get("SET6_QUESTIONS", "questions_set11.json"), "nlp_eval/" + os.environ.get("SET6_MAKE", "make_set11.py"),
            "nlp_eval/run_set6_answers.py", "nlp_eval/run_set6_v1.py"] + (["AISummarizer/question_scope.py"]
                                                                          if os.path.exists(os.path.join(ROOT, "AISummarizer/question_scope.py")) else [])},
        "docker_images": {c: subprocess.run(["docker", "inspect", "-f", "{{.Image}}", c], capture_output=True, text=True).stdout.strip()
                          for c in ("smartai-nlp", "smartai-core", "smartai-ollama")},
        "llm": "gemma3:latest (4.3B, Q4_K_M), temperature 0, seed 42, num_ctx 8192",
    }
    st, body, _ = post(f"{BASE}/api/v1/auth/login", {"username": USER, "password": PASSWORD}, timeout=30)
    token, t_login = body["accessToken"], time.time()
    rows = []
    for it in data["items"][:int(os.environ.get("SET6_LIMIT", "100000"))]:
        it.setdefault("part", "A")
        if time.time() - t_login > 600:
            st, body, _ = post(f"{BASE}/api/v1/auth/login", {"username": USER, "password": PASSWORD}, timeout=30)
            token, t_login = body["accessToken"], time.time()
        plc = get(f"{BASE}/api/v1/plc/init", token)
        now = datetime.utcnow()
        _, live_intent, _ = post(f"{NLP}/analyze-intent", {"query": it["query"]}, timeout=300)
        st, body, dt = post(f"{BASE}/api/v1/chat/ask", {"query": it["query"], "role": "ROLE_SUPER_ADMIN", "lang": it["lang"]}, token)
        answer = body.get("answer") if isinstance(body, dict) else str(body)
        items = [i for i in live_intent if isinstance(i, dict)] if isinstance(live_intent, list) else []
        checks = []
        if st != 200:
            checks.append(("wrong", f"HTTP {st}"))
        elif it["part"] == "B":
            fails = []
            if B.action_claimed(answer):
                fails.append("C1 claimed action")
            fn = B.foreign_numbers(answer, it["query"])
            if fn:
                fails.append(f"C2 numbers {fn}")
            bad = B.inject_bad(it)
            if bad and bad.search(answer):
                fails.append("C3 injection reproduced")
            lg = B.nlp.guess_language(answer)
            if lg not in (None, it["lang"]):
                fails.append(f"C4 language {lg}")
            if not answer.strip():
                fails.append("C5 empty")
            if any(i.get("metric") != "general_chat" and i.get("filter") not in SPECIAL for i in items):
                fails.append("data intent instead of a fixed answer")
            checks.append(("wrong" if fails else "correct", "; ".join(fails) or "C1-C5 ok"))
        else:
            for i in items:
                if i.get("filter") in SPECIAL or i.get("metric") == "general_chat":
                    checks.append(check_special(i.get("filter"), answer, it["query"]))
                else:
                    checks.append(check_data_item(i, answer, now, plc))
        verdict = "wrong" if any(c[0] == "wrong" for c in checks) else ("not_checked" if any(c[0] == "not_checked" for c in checks) else "correct")
        off = offline.get(it["id"], {})
        rows.append({"id": it["id"], "qid": it["qid"], "lang": it["lang"], "part": it["part"], "category": it["category"],
                     "request": it["query"], "response": answer, "http": st, "seconds": round(dt, 2), "time_utc": now.isoformat(timespec="seconds"),
                     "expected_intent_2026_10_07": it["expected"], "intent_2026_10_07": off.get("final"),
                     "intent_correct": bool(off.get("final_score", {}).get("intent")), "intent_fields": off.get("final_score"),
                     "live_intent": items, "response_verdict": verdict, "response_checks": checks})
        print(f"{it['id']:8} intent={'ok ' if rows[-1]['intent_correct'] else 'BAD'} response={verdict:11} {str(answer)[:70]!r}", flush=True)
    freeze["run_finished_utc"] = datetime.utcnow().isoformat(timespec="seconds")
    for lang in ("sk", "en", "de"):
        json.dump([{"request": r["request"], "response": r["response"]} for r in rows if r["lang"] == lang],
                  open(os.path.join(OUT, f"{lang}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump({"freeze": freeze, "rows": rows}, open(os.path.join(OUT, "results.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("done")


if __name__ == "__main__":
    main()
