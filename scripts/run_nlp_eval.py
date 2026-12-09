"""
Offline evaluation of the NLP intent analysis (AISummarizer /analyze-intent).

For every question the LLM is called once; the raw JSON produced by the LLM
(before the deterministic layer) is captured by wrapping
main.validate_intent_item, and compared - together with the validated output -
against the hand-written ground truth in questions.json.

Run (Ollama with gemma3 must be reachable, e.g. OLLAMA_BASE_URL):
    python nlp_eval/run_nlp_eval.py [--repeats 1] [--limit N]

Nothing in AISummarizer is modified. Output: nlp_eval/results.json and
nlp_eval/results_summary.md
"""
import argparse
import asyncio
import copy
import json
import math
import os
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
NLP_DIR = os.path.join(os.path.dirname(HERE), "AISummarizer")
sys.path.insert(0, NLP_DIR)
os.chdir(NLP_DIR)  # relative MODEL_DIR etc.

import main as nlp  # noqa: E402

FIELDS = ["metric", "source", "target", "filter"]


def norm(item):
    t = item.get("target", [])
    t = sorted(t) if isinstance(t, list) else [t]
    f = item.get("filter")
    if f == "range":
        f = f"range:{item.get('from')}..{item.get('to')}"
    return {"metric": item.get("metric"), "source": item.get("source"), "target": t, "filter": f}


def norm_expected(item):
    return norm(item)


def align(pred, exp):
    """Pair predicted and expected items by metric; unmatched expected -> empty pred."""
    pred = [norm(p) for p in pred if isinstance(p, dict)]
    exp = [norm_expected(e) for e in exp]
    pairs, used = [], set()
    for e in sorted(exp, key=lambda x: str(x["metric"])):
        j = next((k for k, p in enumerate(pred) if k not in used and p["metric"] == e["metric"]), None)
        if j is None:
            j = next((k for k in range(len(pred)) if k not in used), None)
        if j is not None:
            used.add(j)
            pairs.append((pred[j], e))
        else:
            pairs.append(({}, e))
    extra = len(pred) - len(used)
    return pairs, extra


def score(pred, exp):
    pairs, extra = align(pred, exp)
    res = {}
    for fld in FIELDS:
        res[fld] = all(p.get(fld) == e[fld] for p, e in pairs) and extra == 0
    res["intent"] = all(res[f] for f in FIELDS)
    res["time_scored"] = any(e["filter"] != "none" for _, e in pairs)
    return res


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    a = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - a) / d, (c + a) / d)


def interventions(raw, final):
    """Which deterministic-layer corrections changed the raw LLM output."""
    c = Counter()
    for r, f in zip(raw, final):
        if r.get("metric") != f.get("metric"):
            c["metric_demoted_to_general_chat"] += 1
            continue
        if f.get("filter") == "unsupported" and r.get("filter") != "unsupported":
            c["filter_set_unsupported"] += 1
        if f.get("filter") == "future" and r.get("filter") != "future":
            c["filter_set_future"] += 1
        if f.get("filter") == "invalid_target" and r.get("filter") != "invalid_target":
            c["invalid_target_rejected"] += 1
            continue
        if r.get("target") != f.get("target"):
            c["target_filtered"] += 1
        if r.get("source") != f.get("source") and f.get("filter") not in ("unsupported", "future"):
            c["source_reset"] += 1
    return c


async def run_query(query):
    """Returns (raw LLM plan, final validated output, seconds).

    The raw plan is captured as early as possible: at normalize_intent_plan()
    (the first deterministic step) when it exists, otherwise at
    validate_intent_item(). Either way it is the unmodified LLM output."""
    captured = []
    orig_validate = nlp.validate_intent_item
    orig_norm = getattr(nlp, "normalize_intent_plan", None)

    def wrap_validate(item):
        if orig_norm is None:
            captured.append(copy.deepcopy(item))
        return orig_validate(item)

    def wrap_norm(plan, q):
        captured.extend(copy.deepcopy(plan))
        return orig_norm(plan, q)

    nlp.validate_intent_item = wrap_validate
    if orig_norm is not None:
        nlp.normalize_intent_plan = wrap_norm
    try:
        t0 = time.perf_counter()
        final = await nlp.analyze_intent(query=query)
        dt = time.perf_counter() - t0
    finally:
        nlp.validate_intent_item = orig_validate
        if orig_norm is not None:
            nlp.normalize_intent_plan = orig_norm
    return captured, final, dt


def fmt(k, n, ci=True):
    if n == 0:
        return "-"
    s = f"{100 * k / n:.1f}% ({k}/{n})"
    if ci:
        lo, hi = wilson(k, n)
        s += f" [{100 * lo:.0f}; {100 * hi:.0f}]"
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--questions", default="questions.json", help="question file in nlp_eval/")
    ap.add_argument("--tag", default="", help="suffix of the output files, e.g. heldout")
    args = ap.parse_args()

    suffix = f"_{args.tag}" if args.tag else ""
    data = json.load(open(os.path.join(HERE, args.questions), encoding="utf-8"))
    items = data["items"][: args.limit] if args.limit else data["items"]

    records = []
    for run in range(args.repeats):
        for i, it in enumerate(items, 1):
            raw, final, dt = asyncio.run(run_query(it["query"]))
            parse_fail = bool(final) and isinstance(final[0], dict) and "error" in final[0]
            raw_s = score(raw, it["expected"]) if not parse_fail else None
            fin_s = score([] if parse_fail else final, it["expected"])
            if raw_s is None:
                raw_s = fin_s
            rec = {"run": run, "id": it["id"], "lang": it["lang"], "category": it["category"],
                   "query": it["query"], "expected": it["expected"], "raw": raw, "final": final,
                   "raw_score": raw_s, "final_score": fin_s, "parse_fail": parse_fail,
                   "interventions": dict(interventions(raw, final if not parse_fail else [])),
                   "seconds": round(dt, 2)}
            records.append(rec)
            print(f"[{run + 1}/{args.repeats}] {i}/{len(items)} {it['id']} "
                  f"raw={'OK' if raw_s['intent'] else 'ERR'} final={'OK' if fin_s['intent'] else 'ERR'}")

    json.dump({"created": datetime.now().isoformat(timespec="seconds"), "repeats": args.repeats,
               "records": records}, open(os.path.join(HERE, f"results{suffix}.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    summary(records, args.repeats, suffix)


def summary(records, repeats, suffix=""):
    ci = repeats == 1
    langs = ["sk", "en", "de"]
    out = [f"# NLP evaluation results ({datetime.now():%Y-%m-%d %H:%M}, repeats={repeats})", ""]
    if not ci:
        out += ["_Repeated runs of the same question are not independent, so no CI is reported._", ""]

    def block(title, which):
        out.append(f"## {title}")
        out.append("")
        out.append("| Metric | SK | EN | DE | Total |")
        out.append("|---|---|---|---|---|")
        for key, label in [("intent", "Intent accuracy (all 4 fields)"), ("metric", "Metric accuracy"),
                           ("source", "Source accuracy"), ("target", "Target / entity accuracy"),
                           ("filter", "Time-filter correctness*")]:
            cells = []
            for grp in langs + [None]:
                rs = [r for r in records if grp is None or r["lang"] == grp]
                if key == "filter":
                    rs = [r for r in rs if r[which]["time_scored"]]
                k = sum(r[which][key] for r in rs)
                cells.append(fmt(k, len(rs), ci))
            out.append(f"| {label} | " + " | ".join(cells) + " |")
        out.append("")

    block("Before deterministic layer (raw LLM output)", "raw_score")
    block("After deterministic layer (final output)", "final_score")
    out.append("*time filter: only questions whose expected filter is not `none`.")
    out.append("")

    out.append("## Error rate before / after")
    out.append("")
    out.append("| Group | n | Error before | Error after | Corrected | Introduced |")
    out.append("|---|---|---|---|---|---|")
    groups = [("All", lambda r: True)] + [(l.upper(), (lambda l: lambda r: r["lang"] == l)(l)) for l in langs] + \
             [("Adversarial (adv_*)", lambda r: r["category"].startswith("adv_")),
              ("Regular (non-adv)", lambda r: not r["category"].startswith("adv_"))]
    for name, pred in groups:
        rs = [r for r in records if pred(r)]
        n = len(rs)
        eb = sum(not r["raw_score"]["intent"] for r in rs)
        ea = sum(not r["final_score"]["intent"] for r in rs)
        corr = sum((not r["raw_score"]["intent"]) and r["final_score"]["intent"] for r in rs)
        intr = sum(r["raw_score"]["intent"] and not r["final_score"]["intent"] for r in rs)
        out.append(f"| {name} | {n} | {fmt(eb, n, False)} | {fmt(ea, n, False)} | {corr} | {intr} |")
    out.append("")

    out.append("## Deterministic-layer interventions")
    out.append("")
    tot = Counter()
    for r in records:
        tot.update(r["interventions"])
    n = len(records)
    out.append("| Intervention | Count | Share of questions |")
    out.append("|---|---|---|")
    for k, v in sorted(tot.items(), key=lambda kv: -kv[1]):
        out.append(f"| {k} | {v} | {100 * v / n:.1f}% |")
    if not tot:
        out.append("| (none) | 0 | 0.0% |")
    out.append("")
    pf = sum(r["parse_fail"] for r in records)
    out.append(f"JSON parse failures: {pf}/{n}. Mean intent-analysis latency: "
               f"{statistics.mean(r['seconds'] for r in records):.2f} s.")
    out.append("")

    out.append("## Per-category intent accuracy (final)")
    out.append("")
    out.append("| Category | n | Final | Raw |")
    out.append("|---|---|---|---|")
    by = defaultdict(list)
    for r in records:
        by[r["category"]].append(r)
    for cat, rs in by.items():
        out.append(f"| {cat} | {len(rs)} | {fmt(sum(r['final_score']['intent'] for r in rs), len(rs), False)} "
                   f"| {fmt(sum(r['raw_score']['intent'] for r in rs), len(rs), False)} |")
    out.append("")

    out.append("## Remaining errors (final output)")
    out.append("")
    out.append("| ID | Query | Expected | Got |")
    out.append("|---|---|---|---|")
    for r in records:
        if not r["final_score"]["intent"]:
            exp = json.dumps([norm(e) for e in r["expected"]], ensure_ascii=False)
            got = json.dumps([norm(e) for e in r["final"] if isinstance(e, dict)], ensure_ascii=False)
            out.append(f"| {r['id']} | {r['query']} | `{exp}` | `{got}` |")
    out.append("")
    open(os.path.join(HERE, f"results_summary{suffix}.md"), "w", encoding="utf-8").write("\n".join(out))
    print("\n".join(out))


if __name__ == "__main__":
    main()
