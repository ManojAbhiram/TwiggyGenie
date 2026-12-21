"""Small, bounded loopback read check against the running local catalogue."""

import argparse
import asyncio
import math
import time
from urllib.parse import urlsplit

import httpx


async def run(base_url):
    parsed = urlsplit(base_url)
    if parsed.hostname not in ("localhost", "127.0.0.1") or parsed.scheme != "http":
        raise ValueError("Use a loopback HTTP origin.")
    async with httpx.AsyncClient(base_url=base_url, trust_env=False, timeout=20) as client:

        async def read():
            start = time.perf_counter()
            res = await client.get("/api/restaurants", params={"city": "Bengaluru", "query": "dosa"})
            res.raise_for_status()
            assert res.json()["restaurants"]
            return (time.perf_counter() - start) * 1000

        await read()
        for n in (1, 10, 100):
            elapsed = sorted(await asyncio.gather(*(read() for _ in range(n))))
            p95 = elapsed[math.ceil(n * 0.95) - 1]
            print(f"{n:3} simultaneous reads: {len(elapsed)} OK, p95 {p95:.1f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8077")
    asyncio.run(run(parser.parse_args().base_url))
