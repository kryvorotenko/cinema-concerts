"""D2.2: Richardson extrapolation for the C01 midpoint integral."""

from dpc.api.app.numerics import partial, reference


def midpoint(n: int) -> float:
    return partial(0.0, 90.0 / n, 0, n, "midpoint")


def main() -> None:
    target = reference(0.0, 90.0)
    for n in (100, 200, 400):
        coarse = midpoint(n)
        fine = midpoint(2 * n)
        extrapolated = (4 * fine - coarse) / 3  # midpoint leading error is O(h^2)
        fine_error = abs(fine - target)
        extrapolated_error = abs(extrapolated - target)
        print(f"n={n} 2n={2*n} fine_error={fine_error:.12g} "
              f"richardson_error={extrapolated_error:.12g} improvement={fine_error/extrapolated_error:.3f}")
        assert extrapolated_error < fine_error


if __name__ == "__main__":
    main()
