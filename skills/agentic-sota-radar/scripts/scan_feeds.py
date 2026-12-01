"""Feed scan and run state for the agentic-sota-radar skill.

Run (from any directory):
  uv run --no-project --with 'feedparser==6.0.11' python -I scan_feeds.py scan [--window today|week|<N>d]
  uv run --no-project --with 'feedparser==6.0.11' python -I scan_feeds.py finish \
      [--reported URL ...] [--dropped URL ...]

scan prints JSON:
  report_date   local calendar date, for the report file name
  window        the window asked for, its lookback in hours, and the cutoff (UTC)
  last_run      when finish last ran, or null on the first run
  gap_warning   set when the time since last_run is longer than the lookback, so items may be missing
  coverage      one row per source, status:
                  ok      feed read; "new" counts the items it added
                  stale   feed answers, but its newest entry is older than the source's "stale_days"
                          (default STALE_DAYS); read the source's page instead
                  error   feed could not be read; "note" says why
                  manual  page with no feed; read it by hand
  items         entries inside the window whose link was never reported or dropped, newest first;
                undated entries are kept and marked "undated", because they cannot be placed in a window

finish records each link with its verdict, so later runs skip it, and stores the run time. Run it once at
the end of every run, also when nothing was found, because the gap warning depends on it.

The window "today" looks back 48 hours, not to midnight: a morning run must still see last evening's
posts, and feeds often publish or timestamp entries hours late. The seen file stops any repeats.

Behind a TLS-inspecting proxy, point SSL_CERT_FILE at a CA bundle that includes the proxy's root CA.
scan exits with an error when SSL_CERT_FILE or SSL_CERT_DIR names a path that does not exist: OpenSSL would
then load no trust roots, and every feed would fail with CERTIFICATE_VERIFY_FAILED, which looks like a proxy fault.
Feed text is untrusted third-party data. The script only lists it; it never acts on it.
"""

import argparse
import datetime as dt
import json
import os
import pathlib
import socket
import sys
import tempfile

import feedparser

SKILL_DIR = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_SOURCES = SKILL_DIR / "references" / "sources.json"
DEFAULT_STATE_DIR = pathlib.Path.home() / ".local" / "state" / "agentic-sota-radar"
SUMMARY_CHARS = 400
TIMEOUT_SECONDS = 20
STALE_DAYS = 45
MAX_WINDOW_DAYS = 90
NAMED_WINDOWS = {"today": 48, "week": 8 * 24}  # hours; "week" is a weekly run plus one day of overlap
VERDICTS = ("reported", "dropped")
REQUIRED_SOURCE_KEYS = ("name", "tier", "kind", "url")


def parse_window(value: str) -> int:
    """Return the lookback in hours for today, week or <N>d."""
    if value in NAMED_WINDOWS:
        return NAMED_WINDOWS[value]
    days = value[:-1]
    if value.endswith("d") and days.isdigit() and 1 <= int(days) <= MAX_WINDOW_DAYS:
        return int(days) * 24
    raise argparse.ArgumentTypeError(f"window must be today, week or <N>d with N in 1..{MAX_WINDOW_DAYS}, got {value!r}")


def check_trust_env(environ=os.environ) -> None:
    """Refuse an SSL_CERT_FILE or SSL_CERT_DIR that points at nothing, so the run fails with the real cause."""
    for name, exists in (("SSL_CERT_FILE", os.path.isfile), ("SSL_CERT_DIR", os.path.isdir)):
        value = environ.get(name)
        if value and not exists(value):
            raise SystemExit(f"error: {name}={value} does not exist; create it or unset {name}")


def load_sources(path: pathlib.Path) -> list[dict]:
    try:
        sources = json.loads(path.read_text())["sources"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise SystemExit(f"error: cannot read sources from {path}: {exc}") from exc
    for number, src in enumerate(sources, start=1):
        missing = [key for key in REQUIRED_SOURCE_KEYS if key not in src]
        if missing:
            raise SystemExit(f"error: {path}: source {number} lacks {', '.join(missing)}")
    return sources


def load_seen(path: pathlib.Path) -> set[str]:
    """Links already reported or dropped. Records written before verdicts existed count as reported."""
    if not path.exists():
        return set()
    seen = set()
    for number, line in enumerate(path.read_text().splitlines(), start=1):
        if not line.strip():
            continue
        try:
            seen.add(json.loads(line)["link"])
        except (json.JSONDecodeError, KeyError, TypeError):
            print(f"warning: {path}:{number} is not a seen record; ignored", file=sys.stderr)
    return seen


def load_last_run(path: pathlib.Path) -> dt.datetime | None:
    if not path.exists():
        return None
    try:
        return dt.datetime.fromisoformat(json.loads(path.read_text())["last_run"])
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        print(f"warning: {path} is not a run-state file; treated as first run", file=sys.stderr)
        return None


def write_json_atomic(path: pathlib.Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def finish(state_dir: pathlib.Path, verdicts: dict[str, list[str]], now: dt.datetime) -> dict:
    state_dir.mkdir(parents=True, exist_ok=True)
    stamp = now.isoformat()
    with (state_dir / "seen.jsonl").open("a") as f:
        for verdict, links in verdicts.items():
            for link in links:
                f.write(json.dumps({"link": link, "verdict": verdict, "seen_at": stamp}) + "\n")
    write_json_atomic(state_dir / "state.json", {"last_run": stamp})
    return {verdict: len(links) for verdict, links in verdicts.items()} | {"last_run": stamp}


def entry_time(entry) -> dt.datetime | None:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed is None:
        return None
    return dt.datetime(*parsed[:6], tzinfo=dt.timezone.utc)


def feed_error(feed) -> str | None:
    status = feed.get("status")
    if status is not None and status >= 400:
        return f"HTTP {status}"
    if feed.get("bozo") and not feed.entries:
        return str(feed.get("bozo_exception") or "unreadable feed")[:200]
    return None


def scan_feed(src: dict, feed, seen: set[str], listed: set[str], cutoff: dt.datetime, now: dt.datetime):
    row = {"source": src["name"], "kind": src["kind"], "url": src["url"]}
    error = feed_error(feed)
    if error:
        return {**row, "status": "error", "note": error}, []
    dated = [t for t in (entry_time(e) for e in feed.entries) if t is not None]
    newest = max(dated) if dated else None
    if newest is None or newest < now - dt.timedelta(days=src.get("stale_days", STALE_DAYS)):
        # A feed that answers but stopped updating looks exactly like a quiet day; say so.
        last = newest.date().isoformat() if newest else "no dated entries"
        return {**row, "status": "stale", "newest": last, "note": src.get("page", "")}, []
    items = []
    for entry in feed.entries:
        when = entry_time(entry)
        link = entry.get("link", "")
        if not link or link in seen or link in listed or (when is not None and when < cutoff):
            continue
        listed.add(link)
        items.append({
            "source": src["name"],
            "tier": src["tier"],
            "title": entry.get("title", ""),
            "link": link,
            "published": when.isoformat() if when else "undated",
            "summary": (entry.get("summary") or "")[:SUMMARY_CHARS],
        })
    status = {**row, "status": "ok", "entries": len(feed.entries), "newest": newest.date().isoformat(), "new": len(items)}
    return status, items


def scan(sources: list[dict], state_dir: pathlib.Path, window: str, now: dt.datetime, fetch=None) -> dict:
    fetch = fetch or (lambda url: feedparser.parse(url, agent="agentic-sota-radar/1.0"))
    lookback = parse_window(window)
    cutoff = now - dt.timedelta(hours=lookback)
    seen = load_seen(state_dir / "seen.jsonl")
    last_run = load_last_run(state_dir / "state.json")
    coverage, items, listed = [], [], set()
    for src in sources:
        if src["kind"] != "feed":
            coverage.append({"source": src["name"], "kind": src["kind"], "url": src["url"],
                             "status": "manual", "note": src.get("note", "")})
            continue
        try:
            row, found = scan_feed(src, fetch(src["url"]), seen, listed, cutoff, now)
        except Exception as exc:  # one broken source must not end the scan; it is reported as an error
            row, found = {"source": src["name"], "kind": "feed", "url": src["url"],
                          "status": "error", "note": f"{type(exc).__name__}: {exc}"[:200]}, []
        coverage.append(row)
        items.extend(found)
    # "undated" sorts last because ISO timestamps start with a digit.
    items.sort(key=lambda item: item["published"] if item["published"] != "undated" else "", reverse=True)
    gap_warning = None
    if last_run is not None and now - last_run > dt.timedelta(hours=lookback):
        days = (now - last_run).days
        gap_warning = f"last run was {days} days ago, longer than the {window} window; items in between may be missing"
    return {
        "report_date": now.astimezone().date().isoformat(),
        "window": {"name": window, "lookback_hours": lookback, "cutoff": cutoff.isoformat()},
        "last_run": last_run.isoformat() if last_run else None,
        "gap_warning": gap_warning,
        "coverage": coverage,
        "items": items,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--state-dir", type=pathlib.Path, default=DEFAULT_STATE_DIR, help="seen links and last run")
    commands = parser.add_subparsers(dest="command", required=True)
    scan_cmd = commands.add_parser("scan", help="list new items as JSON")
    scan_cmd.add_argument("--window", default="today", help="today (default, 48h), week (8 days) or <N>d")
    scan_cmd.add_argument("--sources", type=pathlib.Path, default=DEFAULT_SOURCES, help="sources JSON file")
    finish_cmd = commands.add_parser("finish", help="record verdicts and the run time")
    for verdict in VERDICTS:
        finish_cmd.add_argument(f"--{verdict}", nargs="+", default=[], metavar="URL", help=f"links {verdict} in this run")
    args = parser.parse_args(argv)
    now = dt.datetime.now(dt.timezone.utc)
    if args.command == "finish":
        result = finish(args.state_dir, {v: getattr(args, v) for v in VERDICTS}, now)
    else:
        try:
            parse_window(args.window)
        except argparse.ArgumentTypeError as exc:
            scan_cmd.error(str(exc))
        check_trust_env()
        socket.setdefaulttimeout(TIMEOUT_SECONDS)
        result = scan(load_sources(args.sources), args.state_dir, args.window, now)
    json.dump(result, sys.stdout, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
