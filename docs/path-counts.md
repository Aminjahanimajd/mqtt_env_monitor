# Confirmation deadlines under failure

Each row covers 120 issued readings across five blocks of 24. Totals cover 840 per channel. Per-block range is the minimum and maximum number confirmed within 500 ms in a block, out of 24 per condition or 168 overall. These are counts, not confidence intervals. Extra arrivals include repeated successful writes before deduplication. No network byte counts were collected.

## Two Pi 4 boards, two broker paths

| Fault | Channel | Stored | Confirmed | Within 500 ms | Per-block range | Extra arrivals |
|---|---|---:|---:|---:|---:|---:|
| baseline | persistent | 120 | 120 | 120 | 24–24 | 0 |
| baseline | durable | 120 | 120 | 120 | 24–24 | 0 |
| baseline | dual | 120 | 120 | 120 | 24–24 | 0 |
| receiver | persistent | 120 | 120 | 38 | 7–9 | 0 |
| receiver | durable | 120 | 120 | 35 | 7–7 | 1 |
| receiver | dual | 120 | 120 | 37 | 7–9 | 23 |
| broker | persistent | 36 | 36 | 34 | 6–7 | 0 |
| broker | durable | 120 | 120 | 35 | 7–7 | 0 |
| broker | dual | 120 | 120 | 120 | 24–24 | 1 |
| publisher | persistent | 120 | 120 | 120 | 24–24 | 0 |
| publisher | durable | 120 | 120 | 120 | 24–24 | 0 |
| publisher | dual | 120 | 120 | 120 | 24–24 | 0 |
| link | persistent | 120 | 120 | 34 | 6–7 | 1 |
| link | durable | 120 | 118 | 34 | 6–7 | 1 |
| link | dual | 120 | 120 | 117 | 22–24 | 22 |
| lock | persistent | 100 | 100 | 60 | 11–14 | 0 |
| lock | durable | 120 | 120 | 64 | 11–14 | 0 |
| lock | dual | 120 | 120 | 57 | 10–13 | 99 |
| cpu | persistent | 120 | 120 | 119 | 23–24 | 0 |
| cpu | durable | 120 | 120 | 112 | 16–24 | 0 |
| cpu | dual | 120 | 120 | 115 | 19–24 | 13 |
| All | persistent | 736 | 736 | 525 | 104–106 | 1 |
| All | durable | 840 | 838 | 520 | 98–106 | 2 |
| All | dual | 840 | 840 | 686 | 134–140 | 158 |

## One Pi 4, local sockets and two recorder processes

| Fault | Channel | Stored | Confirmed | Within 500 ms | Per-block range | Extra arrivals |
|---|---|---:|---:|---:|---:|---:|
| baseline | durable | 120 | 120 | 120 | 24–24 | 0 |
| baseline | dual | 120 | 120 | 120 | 24–24 | 0 |
| baseline | split | 120 | 120 | 120 | 24–24 | 0 |
| receiver | durable | 120 | 120 | 34 | 6–7 | 0 |
| receiver | dual | 120 | 120 | 34 | 6–7 | 12 |
| receiver | split | 120 | 120 | 120 | 24–24 | 0 |
| broker | durable | 120 | 120 | 38 | 7–8 | 0 |
| broker | dual | 120 | 120 | 120 | 24–24 | 0 |
| broker | split | 120 | 120 | 120 | 24–24 | 4 |
| publisher | durable | 120 | 120 | 120 | 24–24 | 0 |
| publisher | dual | 120 | 120 | 120 | 24–24 | 0 |
| publisher | split | 120 | 120 | 120 | 24–24 | 0 |
| link | durable | 120 | 120 | 35 | 6–8 | 4 |
| link | dual | 120 | 120 | 120 | 24–24 | 17 |
| link | split | 120 | 120 | 119 | 23–24 | 1 |
| lock | durable | 120 | 120 | 64 | 10–15 | 0 |
| lock | dual | 120 | 120 | 63 | 11–14 | 64 |
| lock | split | 120 | 120 | 120 | 24–24 | 5 |
| cpu | durable | 120 | 120 | 120 | 24–24 | 0 |
| cpu | dual | 120 | 120 | 120 | 24–24 | 0 |
| cpu | split | 120 | 120 | 120 | 24–24 | 0 |
| All | durable | 840 | 840 | 531 | 104–109 | 4 |
| All | dual | 840 | 840 | 697 | 137–141 | 93 |
| All | split | 840 | 840 | 839 | 167–168 | 10 |

## Distributed split trial, two Pi 4 boards with both recorders on the receiving board

| Fault | Channel | Stored | Confirmed | Within 500 ms | Per-block range | Extra arrivals |
|---|---|---:|---:|---:|---:|---:|
| baseline | durable | 120 | 120 | 120 | 24–24 | 0 |
| baseline | dual | 120 | 120 | 120 | 24–24 | 0 |
| baseline | split | 120 | 120 | 120 | 24–24 | 0 |
| receiver | durable | 120 | 120 | 28 | 4–7 | 2 |
| receiver | dual | 120 | 120 | 33 | 4–8 | 28 |
| receiver | split | 120 | 120 | 114 | 19–24 | 10 |
| broker | durable | 120 | 120 | 32 | 6–7 | 0 |
| broker | dual | 120 | 120 | 118 | 23–24 | 6 |
| broker | split | 120 | 120 | 120 | 24–24 | 6 |
| publisher | durable | 120 | 120 | 120 | 24–24 | 0 |
| publisher | dual | 120 | 120 | 120 | 24–24 | 0 |
| publisher | split | 120 | 120 | 120 | 24–24 | 0 |
| link | durable | 120 | 120 | 34 | 6–7 | 1 |
| link | dual | 120 | 120 | 120 | 24–24 | 18 |
| link | split | 120 | 120 | 120 | 24–24 | 2 |
| lock | durable | 120 | 120 | 68 | 13–14 | 0 |
| lock | dual | 120 | 120 | 61 | 10–15 | 54 |
| lock | split | 120 | 120 | 120 | 24–24 | 2 |
| cpu | durable | 120 | 120 | 119 | 23–24 | 0 |
| cpu | dual | 120 | 120 | 120 | 24–24 | 6 |
| cpu | split | 120 | 120 | 120 | 24–24 | 6 |
| All | durable | 840 | 840 | 521 | 102–106 | 3 |
| All | dual | 840 | 840 | 692 | 134–142 | 112 |
| All | split | 840 | 840 | 834 | 163–168 | 26 |

Compare channels within a table. The separate runs used different network paths and resource contention. Read the [experiment design](path-study.md) before interpreting the results.
