"""Print a head-to-head scoreboard. Stdlib only."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from wedge.match import line, play  # noqa: E402

SCENARIOS = (
    dict(seed=11, skin="services", ticks=120, dev=0),
    dict(seed=11, skin="services", ticks=120, dev=200),
    dict(seed=11, skin="services", ticks=120, dev=350),
    dict(seed=11, skin="goods", ticks=120, dev=0),
    dict(seed=11, skin="goods", ticks=120, dev=150),
    dict(seed=11, skin="goods", ticks=120, dev=50, known_scopes=(100, 100)),
    dict(seed=11, skin="goods", ticks=120, dev=0, known_scopes=(160,) * 8),
)


def main() -> None:
    for spec in SCENARIOS:
        print(line(play(**spec)))


if __name__ == "__main__":
    main()
