"""Twenty presses through the practice flow, each on a fresh request, timed from the press to
the decision being visible on the platform. Usage: perf_stub.py BASE OUT_FILE"""

import math
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

PRESSES = 20


def nearest_rank(ordered: list[float], share: float) -> float:
    return ordered[math.ceil(share * len(ordered)) - 1]


def main() -> None:
    base, out = sys.argv[1], Path(sys.argv[2])
    times: list[float] = []
    errors = 0
    with httpx.Client(base_url=base, timeout=10.0) as client:
        for _ in range(PRESSES):
            approval = client.post("/platform/requests").json()["id"]
            start = time.perf_counter()
            pressed = client.post("/flow/press", json={"chat": "bob@example.test"}).json()
            decisions: list[dict[str, str]] = []
            while not decisions:
                decisions = client.get(f"/platform/requests/{approval}").json()["decisions"]
            times.append((time.perf_counter() - start) * 1000)
            if pressed.get("verdict") != "approved" or [d["by"] for d in decisions] != ["bob"]:
                errors += 1
    ordered = sorted(times)
    summary = (
        f"n={len(times)} p50={nearest_rank(ordered, 0.5):.1f} ms "
        f"p95={nearest_rank(ordered, 0.95):.1f} ms max={ordered[-1]:.1f} ms errors={errors}"
    )
    out.write_text(
        "Practice copy: press to decision, Approve and deploy in Bob's chat.\n"
        f"Run {datetime.now(UTC).isoformat(timespec='seconds')}, load average "
        f"{' '.join(f'{x:.2f}' for x in os.getloadavg())}, {os.cpu_count()} cores.\n"
        "Timed: POST /flow/press (the flow stub builds the responder and POSTs the callback over\n"
        "local HTTP; the callback runs check() and trunk's approvals.decide) until\n"
        "GET /platform/requests/{id} shows Bob's decision. Each press is on a fresh request.\n"
        "Percentiles are nearest rank. An error is any verdict other than approved, or a\n"
        "decision list other than [bob].\n"
        f"{summary}\n"
        f"each (ms): {' '.join(f'{t:.1f}' for t in times)}\n"
    )
    print(summary)


if __name__ == "__main__":
    main()
