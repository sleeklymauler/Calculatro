"""The "Check for updates" setting: whether a newer release of Calculatro is out.

While a state has the setting on (`GameState.update_check`), the app asks GitHub for the latest release
(`fetch_latest`) when it first sees it, and again every CHECK_EVERY seconds while it runs, or RETRY_FAILED after a
check that failed (offline, say). The request is a plain GET of GitHub's public API, with the app's version in
its User-Agent and nothing else about the player or their game. It runs in a thread of its own, so the odds never
wait on it. A newer release goes on every payload for the panel (`overlay.UPDATE`), which shows a dot on its gear
until the player has updated: the app compares the release with its own version, which the mod's matches.
"""

import json
import re
import sys
import threading
import time
from collections.abc import Callable
lazy import urllib.request  # slow to import (ssl, http), and worker processes never use it

from . import __version__

REPO = "sleeklymauler/Calculatro"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"  # drafts and prereleases aren't "latest"
CHECK_EVERY = 24 * 60 * 60.0  # seconds between checks while the app runs
RETRY_FAILED = 60 * 60.0  # the same after a check that failed
TIMEOUT = 10.0  # seconds the request may take
MOST_READ = 1 << 20  # bytes of the reply read at most; a release's is a few KB

_VERSION = re.compile(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})")


def parse_version(text: object) -> tuple[int, int, int] | None:
    """A version as numbers, from "1.2.3" or a tag "v1.2.3"; None for anything else (a prerelease's "-rc1")."""
    match = _VERSION.fullmatch(text) if isinstance(text, str) else None
    return None if match is None else (int(match[1]), int(match[2]), int(match[3]))


def fetch_latest(timeout: float = TIMEOUT) -> str:
    """The latest release's version ("1.2.3"), from GitHub. Raises OSError (`urllib.error.URLError` is one) if it
    can't be reached, and ValueError if its reply isn't a release with a version tag."""
    request = urllib.request.Request(LATEST_API, headers={
        "Accept": "application/vnd.github+json", "User-Agent": f"Calculatro/{__version__}"})
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        body = reply.read(MOST_READ)
    release = json.loads(body)  # a JSONDecodeError is a ValueError
    tag = release.get("tag_name") if isinstance(release, dict) else None
    version = parse_version(tag)
    if version is None:
        raise ValueError(f"the latest release's tag isn't a version: {tag!r}")
    return ".".join(map(str, version))


def newer(latest: str | None, current: str = __version__) -> str | None:
    """`latest` if it's a later version than `current`, else None (also if either isn't a version)."""
    a, b = parse_version(latest), parse_version(current)
    return latest if a is not None and b is not None and a > b else None


class UpdateCheck:
    """Checks for a newer release in a thread of its own, while the setting is on (`poll`).

    `fetch` returns the latest release's version, or raises (by default `fetch_latest`, looked up when it's
    called, so the tests can make sure nothing reaches GitHub). Each kind of failure is logged once on stderr: it's
    usually being offline, which isn't the player's problem."""

    def __init__(self, fetch: Callable[[], str] | None = None, current: str = __version__,
                 clock: Callable[[], float] = time.monotonic):
        self.fetch, self.current, self.clock = fetch, current, clock
        self.latest: str | None = None  # the latest release found
        self.due: float | None = None  # when to check next (None: at once)
        self.thread: threading.Thread | None = None
        self.result: tuple[str | None, Exception | None] | None = None  # set by the thread
        self.logged: set[str] = set()

    def poll(self, enabled: bool) -> str | None:
        """Start a check if the setting is on and one is due, take in one that has finished, and return the newer
        release to show (None while the setting is off, or there's none)."""
        if self.thread is not None and not self.thread.is_alive():
            self.thread = None
            assert self.result is not None  # set before the thread ends
            (latest, error), self.result = self.result, None
            if error is None:
                self.latest = latest
            else:
                self._log(error)
            self.due = self.clock() + (CHECK_EVERY if error is None else RETRY_FAILED)
        if enabled and self.thread is None and (self.due is None or self.clock() >= self.due):
            self.thread = threading.Thread(target=self._check, name="calculatro-update-check", daemon=True)
            self.thread.start()
        return newer(self.latest, self.current) if enabled else None

    def _check(self) -> None:
        try:
            self.result = ((self.fetch or fetch_latest)(), None)
        except Exception as error:
            self.result = (None, error)

    def _log(self, error: Exception) -> None:
        message = f"Couldn't check for a new release ({type(error).__name__}: {error})."
        kind = type(error).__name__
        if kind in self.logged:
            return
        self.logged.add(kind)
        try:
            print(f"{message} Trying again later.", file=sys.stderr, flush=True)
        except Exception:
            pass  # as Failures: nothing is worth stopping the app for here
