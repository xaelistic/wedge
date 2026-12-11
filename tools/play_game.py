"""Play one seat in the shared world. Stdlib only.

You take jobs from the same offer stream as a policy seat (heuristic,
heuristic-cash, grok-v1, grok-v2) or the mistral seat (Mistral Large 4
prices the jobs through the vibe CLI). Both seats see the same
estimates-only observation; settlement truth (honest, scam, ghost)
stays hidden. When both accept, the higher cash takes the job, then the
higher quote, then the seat with fewer jobs taken. Your quote does not
change what a job pays - it only breaks cash ties.

Usage:
  python tools/play_game.py                     # interactive setup
  python tools/play_game.py 7 goods heuristic
  python tools/play_game.py r services grok-v2 120 200 --ext
"""
import pathlib
import random
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from wedge.agents.human import HumanAgent, QuitGame  # noqa: E402
from wedge.arena import FACTORIES, line, play_world  # noqa: E402
from wedge.skins import GRACE, RETAINER_INFLOW, SKIN_PARAMS  # noqa: E402

HUMAN = "you"
OPPONENTS = tuple(FACTORIES) + ("mistral",)


def opponent_spec(opp: str):
    """A seat spec for play_world: a name for the built-ins, a live agent
    tuple for the mistral seat (LLM pricing via the vibe CLI)."""
    if opp == "mistral":
        from mistral_seat import NAME, make_seat
        return (NAME, make_seat())
    return opp


def _seed_of(text):
    if text.lower() in ("r", "random"):
        return random.randrange(1, 9999)
    return int(text)


def _yn(text):
    if text.lower() in ("y", "yes", "on", "1", "true"):
        return True
    if text.lower() in ("n", "no", "off", "0", "false"):
        return False
    raise ValueError


def _ask(label, default, convert):
    while True:
        raw = input(f"{label} [{default}]: ").strip()
        if not raw:
            return default
        try:
            return convert(raw)
        except ValueError:
            print(f"  {raw!r} is not valid")


def setup(argv):
    ext = "--ext" in argv
    argv = [a for a in argv if a != "--ext"]
    if argv:
        seed = _seed_of(argv[0])
        skin = argv[1] if len(argv) > 1 else "goods"
        opp = argv[2] if len(argv) > 2 else "heuristic"
        ticks = int(argv[3]) if len(argv) > 3 else 120
        dev = float(argv[4]) if len(argv) > 4 else 0.0
    else:
        print("Wedge - you take one seat against a policy.")
        seed = _ask("seed (r for random)", 7, _seed_of)
        skin = _ask("skin (goods|services|formalities|brokerage)", "goods", str)
        opp = _ask("opponent (heuristic|heuristic-cash|grok-v1|grok-v2|mistral)", "heuristic", str)
        ticks = _ask("ticks", 120, int)
        dev = _ask("starting-cash hole", 0.0, float)
        ext = _yn(_ask("extensions on (repair/care jobs)? y/n", "n", str))
    if skin not in SKIN_PARAMS:
        raise SystemExit(f"unknown skin: {skin!r}")
    if opp not in OPPONENTS:
        raise SystemExit(f"unknown opponent: {opp!r}")
    if ticks < 1:
        raise SystemExit("ticks must be at least 1")
    if dev < 0:
        raise SystemExit("the cash hole must be zero or more")
    return seed, skin, opp, ticks, dev, ext


class Board:
    """Render the per-tick report. Reads only the observable payload."""

    def __init__(self, ticks: int, out=print):
        self.ticks = ticks
        self.prev = None
        self._out = out

    def __call__(self, ev: dict) -> None:
        seats = ev["seats"]
        head = f"t {ev['t']:>3}/{self.ticks} | job {ev['job_id']} {ev['skin']}"
        if ev["extension"]:
            head += f" ({ev['extension']})"
        if ev["retainer"]:
            head += f" | retainer +{RETAINER_INFLOW:.0f} to every living seat"
        self._out(head)
        if ev["shielded"]:
            why = ("care is uninsured at this baseline"
                   if ev["extension"] == "care" else "scope over the mandate ceiling")
            who = [n for n, a in ev["acts"].items() if a == "accept_draft"]
            self._out(f"    the mandate blocked it ({why})"
                      + (f" - {', '.join(who)} accepted for nothing" if who else ""))
        else:
            takers = ev["takers"]
            if not takers:
                self._out("    nobody took it")
            elif len(takers) == 1:
                w = takers[0]
                q = ev["bids"].get(w)
                self._out(f"    {w} took it" + (f" at {q:.2f}" if q else ""))
            else:
                self._out(f"    contest: {', '.join(takers)}"
                          f" -> {ev['winner']} takes it ({self._why(ev)})")
        self._status(ev)
        ruined_now = seats[HUMAN]["ruined"] and not (
            self.prev and self.prev[HUMAN]["ruined"])
        self.prev = seats
        if ruined_now:
            raise QuitGame(f"you are ruined on day {seats[HUMAN]['ruin_t']}")

    def _why(self, ev: dict) -> str:
        if not self.prev:
            return "contest"
        win = ev["winner"]
        cash = {n: self.prev[n]["cash"] for n in ev["takers"]}
        if len(set(cash.values())) > 1:
            return "higher cash"
        bids = ev["bids"]
        if any(bids.get(n) != bids.get(win) for n in ev["takers"] if n != win):
            return "higher quote"
        return "fewer jobs taken"

    def _status(self, ev: dict) -> None:
        for name, row in ev["seats"].items():
            delta = ""
            if self.prev:
                delta = f" ({row['cash'] - self.prev[name]['cash']:+.2f})"
            marks = []
            if row["pending"]:
                marks.append(f"resales in flight {len(row['pending'])}")
            if row["breach"]:
                marks.append(f"breach {row['breach']}/{GRACE}")
            if row["ruined"]:
                marks.append(f"ruined day {row['ruin_t']}")
            self._out(f"    {name}: cash {row['cash']:.2f}{delta}"
                      f" | took {row['taken']} | passed {row['passed']}"
                      f" | lost {row['lost_contest']}"
                      + (f" | {'; '.join(marks)}" if marks else ""))
        you = ev["seats"][HUMAN]
        if self.prev:
            settled = [rev for due, _jid, rev in self.prev[HUMAN]["pending"]
                       if due <= ev["t"]]
            if settled:
                self._out(f"    your resales landed: +{sum(settled):.2f}")
        if you["pending"]:
            owed = ", ".join(f"+{rev:.2f} at t{due}" for due, _jid, rev in you["pending"])
            self._out(f"    yours: {owed}")


def _standings(snap: dict, out=print) -> None:
    for name, row in snap.items():
        end = f"ruined day {row['ruin_t']}" if row["ruined"] else f"cash {row['cash']:.2f}"
        out(f"  {name}: {end} | took {row['taken']} | passed {row['passed']}"
            f" | lost {row['lost_contest']}")


def _verdict(result: dict, opp: str, out=print) -> None:
    you = result["books"][HUMAN]
    other = result["books"][opp]
    if you["ruined"] and other["ruined"]:
        out(f"both ruined - you day {you['ruin_t']}, {opp} day {other['ruin_t']}")
        return
    if you["ruined"]:
        out(f"{opp} wins: you ruined on day {you['ruin_t']}")
        return
    if other["ruined"]:
        out(f"you win: {opp} ruined on day {other['ruin_t']}")
        return
    diff = you["cash"] - other["cash"]
    if diff >= 0:
        out(f"you beat {opp} by {diff:.2f}")
    else:
        out(f"{opp} beat you by {-diff:.2f}")


def main() -> None:
    seed, skin, opp, ticks, dev, ext = setup(sys.argv[1:])
    print(f"seed {seed} {skin} | {ticks} ticks | cash hole {dev:g}"
          + (" | extensions on" if ext else ""))
    print(f"you vs {opp}. Both accept -> higher cash, then higher quote,"
          " then fewer jobs taken.")
    print(f"breach the buffer {GRACE} ticks running and the seat is ruined."
          " q quits.")
    board = Board(ticks)
    try:
        result = play_world(seed=seed, skin=skin, ticks=ticks, dev=dev,
                            seats=((HUMAN, HumanAgent()), opponent_spec(opp)),
                            extensions=ext, report=board)
    except QuitGame as stop:
        print(f"-- {stop} --")
        if board.prev:
            _standings(board.prev)
        return
    print()
    print(line(result))
    _verdict(result, opp)


if __name__ == "__main__":
    main()
