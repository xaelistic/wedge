"""Serve the Wedge game on a local page. Stdlib only.

  python tools/play_web.py            # http://127.0.0.1:8123
  python tools/play_web.py 8050      # another port
  python tools/play_web.py --no-browser

One game at a time. The browser drives your seat: GET /state polls the
live observation and the log, POST /action plays accept/walk/quit, POST
/start replaces the current game. The Python sim (wedge.arena.play_world)
is the only engine; the page is a controller.
"""
import json
import pathlib
import queue
import random
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))                     # for play_game
sys.path.insert(0, str(HERE.parent / "src"))      # for wedge

from play_game import Board, HUMAN, _standings, _verdict, opponent_spec  # noqa: E402
from wedge.agents.base import ACCEPT_DRAFT, WALK, make_action  # noqa: E402
from wedge.agents.heuristic import mandate_bounds, trust_estimate  # noqa: E402
from wedge.agents.human import QuitGame  # noqa: E402
from wedge.arena import FACTORIES, line, play_world  # noqa: E402
from wedge.skins import SKIN_PARAMS  # noqa: E402

PAGE = (HERE / "play_page.html").read_bytes()
DEFAULT_PORT = 8123


def offer_dict(obs) -> dict:
    """Estimates-only view for the browser, same fields the CLI shows."""
    mv = obs.mandate_view or {}
    floor, ceiling = mandate_bounds(mv)
    return {
        "t": obs.t,
        "job_id": obs.job_id,
        "skin": obs.skin,
        "extension": obs.extension,
        "scope_est": obs.scope_est,
        "scope_unc": obs.scope_unc,
        "trust": round(trust_estimate(obs.provider_index), 2),
        "cash": obs.cash,
        "buffer": mv.get("buffer", 0),
        "pending": mv.get("pending", 0),
        "floor": floor,
        "ceiling": ceiling,
        "gates": mv.get("gates") or {},
        "suggest": round(max(obs.scope_est, 0.0) * 1.05, 2),
    }


class WebSeat:
    """The human seat: publishes the observation, waits for the browser."""

    llm_calls = 0

    def __init__(self, session):
        self.session = session

    def act(self, obs):
        with self.session.lock:
            self.session.offer = offer_dict(obs)
        cmd = self.session.actions.get()
        with self.session.lock:
            self.session.offer = None
        if cmd["cmd"] == "q":
            raise QuitGame("you left the game")
        if cmd["cmd"] == "w":
            return make_action(WALK, None, "player walked")
        return make_action(ACCEPT_DRAFT, cmd["quote"], "player accepted")


class Session:
    """One live game: a play_world thread plus shared, locked state."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.seq = 0
        self.events = []          # (seq, text)
        self.offer = None
        self.done = None          # list[str] once the game is over
        self.actions = queue.Queue()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def emit(self, text: str) -> None:
        with self.lock:
            self.seq += 1
            self.events.append((self.seq, text))

    def state(self, after: int) -> dict:
        with self.lock:
            return {
                "seq": self.seq,
                "events": [e for e in self.events if e[0] > after],
                "offer": self.offer,
                "done": self.done,
            }

    def stop(self) -> None:
        self.actions.put({"cmd": "q"})

    def alive(self) -> bool:
        return self.thread.is_alive()

    def _finish(self, lines: list) -> None:
        with self.lock:
            self.done = lines
            self.offer = None

    def _run(self) -> None:
        cfg = self.cfg
        self.emit(f"seed {cfg['seed']} {cfg['skin']} | {cfg['ticks']} ticks"
                  f" | cash hole {cfg['dev']:g}"
                  + (" | extensions on" if cfg["ext"] else ""))
        self.emit(f"you vs {cfg['opp']}. Both accept -> higher cash, then"
                  " higher quote, then fewer jobs taken.")
        board = Board(cfg["ticks"], out=self.emit)
        try:
            result = play_world(
                seed=cfg["seed"], skin=cfg["skin"], ticks=cfg["ticks"],
                dev=cfg["dev"],
                seats=((HUMAN, WebSeat(self)), opponent_spec(cfg["opp"])),
                extensions=cfg["ext"], report=board)
        except QuitGame as stop:
            lines = [f"-- {stop} --"]
            if board.prev:
                _standings(board.prev, out=lines.append)
            self._finish(lines)
            return
        lines = ["", line(result)]
        _verdict(result, cfg["opp"], out=lines.append)
        self._finish(lines)


def _cfg(data: dict) -> dict:
    seed_text = str(data.get("seed", "7")).strip().lower()
    seed = (random.randrange(1, 9999)
            if seed_text in ("r", "random") else int(seed_text))
    skin = str(data.get("skin", "goods"))
    opp = str(data.get("opp", "heuristic"))
    ticks = int(data.get("ticks", 60))
    dev = float(data.get("dev", 0))
    ext = bool(data.get("ext", False))
    if skin not in SKIN_PARAMS:
        raise ValueError(f"unknown skin: {skin!r}")
    if opp != "mistral" and opp not in FACTORIES:
        raise ValueError(f"unknown opponent: {opp!r}")
    if ticks < 1:
        raise ValueError("ticks must be at least 1")
    if dev < 0:
        raise ValueError("the cash hole must be zero or more")
    return {"seed": seed, "skin": skin, "opp": opp,
            "ticks": ticks, "dev": dev, "ext": ext}


class Games:
    """The one live session, behind a lock."""

    def __init__(self):
        self.lock = threading.Lock()
        self.session = None

    def start(self, cfg: dict) -> None:
        with self.lock:
            old = self.session
            if old is not None and old.alive():
                old.stop()
                old.thread.join(timeout=5)
            self.session = Session(cfg)

    def current(self):
        with self.lock:
            return self.session


GAMES = Games()


class Handler(BaseHTTPRequestHandler):
    server_version = "Wedge/1.0"

    def log_message(self, format, *args):  # keep the console quiet
        pass

    def _send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, payload: dict) -> None:
        self._send(code, json.dumps(payload).encode(), "application/json")

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path == "/":
            self._send(200, PAGE, "text/html; charset=utf-8")
            return
        if url.path == "/state":
            after = int(parse_qs(url.query).get("after", ["0"])[0])
            session = GAMES.current()
            if session is None:
                self._json(200, {"seq": 0, "events": [],
                                 "offer": None, "done": None})
                return
            self._json(200, session.state(after))
            return
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0) or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self._json(400, {"error": "bad json"})
            return
        if self.path == "/start":
            try:
                cfg = _cfg(data)
            except (TypeError, ValueError) as bad:
                self._json(400, {"error": str(bad)})
                return
            GAMES.start(cfg)
            self._json(200, {"ok": True})
            return
        if self.path == "/action":
            session = GAMES.current()
            if session is None or not session.alive() or session.done is not None:
                self._json(409, {"error": "no live game"})
                return
            cmd = data.get("cmd")
            if cmd == "w" or cmd == "q":
                session.actions.put({"cmd": cmd})
                self._json(200, {"ok": True})
                return
            if cmd == "a":
                try:
                    quote = float(data.get("quote"))
                except (TypeError, ValueError):
                    self._json(400, {"error": "quote must be a number"})
                    return
                if quote != quote or quote < 0:  # NaN or negative
                    self._json(400, {"error": "quote must be zero or more"})
                    return
                session.actions.put({"cmd": "a", "quote": round(quote, 2)})
                self._json(200, {"ok": True})
                return
            self._json(400, {"error": "unknown command"})
            return
        self._json(404, {"error": "not found"})


def main() -> None:
    argv = sys.argv[1:]
    open_browser = "--no-browser" not in argv
    argv = [a for a in argv if a != "--no-browser"]
    port = int(argv[0]) if argv else DEFAULT_PORT
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}"
    print(f"Wedge is serving on {url} - Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.4, webbrowser.open, args=[url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()
