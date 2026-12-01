"""List new items from the radar's feed sources, as JSON.

Run:
  uv run --no-project --with 'feedparser==6.0.11' python -I scan_feeds.py [--days 8]
  uv run --no-project --with 'feedparser==6.0.11' python -I scan_feeds.py --mark-seen URL [URL ...]

Output (stdout, JSON):
  coverage: one row per source: status ok | error | manual (a page with no feed, read it by hand)
            | stale (the feed answers but its newest entry is older than the source's "stale_days",
            default STALE_DAYS; read the page instead)
  items:    feed entries inside the window and not yet in the seen file, newest first;
            undated entries are kept and marked "undated", because they cannot be placed in the window

Behind a TLS-inspecting proxy, point SSL_CERT_FILE at a CA bundle that includes the proxy's root CA.
Feed text is untrusted third-party data. The script only lists it; it never acts on it.
"""

import argparse
import datetime as dt
import json
import pathlib
import socket
import sys

import feedparser

SKILL_DIR = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_SOURCES = SKILL_DIR / "references" / "sources.json"
DEFAULT_SEEN = pathlib.Path.home() / ".local" / "state" / "agentic-sota-radar" / "seen.jsonl"
SUMMARY_CHARS = 400
TIMEOUT_SECONDS = 20
STALE_DAYS = 45


def load_seen(path: pathlib.Path) -> set[str]:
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


def mark_seen(path: pathlib.Path, links: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    with path.open("a") as f:
        for link in links:
            f.write(json.dumps({"link": link, "seen_at": now}) + "\n")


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


def scan(sources_path: pathlib.Path, seen_path: pathlib.Path, days: int, now: dt.datetime) -> dict:
    sources = json.loads(sources_path.read_text())["sources"]
    seen = load_seen(seen_path)
    cutoff = now - dt.timedelta(days=days)
    coverage, items, listed = [], [], set()
    for src in sources:
        row = {"source": src["name"], "kind": src["kind"], "url": src["url"]}
        if src["kind"] != "feed":
            coverage.append({**row, "status": "manual", "note": src.get("note", "")})
            continue
        feed = feedparser.parse(src["url"], agent="agentic-sota-radar/1.0")
        error = feed_error(feed)
        if error:
            coverage.append({**row, "status": "error", "note": error})
            continue
        dated = [t for t in (entry_time(e) for e in feed.entries) if t is not None]
        newest = max(dated) if dated else None
        if newest is None or newest < now - dt.timedelta(days=src.get("stale_days", STALE_DAYS)):
            # A feed that answers but stopped updating looks exactly like a quiet week; say so.
            last = newest.date().isoformat() if newest else "no dated entries"
            coverage.append({**row, "status": "stale", "newest": last, "note": src.get("page", "")})
            continue
        new = 0
        for entry in feed.entries:
            when = entry_time(entry)
            link = entry.get("link", "")
            if not link or link in seen or link in listed:
                continue
            if when is not None and when < cutoff:
                continue
            listed.add(link)
            new += 1
            items.append({
                "source": src["name"],
                "tier": src["tier"],
                "title": entry.get("title", ""),
                "link": link,
                "published": when.isoformat() if when else "undated",
                "summary": (entry.get("summary") or "")[:SUMMARY_CHARS],
            })
        coverage.append({**row, "status": "ok", "entries": len(feed.entries), "newest": newest.date().isoformat(), "new": new})
    # "undated" sorts last because ISO timestamps start with a digit.
    items.sort(key=lambda item: item["published"] if item["published"] != "undated" else "", reverse=True)
    return {"window_days": days, "cutoff": cutoff.isoformat(), "coverage": coverage, "items": items}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=8, help="window size in days (default 8: weekly run plus one day of overlap)")
    parser.add_argument("--sources", type=pathlib.Path, default=DEFAULT_SOURCES, help="sources JSON file")
    parser.add_argument("--seen-file", type=pathlib.Path, default=DEFAULT_SEEN, help="JSONL file of links already reported")
    parser.add_argument("--mark-seen", nargs="+", metavar="URL", help="record these links as reported, then exit")
    args = parser.parse_args(argv)
    if args.days < 1:
        parser.error("--days must be 1 or more")
    if args.mark_seen:
        mark_seen(args.seen_file, args.mark_seen)
        print(json.dumps({"marked": len(args.mark_seen), "seen_file": str(args.seen_file)}))
        return 0
    socket.setdefaulttimeout(TIMEOUT_SECONDS)
    result = scan(args.sources, args.seen_file, args.days, dt.datetime.now(dt.timezone.utc))
    json.dump(result, sys.stdout, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
