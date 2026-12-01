"""Offline tests for scan_feeds.py. No network: feeds are parsed from strings.

Run:
  uv run --no-project --with 'feedparser==6.0.11' --with 'pytest==8.3.4' python -I -m pytest -q -p no:cacheprovider test_scan_feeds.py
"""

import argparse
import datetime as dt
import json
import pathlib
import sys

import feedparser
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import scan_feeds  # noqa: E402

NOW = dt.datetime(2026, 12, 1, 15, 0, tzinfo=dt.timezone.utc)


def atom(entries: list[tuple[str, str, str | None]]) -> str:
    body = []
    for title, link, updated in entries:
        stamp = f"<updated>{updated}</updated>" if updated else ""
        body.append(f'<entry><title>{title}</title><link href="{link}"/><id>{link}</id>{stamp}</entry>')
    return '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>t</title>' + "".join(body) + "</feed>"


def source(name: str, **extra) -> dict:
    return {"name": name, "tier": "spec", "kind": "feed", "url": f"feed://{name}", **extra}


def run(tmp_path, feeds: dict[str, str], window="today", sources=None, now=NOW):
    sources = sources or [source(name) for name in feeds]
    fetch = lambda url: feedparser.parse(feeds[url.removeprefix("feed://")])  # noqa: E731
    return scan_feeds.scan(sources, tmp_path, window, now, fetch=fetch)


def links(result) -> list[str]:
    return [item["link"] for item in result["items"]]


@pytest.mark.parametrize(("value", "hours"), [("today", 48), ("week", 192), ("1d", 24), ("14d", 336), ("90d", 2160)])
def test_parse_window_accepts(value, hours):
    assert scan_feeds.parse_window(value) == hours


@pytest.mark.parametrize("value", ["", "0d", "91d", "-3d", "14", "d", "2w", "yesterday", "1.5d"])
def test_parse_window_rejects(value):
    with pytest.raises(argparse.ArgumentTypeError):
        scan_feeds.parse_window(value)


def test_today_looks_back_48_hours_and_keeps_undated(tmp_path):
    xml = atom([
        ("last evening", "https://a/1", "2026-11-30T03:00:00Z"),  # 36h before NOW: inside today
        ("three days", "https://a/2", "2026-11-28T12:00:00Z"),
        ("nodate", "https://a/3", None),
    ])
    result = run(tmp_path, {"a": xml})
    assert links(result) == ["https://a/1", "https://a/3"]
    assert result["items"][1]["published"] == "undated"
    assert result["window"]["lookback_hours"] == 48


def test_week_window_includes_older_items(tmp_path):
    xml = atom([("three days", "https://a/2", "2026-11-28T12:00:00Z")])
    assert links(run(tmp_path, {"a": xml}, window="week")) == ["https://a/2"]


def test_reported_and_dropped_links_are_both_skipped(tmp_path):
    xml = atom([(n, f"https://a/{n}", "2026-12-01T00:00:00Z") for n in ("r", "d", "new")])
    scan_feeds.finish(tmp_path, {"reported": ["https://a/r"], "dropped": ["https://a/d"]}, NOW)
    assert links(run(tmp_path, {"a": xml})) == ["https://a/new"]


def test_old_seen_records_without_verdict_still_count(tmp_path, capsys):
    (tmp_path / "seen.jsonl").write_text('{"link": "https://a/x"}\nnot json\n')
    xml = atom([("x", "https://a/x", "2026-12-01T00:00:00Z"), ("y", "https://a/y", "2026-12-01T00:00:00Z")])
    assert links(run(tmp_path, {"a": xml})) == ["https://a/y"]
    assert "not a seen record" in capsys.readouterr().err


def test_first_run_has_no_last_run_and_no_gap(tmp_path):
    result = run(tmp_path, {"a": atom([("x", "https://a/x", "2026-12-01T00:00:00Z")])})
    assert (result["last_run"], result["gap_warning"]) == (None, None)


def test_gap_warning_when_last_run_older_than_window(tmp_path):
    scan_feeds.finish(tmp_path, {"reported": [], "dropped": []}, NOW - dt.timedelta(days=5))
    feeds = {"a": atom([("x", "https://a/x", "2026-12-01T00:00:00Z")])}
    assert "5 days ago" in run(tmp_path, feeds)["gap_warning"]
    assert run(tmp_path, feeds, window="week")["gap_warning"] is None


def test_finish_with_no_links_still_records_run(tmp_path):
    out = scan_feeds.finish(tmp_path, {"reported": [], "dropped": []}, NOW)
    assert out == {"reported": 0, "dropped": 0, "last_run": NOW.isoformat()}
    assert scan_feeds.load_last_run(tmp_path / "state.json") == NOW


def test_corrupt_state_file_is_treated_as_first_run(tmp_path, capsys):
    (tmp_path / "state.json").write_text("{broken")
    assert scan_feeds.load_last_run(tmp_path / "state.json") is None
    assert "not a run-state file" in capsys.readouterr().err


def test_duplicate_link_across_feeds_listed_once(tmp_path):
    xml = atom([("x", "https://same/x", "2026-12-01T00:00:00Z")])
    assert len(run(tmp_path, {"a": xml, "b": xml})["items"]) == 1


def test_coverage_reports_every_source_and_survives_a_crash(tmp_path):
    good = atom([("x", "https://a/x", "2026-12-01T00:00:00Z")])
    sources = [source("good"), source("broken"), source("crash"),
               {"name": "page", "tier": "primary", "kind": "page", "url": "https://example.com"}]

    def fetch(url):
        if url == "feed://crash":
            raise ConnectionResetError("peer reset")
        return feedparser.parse(good if url == "feed://good" else "this is not a feed <<<")

    result = scan_feeds.scan(sources, tmp_path, "today", NOW, fetch=fetch)
    status = {row["source"]: row["status"] for row in result["coverage"]}
    assert status == {"good": "ok", "broken": "error", "crash": "error", "page": "manual"}
    assert "ConnectionResetError" in result["coverage"][2]["note"]


def test_stale_feed_and_per_source_override(tmp_path):
    xml = atom([("x", "https://a/x", "2026-07-28T00:00:00Z")])
    stale = run(tmp_path, {"a": xml})["coverage"][0]
    assert (stale["status"], stale["newest"]) == ("stale", "2026-07-28")
    allowed = run(tmp_path, {"a": xml}, sources=[source("a", stale_days=365)])["coverage"][0]
    assert allowed["status"] == "ok"


def test_items_sorted_newest_first(tmp_path):
    xml = atom([("older", "https://a/1", "2026-11-30T00:00:00Z"), ("newer", "https://a/2", "2026-12-01T00:00:00Z")])
    assert [i["title"] for i in run(tmp_path, {"a": xml})["items"]] == ["newer", "older"]


def test_report_date_is_local(tmp_path):
    result = run(tmp_path, {"a": atom([("x", "https://a/x", "2026-12-01T00:00:00Z")])})
    assert result["report_date"] == NOW.astimezone().date().isoformat()


def test_load_sources_rejects_missing_keys(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps({"sources": [{"name": "x", "kind": "feed"}]}))
    with pytest.raises(SystemExit, match="lacks tier, url"):
        scan_feeds.load_sources(path)


def test_bundled_sources_file_is_valid():
    sources = scan_feeds.load_sources(scan_feeds.DEFAULT_SOURCES)
    assert sources and {s["kind"] for s in sources} <= {"feed", "page"}
    assert len({s["name"] for s in sources}) == len(sources)


def test_cli_rejects_bad_window(tmp_path, capsys):
    with pytest.raises(SystemExit):
        scan_feeds.main(["--state-dir", str(tmp_path), "scan", "--window", "2w"])
    assert "window must be" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["SSL_CERT_FILE", "SSL_CERT_DIR"])
def test_trust_env_rejects_missing_path(tmp_path, name):
    missing = str(tmp_path / "absent")
    with pytest.raises(SystemExit, match=f"{name}={missing} does not exist"):
        scan_feeds.check_trust_env({name: missing})


def test_trust_env_accepts_existing_paths_and_unset(tmp_path):
    bundle = tmp_path / "ca.pem"
    bundle.write_text("")
    scan_feeds.check_trust_env({"SSL_CERT_FILE": str(bundle), "SSL_CERT_DIR": str(tmp_path)})
    scan_feeds.check_trust_env({})
    scan_feeds.check_trust_env({"SSL_CERT_FILE": ""})


def test_cli_scan_refuses_missing_cert_file(tmp_path, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "absent.pem"))
    with pytest.raises(SystemExit, match="does not exist"):
        scan_feeds.main(["--state-dir", str(tmp_path), "scan"])


def test_cli_finish_round_trip(tmp_path, capsys):
    scan_feeds.main(["--state-dir", str(tmp_path), "finish", "--reported", "https://a/1", "--dropped", "https://a/2"])
    out = json.loads(capsys.readouterr().out)
    assert (out["reported"], out["dropped"]) == (1, 1)
    records = [json.loads(line) for line in (tmp_path / "seen.jsonl").read_text().splitlines()]
    assert [(r["link"], r["verdict"]) for r in records] == [("https://a/1", "reported"), ("https://a/2", "dropped")]
