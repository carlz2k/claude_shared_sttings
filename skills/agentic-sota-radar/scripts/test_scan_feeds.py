"""Offline tests for scan_feeds.py. No network: feeds are local files.

Run:
  uv run --no-project --with 'feedparser==6.0.11' --with 'pytest==8.3.4' python -I -m pytest -q test_scan_feeds.py
"""

import datetime as dt
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import scan_feeds  # noqa: E402

NOW = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)


def atom(entries: list[tuple[str, str, str | None]]) -> str:
    body = []
    for title, link, updated in entries:
        stamp = f"<updated>{updated}</updated>" if updated else ""
        body.append(f'<entry><title>{title}</title><link href="{link}"/><id>{link}</id>{stamp}</entry>')
    return '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>t</title>' + "".join(body) + "</feed>"


def write_sources(tmp: pathlib.Path, feeds: dict[str, str], pages: int = 0) -> pathlib.Path:
    sources = []
    for name, xml in feeds.items():
        path = tmp / f"{name}.xml"
        path.write_text(xml)
        sources.append({"name": name, "tier": "spec", "kind": "feed", "url": str(path)})
    for n in range(pages):
        sources.append({"name": f"page{n}", "tier": "primary", "kind": "page", "url": "https://example.com", "note": "by hand"})
    out = tmp / "sources.json"
    out.write_text(json.dumps({"sources": sources}))
    return out


def run(tmp, feeds, seen_lines=(), days=8, pages=0):
    seen = tmp / "seen.jsonl"
    seen.write_text("".join(line + "\n" for line in seen_lines))
    return scan_feeds.scan(write_sources(tmp, feeds, pages), seen, days, NOW)


def test_window_filters_old_and_keeps_undated(tmp_path):
    xml = atom([
        ("new", "https://a/new", "2026-11-28T00:00:00Z"),
        ("old", "https://a/old", "2026-10-01T00:00:00Z"),
        ("nodate", "https://a/nodate", None),
    ])
    result = run(tmp_path, {"a": xml})
    links = [i["link"] for i in result["items"]]
    assert links == ["https://a/new", "https://a/nodate"]
    assert result["items"][1]["published"] == "undated"


def test_seen_links_are_skipped_and_bad_seen_lines_ignored(tmp_path, capsys):
    xml = atom([("x", "https://a/x", "2026-11-30T00:00:00Z"), ("y", "https://a/y", "2026-11-30T00:00:00Z")])
    result = run(tmp_path, {"a": xml}, seen_lines=['{"link": "https://a/x"}', "not json"])
    assert [i["link"] for i in result["items"]] == ["https://a/y"]
    assert "not a seen record" in capsys.readouterr().err


def test_duplicate_link_across_feeds_listed_once(tmp_path):
    xml = atom([("x", "https://same/x", "2026-11-30T00:00:00Z")])
    result = run(tmp_path, {"a": xml, "b": xml})
    assert len(result["items"]) == 1


def test_coverage_reports_every_source(tmp_path):
    good = atom([("x", "https://a/x", "2026-11-30T00:00:00Z")])
    result = run(tmp_path, {"good": good, "broken": "this is not a feed <<<"}, pages=1)
    status = {row["source"]: row["status"] for row in result["coverage"]}
    assert status == {"good": "ok", "broken": "error", "page0": "manual"}


def test_feed_with_no_recent_entry_is_stale(tmp_path):
    xml = atom([("x", "https://a/x", "2026-05-13T00:00:00Z")])
    result = run(tmp_path, {"a": xml})
    row = result["coverage"][0]
    assert (row["status"], row["newest"]) == ("stale", "2026-05-13")
    assert result["items"] == []


def test_items_sorted_newest_first(tmp_path):
    xml = atom([
        ("older", "https://a/1", "2026-11-25T00:00:00Z"),
        ("newer", "https://a/2", "2026-11-30T00:00:00Z"),
    ])
    result = run(tmp_path, {"a": xml})
    assert [i["title"] for i in result["items"]] == ["newer", "older"]


def test_mark_seen_round_trip(tmp_path):
    seen = tmp_path / "state" / "seen.jsonl"
    scan_feeds.mark_seen(seen, ["https://a/1", "https://a/2"])
    assert scan_feeds.load_seen(seen) == {"https://a/1", "https://a/2"}
