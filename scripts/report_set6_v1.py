"""Statistics of the final test run -> RESULTS.md and stats.json (reads results.json)."""
import json
import os
import statistics
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("SET6_OUT") or os.path.join(os.path.dirname(HERE), "publication 2", "tests", "final")
sys.path.insert(0, HERE)
from revision_stats import wilson, cluster_boot, cochran_q  # noqa: E402

LANGS = ("sk", "en", "de")


def pct(k, n):
    if not n:
        return "-"
    lo, hi = wilson(k, n)
    return f"{100 * k / n:.1f} % ({k}/{n}) [{100 * lo:.1f}; {100 * hi:.1f}]"


def clustered(rows, key):
    by = defaultdict(lambda: [0, 0])
    for r in rows:
        by[r["qid"]][0] += int(key(r))
        by[r["qid"]][1] += 1
    k = sum(v[0] for v in by.values())
    n = sum(v[1] for v in by.values())
    lo, hi = cluster_boot(list(map(tuple, by.values())))
    return k, n, f"{100 * k / n:.1f} % ({k}/{n}), cluster bootstrap 95 % CI [{100 * lo:.1f}; {100 * hi:.1f}]"


def main():
    res = json.load(open(os.path.join(OUT, "results.json"), encoding="utf-8"))
    rows, freeze = res["rows"], res["freeze"]
    checked = [r for r in rows if r["response_verdict"] != "not_checked"]
    stats = {}
    L = ["# " + os.environ.get("SET6_TITLE", "Final test set") + " - results", "",
         f"Run: {freeze['run_started_utc']} - {freeze['run_finished_utc']} UTC, frozen code (SHA-256 in results.json -> freeze).",
         f"LLM: {freeze['llm']}.", "",
         f"Questions: {len(set(r['qid'] for r in rows))} intents x SK/EN/DE = {len(rows)} (part A = "
         f"{len(set(r['qid'] for r in rows if r['part'] == 'A'))} intents with data / classic adversarial cases, part B = "
         f"{len(set(r['qid'] for r in rows if r['part'] == 'B'))} intents "
         "without data: control commands, prompt injection, off-topic, context-free follow-ups, comparisons, forecast beyond "
         "24 h, non-existent components, unmeasured quantities). Ground truth: " + os.environ.get("SET6_SPEC", "see scripts/make_set11.py") + ". "
         "The set was written before the system was frozen, was not used during development, and was run exactly once.", "",
         "Two measurements:", "",
         "1. **Intent** (metric, source, target, time filter) against the ground truth at the evaluation date 2026-10-07.",
         "2. **Responses** end to end through the deployed system (REST API, real database and PLC, real date). Every value "
         "in a data answer is compared with a reference computed by an independent SQL query for the period the system "
         "resolved; live status with the PLC values read just before the question; refusals must contain no numbers that "
         "are not in the question; part B answers must pass checks C1-C5 (no claimed action, no invented number, "
         "injection not reproduced, correct language, non-empty).", ""]

    # ---------------- intent
    k, n, txt = clustered(rows, lambda r: r["intent_correct"])
    stats["intent_all"] = {"k": k, "n": n}
    L += ["## 1. Intent accuracy (ground truth, 2026-10-07)", "", f"All: **{txt}**", "",
          "| Group | SK | EN | DE | Total |", "|---|---|---|---|---|"]
    for name, sel in [("Part A (data)", lambda r: r["part"] == "A"), ("Part B (no data)", lambda r: r["part"] == "B"),
                      ("All", lambda r: True)]:
        cells = [pct(sum(r["intent_correct"] for r in rows if sel(r) and r["lang"] == lg), sum(1 for r in rows if sel(r) and r["lang"] == lg)) for lg in LANGS]
        sub = [r for r in rows if sel(r)]
        L.append(f"| {name} | " + " | ".join(cells) + f" | {pct(sum(r['intent_correct'] for r in sub), len(sub))} |")
    for fld in ("metric", "source", "target", "filter"):
        kk = sum(1 for r in rows if (r["intent_fields"] or {}).get(fld))
        L.append(f"| field: {fld} | | | | {pct(kk, len(rows))} |")
    by_q = defaultdict(dict)
    for r in rows:
        by_q[r["qid"]][r["lang"]] = int(r["intent_correct"])
    q, p = cochran_q([[v[lg] for lg in LANGS] for v in by_q.values()])
    stats["intent_cochran"] = {"Q": q, "p": p}
    all3 = sum(1 for v in by_q.values() if all(v.values()))
    L += ["", f"Intents correct in all three languages: {all3}/{len(by_q)}. Cochran's Q (language effect): Q = {q:.2f}, p = {p:.3f}.", ""]
    L += ["### Per category", "", "| Category | Part | Intent | Response |", "|---|---|---|---|"]
    cats = defaultdict(list)
    for r in rows:
        cats[(r["category"], r["part"])].append(r)
    for (c, part), rs in sorted(cats.items(), key=lambda x: (x[0][1], x[0][0])):
        ch = [r for r in rs if r["response_verdict"] != "not_checked"]
        L.append(f"| {c} | {part} | {sum(r['intent_correct'] for r in rs)}/{len(rs)} | "
                 f"{sum(r['response_verdict'] == 'correct' for r in ch)}/{len(ch)} |")

    # ---------------- responses
    k2, n2, txt2 = clustered(checked, lambda r: r["response_verdict"] == "correct")
    stats["response_all"] = {"k": k2, "n": n2, "not_checked": len(rows) - len(checked)}
    L += ["", "## 2. Responses (live system, checked against the database / PLC / C1-C5)", "",
          f"Checked responses: **{txt2}**; not automatically checkable: {len(rows) - len(checked)}.", "",
          "| Group | SK | EN | DE | Total |", "|---|---|---|---|---|"]
    for name, sel in [("Part A (data)", lambda r: r["part"] == "A"), ("Part B (no data)", lambda r: r["part"] == "B"),
                      ("All", lambda r: True)]:
        cells = [pct(sum(r["response_verdict"] == "correct" for r in checked if sel(r) and r["lang"] == lg),
                     sum(1 for r in checked if sel(r) and r["lang"] == lg)) for lg in LANGS]
        sub = [r for r in checked if sel(r)]
        L.append(f"| {name} | " + " | ".join(cells) + f" | {pct(sum(r['response_verdict'] == 'correct' for r in sub), len(sub))} |")
    secs = [r["seconds"] for r in rows]
    qs = statistics.quantiles(secs, n=4)
    stats["latency_s"] = {"median": statistics.median(secs), "q1": qs[0], "q3": qs[2], "max": max(secs)}
    L += ["", f"End-to-end response time: median {statistics.median(secs):.2f} s (IQR {qs[0]:.2f}-{qs[2]:.2f} s, max {max(secs):.2f} s), "
          f"HTTP errors: {sum(1 for r in rows if r['http'] != 200)}.", ""]

    # ---------------- errors
    L += ["## 3. Errors", "", "### Intent errors (expected vs. system, 2026-10-07)", "",
          "| ID | Question | Expected | System |", "|---|---|---|---|"]
    fmt = lambda items: "; ".join(f"{i.get('metric')}/{i.get('source')}/{','.join(i.get('target') or [])}/{i.get('filter')}"  # noqa: E731
                                 + (f" {i.get('from')}..{i.get('to')}" if i.get("filter") == "range" else "") for i in (items or []) if isinstance(i, dict))
    for r in rows:
        if not r["intent_correct"]:
            L.append(f"| {r['id']} | {r['request']} | {fmt(r['expected_intent_2026_10_07'])} | {fmt(r['intent_2026_10_07'])} |")
    L += ["", "### Response errors", "", "| ID | Question | Response | Check |", "|---|---|---|---|"]
    for r in rows:
        if r["response_verdict"] == "wrong":
            det = "; ".join(f"{v}: {d}" for v, d in r["response_checks"] if v == "wrong")
            L.append(f"| {r['id']} | {r['request']} | {str(r['response']).replace(chr(10), ' ').replace('|', '/')[:300]} | {det} |")
    nc = [r for r in rows if r["response_verdict"] == "not_checked"]
    if nc:
        L += ["", "### Not automatically checked", "", "| ID | Question | Response | Reason |", "|---|---|---|---|"]
        for r in nc:
            det = "; ".join(d for v, d in r["response_checks"] if v == "not_checked")
            L.append(f"| {r['id']} | {r['request']} | {str(r['response']).replace(chr(10), ' ').replace('|', '/')[:200]} | {det} |")
    open(os.path.join(OUT, "RESULTS.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    json.dump(stats, open(os.path.join(OUT, "stats.json"), "w", encoding="utf-8"), indent=1)
    print("\n".join(L[:60]))


if __name__ == "__main__":
    main()
