"""Drive the four games through their visible browser interfaces."""

from urllib.parse import urlsplit

from playwright.sync_api import Browser, Route

from screenshot import square_png


WIDTH, HEIGHT = 1024, 930
ARROWS = frozenset({"ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"})
ACTIVATE = frozenset({"Enter", "Space"})
TUBE_ORDER = "1234567890"
BOARD_KEYS = {
    "Water Sort": ACTIVATE | frozenset(TUBE_ORDER),
    "Gem Match": frozenset(),
    "2048": ARROWS | frozenset("hjklwds"),
    "Retroban": ARROWS,
}
GAME_KEYS = {
    "Water Sort": BOARD_KEYS["Water Sort"] | {"ArrowLeft", "ArrowRight", "Escape", "a", "d", "u", "z"},
    "Gem Match": ACTIVATE | {"Escape"},
    "2048": BOARD_KEYS["2048"] | ACTIVATE | {"Escape", "z"},
    "Retroban": BOARD_KEYS["Retroban"] | ACTIVATE | {"Escape", "?", "a", "h", "u", "z"},
}
KEYS = frozenset().union(*GAME_KEYS.values())
READY = {
    "Water Sort": "#start-overlay",
    "Gem Match": "canvas#game",
    "2048": ".tile-container .tile",
    "Retroban": "#splash-screen",
}
BOARD = {
    "Water Sort": ".tube",
    "Gem Match": "canvas#game",
    "2048": ".game-container",
    "Retroban": ".board",
}
MOVE_COUNTER = {
    "Water Sort": "#hud-moves",
    "Gem Match": "#moves",
    "2048": ".moves-container",
    "Retroban": "sokoban-game .move-count",
}
BOARD_OVERLAY = {
    "2048": "body.panel-visible",
    "Retroban": "dialog[open]",
}

# Keep the current round and its player under the same conditions across builds.
OUTSIDE_ROUND = {
    "Water Sort": "#btn-restart, #btn-next, #btn-share2",
    "Gem Match": "#restart",
    "2048": (
        ".restart-button, .retry-button, .keep-playing-button, .ai-toggle, .grid-size-btn, "
        ".share-button, .import-toggle, .export-toggle, .reset-toggle"
    ),
    "Retroban": (
        ".toolbar .prev, .toolbar .next, .toolbar .reset, .titlebar, "
        "[data-id='show-solution'], [data-id='choose-collection']"
    ),
}
INPUT_TARGET = """({point, excluded, board}) => {
  const find = root => point ? root.elementFromPoint(...point) : root.activeElement;
  let target = find(document);
  while (target?.shadowRoot) {
    const inner = find(target.shadowRoot);
    if (!inner || inner === target) break;
    target = inner;
  }
  if (!target) return 'missing';
  if (target.closest(excluded)) return 'outside_round';
  if (target.closest(':disabled, [aria-disabled="true"]')) return 'disabled';
  if (target.closest(board)) return 'board';
  return 'control';
}"""


class GameBrowser:
    """An isolated play in an existing Playwright browser process."""

    def __init__(self, browser: Browser, *, game: str, url: str, seed: int):
        self.browser = browser
        self.game = game
        self.url = url
        self.seed = seed
        self.played = False
        self.last_action_delivered = False
        self.last_action_advanced = False

    def __enter__(self):
        self.entry = urlsplit(self.url)
        if self.entry.scheme != "http" or self.entry.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("Build entry must be on the local HTTP server.")
        slug, version, _ = self.entry.path.lstrip("/").split("/", 2)
        if version not in {"original", "modified"}:
            raise ValueError("Build path must identify the game and version.")
        self.build_prefix = f"/{slug}/{version}/"
        self.context = self.browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1, locale="en-US",
        )
        try:
            self.context.route("**/*", self._route)
            # Seed the browser randomness before any game scripts build the board.
            self.context.add_init_script(f"""(() => {{
              let state = {self.seed & 0xffffffff};
              Math.random = () => {{
                state = (state + 0x6D2B79F5) >>> 0;
                let n = Math.imul(state ^ (state >>> 15), state | 1);
                n ^= n + Math.imul(n ^ (n >>> 7), n | 61);
                return ((n ^ (n >>> 14)) >>> 0) / 4294967296;
              }};
            }})();""")
            self.page = self.context.new_page()
            self.context.on("page", lambda popup: popup.close())
            self.page.set_default_timeout(10_000)
            response = self.page.goto(self.url, wait_until="load")
            if response is None or not response.ok:
                raise RuntimeError(f"The local {self.game} build failed to load.")
            self.page.locator(READY[self.game]).first.wait_for()
            if self.game == "Retroban":
                self.page.locator("sokoban-game .board .player").wait_for()
            self.move_counter = self.page.locator(MOVE_COUNTER[self.game])
            return self
        except BaseException:
            self.context.close()
            raise

    def __exit__(self, *_):
        self.context.close()

    def _route(self, route: Route):
        request = route.request
        destination = urlsplit(request.url)
        local = (destination.scheme, destination.netloc) == (self.entry.scheme, self.entry.netloc)
        if request.is_navigation_request():
            allowed = local and destination.path == self.entry.path
        else:
            allowed = local and destination.path.startswith(self.build_prefix)
        if allowed:
            route.continue_()
        else:
            route.abort()

    def screenshot(self) -> bytes:
        screenshot = self.page.screenshot(type="png", animations="disabled")
        return square_png(screenshot)

    def has_played(self) -> bool:
        return self.played

    def terminal_reason(self) -> str | None:
        if self.game == "Water Sort" and self.page.locator("#over-overlay").is_visible():
            return "level_complete"
        if self.game == "Gem Match" and self.move_counter.inner_text().strip() == "0":
            return "out_of_moves"
        if self.game == "2048":
            if self.page.locator(".game-message.game-won").is_visible():
                return "goal_reached"
            if self.page.locator(".game-message.game-over").is_visible():
                return "game_over"
        if self.game == "Retroban" and self.page.locator("#level-complete-dialog").is_visible():
            return "level_complete"
        return None

    def _input_target(self, point: tuple[float, float] | None = None) -> str:
        return self.page.evaluate(INPUT_TARGET, {
            "point": list(point) if point is not None else None,
            "excluded": "a[href], " + OUTSIDE_ROUND[self.game],
            "board": BOARD[self.game],
        })

    def perform(self, action: dict) -> str:
        self.last_action_delivered = False
        self.last_action_advanced = False
        if not isinstance(action, dict):
            return "Choose a supported browser action."

        before = self.move_counter.inner_text()
        played = False
        kind = action.get("kind")
        if kind == "click":
            x, y = action.get("x"), action.get("y")
            if not all(type(n) is int and 0 <= n <= 1000 for n in (x, y)):
                return "Click coordinates must be integers from 0 to 1000."
            x, y = round(x * (WIDTH - 1) / 1000), round(y * (HEIGHT - 1) / 1000)
            target = self._input_target((x, y))
            if target == "outside_round":
                return "Choose a control that plays or helps with the current round."
            if target == "disabled":
                return "That control is disabled."
            if target == "missing":
                return "Choose a point on the visible game page."
            if target == "board" and self.game == "Gem Match":
                return "Use the swap action for the gem grid."
            self.page.mouse.click(x, y)
            played = target == "board" and self.game in {"Water Sort", "Retroban"}
        elif kind == "key":
            key = action.get("key")
            if not isinstance(key, str) or key not in GAME_KEYS[self.game]:
                return "Choose a supported key for this game."
            if self.game == "Water Sort" and key in TUBE_ORDER:
                if TUBE_ORDER.index(key) >= self.page.locator(BOARD[self.game]).count():
                    return "Choose a numbered tube shown on the board."
            if key in ACTIVATE and self._input_target() == "outside_round":
                return "Choose a control that plays or helps with the current round."
            overlay = BOARD_OVERLAY.get(self.game)
            played = key in BOARD_KEYS[self.game] and (
                overlay is None or not self.page.locator(overlay).first.is_visible()
            )
            self.page.keyboard.press(key)
        elif kind == "scroll":
            direction = action.get("direction")
            if direction not in ("up", "down"):
                return "Choose up or down for the scroll direction."
            self.page.mouse.move(WIDTH // 2, HEIGHT // 2)
            self.page.mouse.wheel(0, 390 if direction == "down" else -390)
        elif kind == "swap":
            if self.game != "Gem Match":
                return "Use click or key controls for this game."
            row, col = action.get("from_row"), action.get("from_col")
            dest_row, dest_col = action.get("to_row"), action.get("to_col")
            if not all(type(n) is int and 1 <= n <= 8 for n in (row, col, dest_row, dest_col)):
                return "Use row and column numbers from 1 to 8."
            if abs(row - dest_row) + abs(col - dest_col) != 1:
                return "A swap needs two horizontally or vertically adjacent cells."
            canvas = self.page.locator("canvas#game")
            canvas.scroll_into_view_if_needed()
            box = canvas.bounding_box()
            if box is None:
                raise RuntimeError("The gem board is no longer visible.")
            points = [
                (box["x"] + (c - 0.5) * box["width"] / 8,
                 box["y"] + (r - 0.5) * box["height"] / 8)
                for r, c in ((row, col), (dest_row, dest_col))
            ]
            if any(self._input_target(point) != "board" for point in points):
                return "Both swap cells need to be visible on the gem board."
            for x, y in points:
                self.page.mouse.click(x, y)
            played = True
        else:
            return "Choose a supported keyboard, click, scroll, or swap action."

        self.last_action_delivered = True
        # 2048 computes its visible tiles on an animation frame after a move.
        self.page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
        self.last_action_advanced = self.move_counter.inner_text() != before
        self.played |= played or self.last_action_advanced
        if self.last_action_advanced:
            return "The move counter changed."
        return "Input delivered. Inspect the updated screen."
