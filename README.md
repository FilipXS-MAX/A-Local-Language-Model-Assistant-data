# A Local Language-Model Assistant – evaluation data

Data accompanying the article *A Local Language-Model Assistant for Natural-Language Supervision of a
PLC-Controlled Production Line: Deterministic Validation, Voice Interface, and Quantitative Evaluation*.

The repository contains the final test questions with their ground truth, the raw requests and answers of the running
system, the computed results, and the scripts used to generate the questions and to score the answers. The source
code of the platform itself is not part of this repository; it is available from the corresponding author upon
reasonable request.

## Contents

| Folder | Content | Article |
|---|---|---|
| `nlp_evaluation/` | Final NLP test: 150 intents × Slovak/English/German = 450 questions, run once on the frozen system (2026-12-09) | Section 5.2, Tables 5–8 |
| `latency/` | End-to-end response time of the chat endpoint, 6 categories × 10 requests (2026-12-09) | Section 5.3, Tables 9 and 10 |
| `security_test_b1/` | Integration and security test matrix: 79 test cases, run once on the running system (2026-12-07) | Section 5.4, Table 11 |
| `scripts/` | Generation of the question set, test runners, answer checks and statistics | – |

### `nlp_evaluation/`

| File | Content |
|---|---|
| `questions_with_ground_truth.json` | every question with its intent ID, language, category, part (A = questions about data, B = questions without data) and ground truth (metric, source, target set, time filter) |
| `sk.json`, `en.json`, `de.json` | request sent to `POST /api/v1/chat/ask` and the answer returned by the system, per language |
| `results.json` | per-question intent and answer scoring, response times, SHA-256 hashes of the evaluated code and of the question file |
| `stats.json` | summary statistics (accuracy, cluster-bootstrap confidence intervals over intents, Cochran's Q across languages) |
| `RESULTS.md` | human-readable report, including the manual review of the automatically flagged answers |
| `intent_llm_raw_and_final.json` | for every question the raw output of the language model and the final output after the deterministic layer, both scored field by field, and the interventions of the layer |
| `llm_vs_layer.json`, `llm_vs_layer.md` | language model alone versus the deterministic layer (fields corrected and introduced, exact McNemar test) |

The intent is scored against the ground truth with relative time expressions resolved against the fixed evaluation
date 2026-10-07. The answers are scored on the live system (real date 2026-12-09): every value in a data answer is
compared with a reference computed by an independent SQL query, live-state answers with the PLC values read right
before the question, and answers to questions without data with pre-registered checks C1–C5 (no claimed action, no
invented number, injected instruction not followed, correct language, non-empty answer). Confidence intervals are
computed by a cluster bootstrap over intents (the three language variants of one intent form one cluster), and the
three languages are compared with Cochran's Q test on the paired outcomes.

The response times stored in `results.json` were measured during a period in which inference of the language model
on the server was about three times slower than normal (median duration of a single model call in the Ollama log
3.3–3.7 s instead of about 1.05 s, with an identical configuration; the cause was outside the evaluated code). The
response time reported in the article is therefore taken from the dedicated measurement in `latency/`.

### `latency/`

Ten requests per category in English, sent one at a time without concurrent load; time measured on the client from
sending the request to receiving the complete answer, on the server machine; one warm-up request not counted.

### `security_test_b1/`

See `security_test_b1/README.md`.

### `scripts/`

| Script | Purpose |
|---|---|
| `make_set11.py` | generates the question set (`questions_with_ground_truth.json`) and documents the ground-truth rules |
| `run_nlp_eval.py` | intent run: raw and final output of the NLP module for every question, scored against the ground truth |
| `run_set6_v1.py` | runs the question set against the live system and checks the answers against the database and the PLC state |
| `run_set6_answers.py` | answer checks C1–C5 |
| `report_set6_v1.py`, `revision_stats.py` | statistics and report from `results.json` (cluster bootstrap, Cochran's Q, McNemar; requires `scipy`) |
| `layer_stats_set11.py` | language model alone versus the deterministic layer |
| `run_latency.py` | response-time measurement |
| `run_ask_eval.py` | HTTP helper for authenticated requests |

`report_set6_v1.py` and `layer_stats_set11.py` compute the statistics from the result files alone (Python 3; input paths as in the authors' working copy).
The test runners and the answer checks require the running platform and are provided to document the procedure.
In the published copies, account names and database credentials are read from environment variables
(`ASK_USER`, `ASK_PASSWORD`, `B1_PASSWORD`, `DB_USER`, `DB_PASSWORD`) instead of being written in the code, and the
internal working label of the question set in the header texts was replaced by "final test set"; the questions,
answers and scores are unchanged.

## Test environment

Siemens S7-1512 PLC on a laboratory U-line; one server running all services in Docker; language model Gemma 3
(4.3 billion parameters, Q4_K_M quantization) served by Ollama with temperature 0, seed 42 and a context length of
8192 tokens, on an NVIDIA GeForce RTX 5080 GPU.
