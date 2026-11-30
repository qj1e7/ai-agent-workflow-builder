Stress test: steps 1x, 2x, 4x, 6x, 8x, 12x, 60 s each, then 15 s cooldown and 60 s recovery at 1x.

| Step | Target req/s | Sent req/s | Failed | list_runs p95 (limit) | get_run p95 (limit) | run_events p95 (limit) | list_approvals p95 (limit) | portal_static p95 (limit) | start_run p95 (limit) | Within limits |
|---|---|---|---|---|---|---|---|---|---|---|
| x1 | 55.2 | 55.2 | 0% | 25.9 ms (250) | 23.4 ms (100) | 29.2 ms (100) | 14.8 ms (100) | 1.6 ms (100) | 50.5 ms (500) | yes |
| x2 | 110.2 | 110.2 | 0% | 27.8 ms (250) | 24.7 ms (100) | 30.4 ms (100) | 13.8 ms (100) | 1.5 ms (100) | 47 ms (500) | yes |
| x4 | 220.2 | 220 | 0% | 536.7 ms (250) | 524.1 ms (100) | 318 ms (100) | 492.7 ms (100) | 1.5 ms (100) | 1250.4 ms (500) | no: list_runs p95 536.7 ms over 250 ms; get_run p95 524.1 ms over 100 ms; run_events p95 318 ms over 100 ms; list_approvals p95 492.7 ms over 100 ms; start_run p95 1250.4 ms over 500 ms |
| x6 | 330.2 | 262 | 0% | 11738.3 ms (250) | 11697.3 ms (100) | 6152.9 ms (100) | 11697 ms (100) | 1.4 ms (100) | 51048.3 ms (500) | no: list_runs p95 11738.3 ms over 250 ms; list_runs sent 32.82 of 60 a second; get_run p95 11697.3 ms over 100 ms; get_run sent 32.9 of 60 a second; run_events p95 6152.9 ms over 100 ms; run_events sent 51.6 of 60 a second; list_approvals p95 11697 ms over 100 ms; list_approvals sent 24.53 of 30 a second; start_run p95 51048.3 ms over 500 ms |
| x8 | 440.2 | 286.1 | 0% | 12389.5 ms (250) | 12332.3 ms (100) | 6395.5 ms (100) | 12283.3 ms (100) | 1.2 ms (100) | 52807.4 ms (500) | no: list_runs p95 12389.5 ms over 250 ms; list_runs sent 25.2 of 80 a second; get_run p95 12332.3 ms over 100 ms; get_run sent 25.28 of 80 a second; run_events p95 6395.5 ms over 100 ms; run_events sent 50.08 of 80 a second; list_approvals p95 12283.3 ms over 100 ms; list_approvals sent 25.42 of 40 a second; start_run p95 52807.4 ms over 500 ms |
| x12 | 660.2 | 358.9 | 0% | 13117.6 ms (250) | 13088.4 ms (100) | 6825.9 ms (100) | 13039.8 ms (100) | 1 ms (100) | 54516.5 ms (500) | no: list_runs p95 13117.6 ms over 250 ms; list_runs sent 23.73 of 120 a second; get_run p95 13088.4 ms over 100 ms; get_run sent 23.8 of 120 a second; run_events p95 6825.9 ms over 100 ms; run_events sent 47.27 of 120 a second; list_approvals p95 13039.8 ms over 100 ms; list_approvals sent 23.93 of 60 a second; start_run p95 54516.5 ms over 500 ms |
| cooldown | 55.2 | 55.2 | 0% | 7130.7 ms (250) | 7102.3 ms (100) | 4434.6 ms (100) | 6990.5 ms (100) | 1.4 ms (100) | 4366.4 ms (500) | no: list_runs p95 7130.7 ms over 250 ms; get_run p95 7102.3 ms over 100 ms; run_events p95 4434.6 ms over 100 ms; list_approvals p95 6990.5 ms over 100 ms; start_run p95 4366.4 ms over 500 ms |
| recovery | 55.2 | 55.1 | 0% | 43.1 ms (250) | 33.2 ms (100) | 39.4 ms (100) | 15.1 ms (100) | 1.4 ms (100) | 59.5 ms (500) | yes |

Last step within limits: x2. First step past them: x4.
Recovery at 1x: PASS, every path back within its p95 and failed limits.
Dropped iterations over the whole test: 33819.
