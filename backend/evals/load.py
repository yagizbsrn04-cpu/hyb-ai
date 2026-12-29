"""A small load test of the server itself: python -m evals.load http://127.0.0.1:8000 <session token> --users 20

The conversations go to whatever model is configured. Use the scripted provider to measure HYB AI alone.
"""
import argparse
import asyncio
import statistics
import time

import httpx


async def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("url")
    p.add_argument("token")
    p.add_argument("--users", type=int, default=20)
    p.add_argument("--rounds", type=int, default=5)
    a = p.parse_args()
    first, total, reads, errors = [], [], [], 0

    async with httpx.AsyncClient(base_url=f"{a.url}/api/v1", headers={"authorization": f"Bearer {a.token}"}, timeout=60, limits=httpx.Limits(max_connections=a.users)) as c:
        async def user() -> None:
            nonlocal errors
            for _ in range(a.rounds):
                t = time.perf_counter()
                await c.get("/conversations")
                reads.append(time.perf_counter() - t)
                conv = (await c.post("/conversations", json={})).json()
                t, seen = time.perf_counter(), None
                async with c.stream("POST", f"/conversations/{conv['id']}/messages", json={"content": "Load test message"}) as r:
                    async for line in r.aiter_lines():
                        if seen is None and '"delta"' in line:
                            seen = time.perf_counter() - t
                    if seen is None or r.status_code != 200:
                        errors += 1
                        continue
                first.append(seen)
                total.append(time.perf_counter() - t)
        t = time.perf_counter()
        await asyncio.gather(*(user() for _ in range(a.users)))
        wall = time.perf_counter() - t

    def show(name: str, v: list[float]) -> None:
        q = statistics.quantiles(v, n=20)
        print(f"{name:22} median {q[9] * 1000:6.0f} ms   95% {q[18] * 1000:6.0f} ms")
    print(f"{a.users} users at once, {len(total)} answers in {wall:.1f} s, {errors} errors")
    show("list conversations", reads)
    show("first word", first)
    show("whole answer", total)


asyncio.run(main())
