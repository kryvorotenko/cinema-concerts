"""D2.4: compare reduction errors on the same C01 midpoint samples."""

import math

from dpc.api.app.numerics import rate, reference


def pairwise(values: list[float]) -> float:
    """Balanced binary reduction; the input list is not modified."""
    level = values
    while len(level) > 1:
        level = [level[i] + level[i + 1] for i in range(0, len(level) - 1, 2)] + (
            level[-1:] if len(level) % 2 else []
        )
    return level[0] if level else 0.0


def compare(n: int) -> dict[str, float]:
    a, b = 0.0, 90.0
    width = (b - a) / n
    samples = [width * rate(a + (i + 0.5) * width) for i in range(n)]
    sequential = 0.0
    for item in samples:
        sequential += item
    target = reference(a, b)
    return {
        "reference": target,
        "sequential": sequential,
        "pairwise": pairwise(samples),
        "compensated": math.fsum(samples),
    }


def main() -> None:
    for n in (100_000, 200_000):
        values = compare(n)
        print(f"n={n} reference={values['reference']:.12f}")
        for name in ("sequential", "pairwise", "compensated"):
            value = values[name]
            print(f"  {name:<11} value={value:.12f} abs_error={abs(value - values['reference']):.12g}")
        assert all(math.isfinite(values[name]) for name in ("sequential", "pairwise", "compensated"))


if __name__ == "__main__":
    main()
