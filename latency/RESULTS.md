# End-to-end response time of `POST /api/v1/chat/ask` (Tables 9 and 10)

Run 2026-12-09T18:47:50+00:00 - 2026-12-09T18:49:40+00:00 UTC, frozen code (SHA-256 in results.json -> freeze_sha256), English, 10 requests per category, sequential, round-robin order, client-side wall clock on the server machine. One warm-up request (not counted): 1542 ms. HTTP errors: 0.

## Measured values (ms)

| Category | Example question | Measured values (ms) |
|---|---|---|
| Conversational (NONE) | How are you? | 1509, 1494, 1496, 1484, 1515, 1504, 1514, 1500, 1505, 1513 |
| Pieces produced (DATABASE, specific day / today) | How many pieces were produced on 19 June 2026? / How many pieces were produced today? | 1687, 1406, 1686, 1405, 1674, 1384, 1667, 1435, 1690, 1385 |
| Alarms (DATABASE, specific date) | What alarms were triggered on 1 October 2026? | 1118, 1125, 1114, 1080, 1109, 1090, 1130, 1094, 1087, 1086 |
| Live line state (PLC_LIVE) | What is the current state of the line? | 1101, 1068, 1085, 1080, 1074, 1073, 1084, 1099, 1074, 1130 |
| Operating hours (DATABASE, specific day) | How many operating hours did machine 1 have on 19 June 2026? | 1741, 1749, 1718, 1738, 1728, 1744, 1739, 1756, 1747, 1766 |
| Production forecast (PREDICTION) | What production is expected within the next 24 hours? | 3832, 3874, 3869, 3896, 3878, 3827, 3851, 3874, 3813, 3817 |

## Summary (ms)

| Category | n | Mean | SD | Median | Min | Max |
|---|---|---|---|---|---|---|
| Conversational (NONE) | 10 | 1503.4 | 10.0 | 1504.5 | 1484 | 1515 |
| Pieces produced (DATABASE, specific day / today) | 10 | 1541.9 | 147.2 | 1551.0 | 1384 | 1690 |
| Alarms (DATABASE, specific date) | 10 | 1103.3 | 18.0 | 1101.5 | 1080 | 1130 |
| Live line state (PLC_LIVE) | 10 | 1086.8 | 18.7 | 1082.0 | 1068 | 1130 |
| Operating hours (DATABASE, specific day) | 10 | 1742.6 | 13.5 | 1742.5 | 1718 | 1766 |
| Production forecast (PREDICTION) | 10 | 3853.1 | 29.1 | 3860.0 | 3813 | 3896 |
| Total | 60 | 1805.2 | 955.6 | 1504.5 | 1068 | 3896 |

## Answers (first round)

- **How are you?** -> 'I am functioning optimally and ready to assist you with information regarding the production line. How may I help you today?'
- **How many pieces were produced on 19 June 2026?** -> 'Here’s a summary of the production data for 19 June 2026:\n\n- On 19 June 2026, <b>4099</b> pieces were produced.'
- **What alarms were triggered on 1 October 2026?** -> 'Alarms:\n- 2026-10-01 21:51:12 – belt 1: Fault on Line 1\n- 2026-10-01 04:37:34 – belt 3: Fault on Line 3'
- **What is the current state of the line?** -> 'Current line state:\n- belt 1: stopped\n- belt 2: stopped\n- belt 3: stopped\n- belt 4: stopped\n- machine 1: stopped\n- machine 2: stopped\nActive alarms: <b>0</b>.\nStatus: no records found.'
- **How many operating hours did machine 1 have on 19 June 2026?** -> 'Here’s the summary of machine 1’s operating hours on 19 June 2026:\n\n- Machine 1 had <b>18h 7m 55s</b> of motor time on 19 June 2026.'
- **What production is expected within the next 24 hours?** -> '<b>Prediction, not measured data:</b> a machine-learning model (gbm) trained on historical hourly production estimates approximately <b>787</b> pieces for the next 24 hours. This is an estimate with a mean error of ±4.59 pcs per hour; actual production may differ.'
