"""D2.5: parallel C01 arrival-minute histogram with local dictionaries."""

import math
import random
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from dpc.api.app.numerics import rate, split


def arrivals(count: int, seed: int) -> list[float]:
    rng = random.Random(seed)
    peak = rate(30.0)
    values = []
    while len(values) < count:
        minute = rng.uniform(0.0, 90.0)
        if rng.random() * peak <= rate(minute):
            values.append(minute)
    return values


def local_histogram(values: list[float]) -> dict[int, int]:
    return dict(Counter(math.floor(value) for value in values))


def main() -> None:
    values = arrivals(50_000, seed=2026)
    expected = local_histogram(values)
    for workers in (1, 2, 4):
        bounds = split(len(values), workers)
        with ProcessPoolExecutor(max_workers=workers, mp_context=get_context("spawn")) as pool:
            parts = list(pool.map(local_histogram, (values[lo:hi] for lo, hi in bounds)))
        merged: Counter[int] = Counter()
        for part in parts:
            merged.update(part)
        assert dict(merged) == expected
        assert sum(merged.values()) == len(values)
        print(f"workers={workers} events={len(values)} minutes={len(merged)} exact_match=True")


if __name__ == "__main__":
    main()
