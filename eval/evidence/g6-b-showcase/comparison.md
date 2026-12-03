# G6-B controlled benchmark comparison

Sources are the immutable G5 credential reference, five G6-A v2 persona runs and the G6-B persona runs recorded in [manifest.json](manifest.json). The G5 column is historical context. Its authentication differs from the direct comparison, and the recorded common environment and workload do not establish identical conditions.

Cells show the median of independent run summaries, minimum–maximum when the summaries differ, and sample count per run. Delta shows candidate minus G6-A in the units of the row, followed by percentage improvement relative to G6-A. The harness emits `null` for P95 at n < 5. A lower latency or resource cost and a higher throughput are favorable.

## Latency in milliseconds

| Metric | Summary | G5 reference | G6-A | G6-B | Delta | Interpretation |
|---|---|---:|---:|---:|---:|---|
| cold_app_import | p50 | 2,013.98 (n=1) | 1,934.72 [1,842.77–3,491.12] (n=1) | 1,829.35 [1,798.77–1,904.16] (n=1) | -105.3680 / +5.4% | Cold import, one sample per process |
| cold_app_import | p95 | null (n=1) | null (n=1) | null (n=1) | — | Cold import, one sample per process |
| fresh_alembic | p50 | 252.16 (n=3) | 251.33 [231.93–271.69] (n=3) | 232.73 [223.58–234.40] (n=3) | -18.6011 / +7.4% | Three fresh SQLite migrations |
| fresh_alembic | p95 | null (n=3) | null (n=3) | null (n=3) | — | Three fresh SQLite migrations |
| lifespan_plus_ready | p50 | 122.39 (n=3) | 62.97 [58.42–69.82] (n=3) | 56.75 [54.04–59.50] (n=3) | -6.2184 / +9.9% | Fresh app startup |
| lifespan_plus_ready | p95 | null (n=3) | null (n=3) | null (n=3) | — | Fresh app startup |
| persona_list | p50 | — | 1.78 [1.55–2.13] (n=2) | 1.86 [1.53–1.98] (n=2) | +0.0849 / -4.8% | Local persona discovery |
| persona_list | p95 | — | null (n=2) | null (n=2) | — | Local persona discovery |
| persona_session | p50 | — | 3.17 [2.66–3.48] (n=2) | 2.74 [2.56–3.07] (n=2) | -0.4303 / +13.6% | Local persona session issuance |
| persona_session | p95 | — | null (n=2) | null (n=2) | — | Local persona session issuance |
| hold_acquire | p50 | 2.72 (n=1) | 3.04 [2.87–4.11] (n=1) | 2.66 [2.44–2.89] (n=1) | -0.3724 / +12.3% |  |
| hold_acquire | p95 | null (n=1) | null (n=1) | null (n=1) | — |  |
| ready | p50 | 1.56 (n=20) | 1.77 [1.57–2.54] (n=20) | 1.54 [1.46–1.60] (n=20) | -0.2353 / +13.3% |  |
| ready | p95 | 1.95 (n=20) | 2.25 [1.93–2.94] (n=20) | 1.84 [1.70–2.05] (n=20) | -0.4180 / +18.5% |  |
| station | p50 | 2.69 (n=20) | 3.17 [2.69–4.30] (n=20) | 2.63 [2.44–2.66] (n=20) | -0.5391 / +17.0% |  |
| station | p95 | 3.56 (n=20) | 4.04 [3.58–5.52] (n=20) | 3.08 [2.85–3.41] (n=20) | -0.9590 / +23.8% |  |
| resident_session | p50 | 2.28 (n=20) | 2.78 [2.48–3.28] (n=20) | 2.37 [2.26–2.60] (n=20) | -0.4033 / +14.5% |  |
| resident_session | p95 | 3.15 (n=20) | 3.38 [3.00–3.86] (n=20) | 2.78 [2.55–2.96] (n=20) | -0.5960 / +17.6% |  |
| resident_notifications | p50 | 2.25 (n=20) | 2.41 [2.19–3.02] (n=20) | 2.27 [2.12–2.33] (n=20) | -0.1370 / +5.7% |  |
| resident_notifications | p95 | 2.72 (n=20) | 2.96 [2.74–3.82] (n=20) | 2.76 [2.47–3.06] (n=20) | -0.2025 / +6.8% |  |
| resident_profile | p50 | 2.17 (n=20) | 2.36 [2.26–2.50] (n=20) | 2.30 [2.27–2.32] (n=20) | -0.0615 / +2.6% |  |
| resident_profile | p95 | 2.92 (n=20) | 3.16 [2.79–3.72] (n=20) | 2.67 [2.63–2.86] (n=20) | -0.4888 / +15.5% |  |
| ws_authenticated_snapshot | p50 | 1.66 (n=5) | 2.04 [1.69–2.18] (n=5) | 1.82 [1.70–2.15] (n=5) | -0.2211 / +10.9% | Authenticated WS snapshot on fresh connection |
| ws_authenticated_snapshot | p95 | 2.01 (n=5) | 2.44 [1.87–2.69] (n=5) | 2.18 [1.95–2.31] (n=5) | -0.2585 / +10.6% | Authenticated WS snapshot on fresh connection |
| ws_broadcast_snapshot | p50 | 0.0467 (n=5) | 0.0824 [0.0482–0.0897] (n=5) | 0.0753 [0.0606–0.0859] (n=5) | -0.0071 / +8.6% | Delivery to one in-process subscriber |
| ws_broadcast_snapshot | p95 | 0.12 (n=5) | 0.11 [0.10–0.12] (n=5) | 0.11 [0.0776–0.15] (n=5) | -0.0038 / +3.4% | Delivery to one in-process subscriber |
| quote | p50 | 32.60 (n=8) | 33.29 [31.38–35.28] (n=8) | 32.77 [30.82–34.88] (n=8) | -0.5207 / +1.6% |  |
| quote | p95 | 35.71 (n=8) | 36.17 [32.42–37.32] (n=8) | 36.98 [32.34–41.06] (n=8) | +0.8046 / -2.2% |  |
| confirm | p50 | 106.23 (n=8) | 106.94 [99.56–112.71] (n=8) | 105.95 [99.20–110.26] (n=8) | -0.9985 / +0.9% |  |
| confirm | p95 | 116.57 (n=8) | 111.20 [101.61–117.63] (n=8) | 109.06 [106.80–122.43] (n=8) | -2.1403 / +1.9% |  |
| simulator_step_1min | p50 | 0.0303 (n=60) | 0.0329 [0.0323–0.0342] (n=60) | 0.0317 [0.0302–0.0325] (n=60) | -0.0012 / +3.6% |  |
| simulator_step_1min | p95 | 0.0425 (n=60) | 0.0522 [0.0429–0.0768] (n=60) | 0.0458 [0.0398–0.0667] (n=60) | -0.0064 / +12.3% |  |
| cancel | p50 | 45.06 (n=8) | 47.08 [42.94–48.48] (n=8) | 46.00 [43.02–47.99] (n=8) | -1.0741 / +2.3% |  |
| cancel | p95 | 46.97 (n=8) | 51.71 [48.37–54.01] (n=8) | 49.53 [44.52–53.51] (n=8) | -2.1840 / +4.2% |  |
| replan_book_cancel | p50 | 47.52 (n=16) | 51.15 [47.10–54.05] (n=16) | 49.92 [46.06–53.63] (n=16) | -1.2288 / +2.4% | Internal booking/cancel replan timer |
| replan_book_cancel | p95 | 68.13 (n=16) | 68.18 [61.25–73.24] (n=16) | 66.93 [63.26–74.27] (n=16) | -1.2461 / +1.8% | Internal booking/cancel replan timer |
| resident_chat_mock | p50 | 5.78 (n=5) | 4.70 [4.46–7.66] (n=5) | 5.20 [4.90–5.42] (n=5) | +0.5046 / -10.7% | Local mock provider |
| resident_chat_mock | p95 | 7.51 (n=5) | 5.36 [5.22–8.57] (n=5) | 6.23 [5.52–6.81] (n=5) | +0.8682 / -16.2% | Local mock provider |
| station_during_battle | p50 | 24.21 (n=41) | 27.33 [25.62–28.41] (n=40–43) | 21.25 [17.81–23.53] (n=25–27) | -6.0792 / +22.2% | Operator station reads concurrent with Battle |
| station_during_battle | p95 | 44.34 (n=41) | 60.51 [46.68–90.87] (n=40–43) | 45.15 [36.88–72.54] (n=25–27) | -15.3596 / +25.4% | Operator station reads concurrent with Battle |
| battle_wall | p50 | 4,598.39 (n=2) | 4,750.29 [4,510.85–4,996.78] (n=2) | 2,688.58 [2,659.03–2,885.60] (n=2) | -2,061.7095 / +43.4% | Two Battle responses after one warm-up |
| battle_wall | p95 | null (n=2) | null (n=2) | null (n=2) | — | Two Battle responses after one warm-up |

## Credential cross-check in milliseconds

| Metric | Summary | G5 reference | G6-A | G6-B | Delta | Interpretation |
|---|---|---:|---:|---:|---:|---|
| credential_login | p50 | 42.89 (n=2) | 53.22 (n=2) | 47.21 (n=2) | -6.0099 / +11.3% | Credential flow only |
| credential_login | p95 | null (n=2) | null (n=2) | null (n=2) | — | Credential flow only |
| station | p50 | 2.69 (n=20) | 2.78 (n=20) | 2.74 (n=20) | -0.0442 / +1.6% |  |
| station | p95 | 3.56 (n=20) | 3.65 (n=20) | 3.34 (n=20) | -0.3066 / +8.4% |  |
| station_during_battle | p50 | 24.21 (n=41) | 26.85 (n=39) | 20.95 (n=24) | -5.8990 / +22.0% | Operator station reads concurrent with Battle |
| station_during_battle | p95 | 44.34 (n=41) | 73.09 (n=39) | 49.66 (n=24) | -23.4301 / +32.1% | Operator station reads concurrent with Battle |
| battle_wall | p50 | 4,598.39 (n=2) | 4,452.40 (n=2) | 2,737.06 (n=2) | -1,715.3410 / +38.5% | Two Battle responses after one warm-up |
| battle_wall | p95 | null (n=2) | null (n=2) | null (n=2) | — | Two Battle responses after one warm-up |

## Resource metrics

| Metric | G5 reference | G6-A | G6-B | Delta |
|---|---:|---:|---:|---:|
| simulated_minutes_per_second | 22,513.07 (n=1) | 28,435.22 [21,347.82–31,705.74] (n=5) | 32,844.30 [29,634.21–33,859.45] (n=5) | +4,409.0761 / +15.5% |
| process_cpu_seconds | 18.16 (n=1) | 18.04 [17.64–19.01] (n=5) | 11.43 [11.37–11.84] (n=5) | -6.6102 / +36.6% |
| elapsed_seconds | 18.18 (n=1) | 19.02 [18.04–19.28] (n=5) | 12.44 [12.19–12.85] (n=5) | -6.5880 / +34.6% |
| peak_rss_kib_linux | 397,480.00 (n=1) | 364,140.00 [355,416.00–376,436.00] (n=5) | 364,824.00 [364,344.00–383,540.00] (n=5) | +684.0000 / -0.2% |

## SQL statements per request

| Metric | Summary | G5 reference | G6-A | G6-B | Delta | Interpretation |
|---|---|---:|---:|---:|---:|---|
| persona_list | p50 | — | 0.00 (n=2) | 0.00 (n=2) | +0.0000 | Local persona discovery |
| persona_list | p95 | — | null (n=2) | null (n=2) | — | Local persona discovery |
| persona_session | p50 | — | 1.00 (n=2) | 1.00 (n=2) | +0.0000 / -0.0% | Local persona session issuance |
| persona_session | p95 | — | null (n=2) | null (n=2) | — | Local persona session issuance |
| hold_acquire | p50 | 1.00 (n=1) | 1.00 (n=1) | 1.00 (n=1) | +0.0000 / +0.0% |  |
| hold_acquire | p95 | null (n=1) | null (n=1) | null (n=1) | — |  |
| ready | p50 | 1.00 (n=20) | 1.00 (n=20) | 1.00 (n=20) | +0.0000 / -0.0% |  |
| ready | p95 | 1.00 (n=20) | 1.00 (n=20) | 1.00 (n=20) | +0.0000 / +0.0% |  |
| station | p50 | 2.00 (n=20) | 2.00 (n=20) | 2.00 (n=20) | +0.0000 / -0.0% |  |
| station | p95 | 2.00 (n=20) | 2.00 (n=20) | 2.00 (n=20) | +0.0000 / +0.0% |  |
| resident_session | p50 | 2.00 (n=20) | 2.00 (n=20) | 2.00 (n=20) | +0.0000 / -0.0% |  |
| resident_session | p95 | 2.00 (n=20) | 2.00 (n=20) | 2.00 (n=20) | +0.0000 / +0.0% |  |
| resident_notifications | p50 | 2.00 (n=20) | 2.00 (n=20) | 2.00 (n=20) | +0.0000 / -0.0% |  |
| resident_notifications | p95 | 2.00 (n=20) | 2.00 (n=20) | 2.00 (n=20) | +0.0000 / +0.0% |  |
| resident_profile | p50 | 2.00 (n=20) | 2.00 (n=20) | 2.00 (n=20) | +0.0000 / -0.0% |  |
| resident_profile | p95 | 2.00 (n=20) | 2.00 (n=20) | 2.00 (n=20) | +0.0000 / +0.0% |  |
| quote | p50 | 3.00 (n=8) | 3.00 (n=8) | 3.00 (n=8) | +0.0000 / -0.0% |  |
| quote | p95 | 3.00 (n=8) | 3.00 (n=8) | 3.00 (n=8) | +0.0000 / +0.0% |  |
| confirm | p50 | 37.00 (n=8) | 37.00 (n=8) | 37.00 (n=8) | +0.0000 / -0.0% |  |
| confirm | p95 | 37.00 (n=8) | 37.00 (n=8) | 37.00 (n=8) | +0.0000 / +0.0% |  |
| cancel | p50 | 21.00 (n=8) | 21.00 (n=8) | 21.00 (n=8) | +0.0000 / -0.0% |  |
| cancel | p95 | 21.00 (n=8) | 21.00 (n=8) | 21.00 (n=8) | +0.0000 / +0.0% |  |
| resident_chat_mock | p50 | 1.00 (n=5) | 1.00 (n=5) | 1.00 (n=5) | +0.0000 / +0.0% | Local mock provider |
| resident_chat_mock | p95 | 1.00 (n=5) | 1.00 (n=5) | 1.00 (n=5) | +0.0000 / +0.0% | Local mock provider |
| station_during_battle | p50 | 2.00 (n=41) | 2.00 (n=40–43) | 2.00 (n=25–27) | +0.0000 / +0.0% | Operator station reads concurrent with Battle |
| station_during_battle | p95 | 2.00 (n=41) | 2.00 (n=40–43) | 2.00 (n=25–27) | +0.0000 / +0.0% | Operator station reads concurrent with Battle |
| battle_wall | p50 | 1.00 (n=2) | 1.00 (n=2) | 1.00 (n=2) | +0.0000 / -0.0% | Two Battle responses after one warm-up |
| battle_wall | p95 | null (n=2) | null (n=2) | null (n=2) | — | Two Battle responses after one warm-up |


## SQL cursor wall time per request in milliseconds

| Metric | Summary | G5 reference | G6-A | G6-B | Delta | Interpretation |
|---|---|---:|---:|---:|---:|---|
| persona_list | p50 | — | 0.00 (n=2) | 0.00 (n=2) | +0.0000 | Local persona discovery |
| persona_list | p95 | — | null (n=2) | null (n=2) | — | Local persona discovery |
| persona_session | p50 | — | 0.0535 [0.0352–0.0956] (n=2) | 0.0343 [0.0328–0.0374] (n=2) | -0.0192 / +35.9% | Local persona session issuance |
| persona_session | p95 | — | null (n=2) | null (n=2) | — | Local persona session issuance |
| hold_acquire | p50 | 0.0348 (n=1) | 0.0364 [0.0304–0.12] (n=1) | 0.0251 [0.0163–0.0321] (n=1) | -0.0113 / +31.0% |  |
| hold_acquire | p95 | null (n=1) | null (n=1) | null (n=1) | — |  |
| ready | p50 | 0.0120 (n=20) | 0.0147 [0.0115–0.0207] (n=20) | 0.0122 [0.0116–0.0128] (n=20) | -0.0025 / +17.0% |  |
| ready | p95 | 0.0187 (n=20) | 0.0222 [0.0190–0.0304] (n=20) | 0.0157 [0.0140–0.0175] (n=20) | -0.0065 / +29.3% |  |
| station | p50 | 0.0638 (n=20) | 0.0805 [0.0632–0.11] (n=20) | 0.0580 [0.0565–0.0595] (n=20) | -0.0225 / +28.0% |  |
| station | p95 | 0.0870 (n=20) | 0.11 [0.0874–0.24] (n=20) | 0.0888 [0.0805–0.0998] (n=20) | -0.0258 / +22.5% |  |
| resident_session | p50 | 0.0547 (n=20) | 0.0674 [0.0585–0.0847] (n=20) | 0.0556 [0.0532–0.0637] (n=20) | -0.0118 / +17.5% |  |
| resident_session | p95 | 0.0847 (n=20) | 0.0988 [0.0914–0.13] (n=20) | 0.0854 [0.0643–0.10] (n=20) | -0.0134 / +13.6% |  |
| resident_notifications | p50 | 0.0407 (n=20) | 0.0478 [0.0434–0.0588] (n=20) | 0.0411 [0.0391–0.0463] (n=20) | -0.0067 / +14.0% |  |
| resident_notifications | p95 | 0.0544 (n=20) | 0.0625 [0.0517–0.10] (n=20) | 0.0563 [0.0483–0.0709] (n=20) | -0.0062 / +9.9% |  |
| resident_profile | p50 | 0.0373 (n=20) | 0.0398 [0.0385–0.0494] (n=20) | 0.0390 [0.0386–0.0412] (n=20) | -0.0008 / +2.0% |  |
| resident_profile | p95 | 0.0572 (n=20) | 0.0751 [0.0621–0.0869] (n=20) | 0.0491 [0.0463–0.0580] (n=20) | -0.0260 / +34.6% |  |
| quote | p50 | 0.0990 (n=8) | 0.0890 [0.0847–0.13] (n=8) | 0.10 [0.0905–0.12] (n=8) | +0.0111 / -12.5% |  |
| quote | p95 | 0.16 (n=8) | 0.19 [0.12–0.25] (n=8) | 0.19 [0.14–0.24] (n=8) | +0.0028 / -1.5% |  |
| confirm | p50 | 1.37 (n=8) | 1.40 [1.33–1.52] (n=8) | 1.40 [1.34–1.47] (n=8) | -0.0011 / +0.1% |  |
| confirm | p95 | 1.52 (n=8) | 1.49 [1.42–1.76] (n=8) | 1.58 [1.52–1.74] (n=8) | +0.0914 / -6.1% |  |
| cancel | p50 | 0.76 (n=8) | 0.77 [0.74–0.90] (n=8) | 0.77 [0.72–0.82] (n=8) | -0.0041 / +0.5% |  |
| cancel | p95 | 0.82 (n=8) | 0.89 [0.82–1.10] (n=8) | 0.90 [0.80–1.09] (n=8) | +0.0059 / -0.7% |  |
| resident_chat_mock | p50 | 0.0359 (n=5) | 0.0371 [0.0222–0.0559] (n=5) | 0.0325 [0.0297–0.0388] (n=5) | -0.0046 / +12.4% | Local mock provider |
| resident_chat_mock | p95 | 0.0413 (n=5) | 0.0435 [0.0357–0.0739] (n=5) | 0.0367 [0.0353–0.0807] (n=5) | -0.0068 / +15.6% | Local mock provider |
| station_during_battle | p50 | 6.25 (n=41) | 6.58 [5.88–6.96] (n=40–43) | 4.56 [3.95–5.58] (n=25–27) | -2.0214 / +30.7% | Operator station reads concurrent with Battle |
| station_during_battle | p95 | 13.36 (n=41) | 12.98 [11.68–14.27] (n=40–43) | 12.01 [8.63–31.90] (n=25–27) | -0.9701 / +7.5% | Operator station reads concurrent with Battle |
| battle_wall | p50 | 0.0459 (n=2) | 0.18 [0.0337–0.40] (n=2) | 0.0533 [0.0408–0.48] (n=2) | -0.1305 / +71.0% | Two Battle responses after one warm-up |
| battle_wall | p95 | null (n=2) | null (n=2) | null (n=2) | — | Two Battle responses after one warm-up |

