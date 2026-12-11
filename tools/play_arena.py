"""Print World head-to-heads. Stdlib only."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from wedge.arena import line, play_world  # noqa: E402

PAIRS = (
    ("heuristic", "grok-v1"),
    ("heuristic", "grok-v2"),
    ("heuristic-cash", "grok-v2"),
)
SPECS = (
    dict(seed=11, skin="goods", ticks=120, dev=0),
    dict(seed=7, skin="goods", ticks=120, dev=0),
    dict(seed=11, skin="goods", ticks=120, dev=150),
    dict(seed=11, skin="services", ticks=120, dev=0),
    dict(seed=11, skin="services", ticks=120, dev=200),
    dict(seed=11, skin="services", ticks=120, dev=0, extensions=True),
)


def main() -> None:
    for spec in SPECS:
        for seats in PAIRS:
            print(line(play_world(seats=seats, **spec)))


if __name__ == "__main__":
    main()
