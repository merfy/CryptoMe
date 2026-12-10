"""Lightweight history index and run-over-run diff engine for Momentum Scanner.

Avoids re-parsing every historical JSON snapshot on each `/history` request,
and provides per-run change summaries, per-candidate streak/delta metadata,
and a 24-hour recently-removed list.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from projects.momentum_scanner.config import settings
from projects.momentum_scanner.services.scan_service import ScanResult

INDEX_VERSION = 1
MAX_INDEX_ENTRIES = 1000
NEW_WINDOW_SECONDS = 3600
REMOVED_WINDOW_SECONDS = 86400


def _parse_utc_ts(value: str | None) -> float | None:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            if len(text) == 18 and "T" in text and ":" not in text:
                dt = datetime.strptime(text, "%Y-%m-%dT%H%M%SZ").replace(tzinfo=timezone.utc)
                return dt.timestamp()
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


def _entry_sort_key(entry: dict[str, Any]) -> str:
    return str(entry.get("end_utc") or entry.get("scan_started_utc") or entry.get("stamp") or "")


def _entry_from_result(stamp: str, result: ScanResult) -> dict[str, Any]:
    strong_symbols: list[str] = []
    watch_symbols: list[str] = []
    candidates: dict[str, dict[str, Any]] = {}

    for idx, c in enumerate(result.candidates, start=1):
        if c.tier == settings.TIER_STRONG:
            strong_symbols.append(c.symbol)
        elif c.tier == settings.TIER_WATCH:
            watch_symbols.append(c.symbol)
        candidates[c.symbol] = {
            "name": c.name,
            "tier": c.tier,
            "score": c.score,
            "score_text": c.score_text,
            "rank": idx,
            "price": c.price,
            "change_24h_pct": c.change_24h_pct,
            "blocking_veto_codes": list(c.blocking_veto_codes),
        }

    return {
        "stamp": stamp,
        "end_utc": result.end_utc,
        "scan_started_utc": result.scan_started_utc,
        "scanned_symbols": result.scanned_symbols,
        "full_computed": result.full_computed,
        "strong_count": result.strong_count,
        "watch_count": result.watch_count,
        "data_issue_count": result.data_issue_count,
        "btc_change_24h_pct": result.btc_change_24h_pct,
        "duration_seconds": result.duration_seconds,
        "no_data": result.no_data,
        "strong_symbols": strong_symbols,
        "watch_symbols": watch_symbols,
        "candidates": candidates,
    }


def _index_path(data_dir: Path) -> Path:
    return Path(data_dir) / "history" / "index.json"


def _write_index_atomic(path: Path, entries_desc: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": INDEX_VERSION,
        "entries": entries_desc[:MAX_INDEX_ENTRIES],
    }
    fd, tmp_name = tempfile.mkstemp(prefix=".index_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _read_raw_index(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or raw.get("version") != INDEX_VERSION:
            return {}
        entries = raw.get("entries")
        if not isinstance(entries, list):
            return {}
        by_stamp: dict[str, dict[str, Any]] = {}
        for item in entries:
            if isinstance(item, dict) and isinstance(item.get("stamp"), str):
                by_stamp[item["stamp"]] = item
        return by_stamp
    except Exception:
        return {}


def update_history_index(data_dir: Path, stamp: str, result: ScanResult) -> None:
    """Incrementally upsert one scan entry into `<data_dir>/history/index.json`."""
    path = _index_path(data_dir)
    by_stamp = _read_raw_index(path)
    by_stamp[stamp] = _entry_from_result(stamp, result)
    entries = sorted(by_stamp.values(), key=_entry_sort_key, reverse=True)[:MAX_INDEX_ENTRIES]
    _write_index_atomic(path, entries)


def load_or_sync_history_index(data_dir: Path) -> list[dict[str, Any]]:
    """Load `<data_dir>/history/index.json`, incrementally syncing any missing/deleted snapshots."""
    from projects.momentum_scanner.store import snapshot

    base = Path(data_dir)
    files = snapshot.list_history(base)
    disk_by_stamp = {p.stem: p for p in files}
    idx_path = _index_path(base)
    by_stamp = _read_raw_index(idx_path)

    dirty = False
    # Drop entries whose underlying snapshot file no longer exists
    for stamp in list(by_stamp.keys()):
        if stamp not in disk_by_stamp:
            del by_stamp[stamp]
            dirty = True

    # Parse only snapshots missing from index
    for stamp, fpath in disk_by_stamp.items():
        if stamp in by_stamp:
            continue
        try:
            res = snapshot.read_snapshot(fpath)
            by_stamp[stamp] = _entry_from_result(stamp, res)
            dirty = True
        except Exception:
            continue

    entries = sorted(by_stamp.values(), key=_entry_sort_key, reverse=True)[:MAX_INDEX_ENTRIES]
    if dirty or (entries and not idx_path.is_file()):
        try:
            _write_index_atomic(idx_path, entries)
        except Exception:
            pass
    return entries


def _tracked_tier_map(entry: dict[str, Any]) -> dict[str, str]:
    cands = entry.get("candidates") or {}
    tiered = {
        sym: str(info.get("tier") or "")
        for sym, info in cands.items()
        if info.get("tier") in (settings.TIER_STRONG, settings.TIER_WATCH)
    }
    if tiered:
        return tiered
    return {sym: str(info.get("tier") or "") for sym, info in cands.items()}


def _compute_pair_diff(
    curr_entry: dict[str, Any], prev_entry: dict[str, Any] | None
) -> dict[str, Any]:
    if prev_entry is None:
        return {
            "has_change": False,
            "added": [],
            "removed": [],
            "upgraded": [],
            "downgraded": [],
        }
    curr_map = _tracked_tier_map(curr_entry)
    prev_map = _tracked_tier_map(prev_entry)
    added = [s for s in curr_map if s not in prev_map]
    removed = [s for s in prev_map if s not in curr_map]
    upgraded = [
        s
        for s in curr_map
        if s in prev_map
        and prev_map[s] != settings.TIER_STRONG
        and curr_map[s] == settings.TIER_STRONG
    ]
    downgraded = [
        s
        for s in curr_map
        if s in prev_map
        and prev_map[s] == settings.TIER_STRONG
        and curr_map[s] != settings.TIER_STRONG
    ]
    has_change = bool(added or removed or upgraded or downgraded)
    return {
        "has_change": has_change,
        "added": added,
        "removed": removed,
        "upgraded": upgraded,
        "downgraded": downgraded,
    }


def annotate_history_diffs(entries_desc: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return lightweight history items (newest-first) enriched with per-run diff metadata."""
    chronological = list(reversed(entries_desc))
    out_asc: list[dict[str, Any]] = []
    prev: dict[str, Any] | None = None
    for entry in chronological:
        diff = _compute_pair_diff(entry, prev)
        out_asc.append(
            {
                "stamp": entry["stamp"],
                "end_utc": entry.get("end_utc"),
                "scan_started_utc": entry.get("scan_started_utc") or "",
                "scanned_symbols": entry.get("scanned_symbols", 0),
                "full_computed": entry.get("full_computed", 0),
                "strong_count": entry.get("strong_count", 0),
                "watch_count": entry.get("watch_count", 0),
                "data_issue_count": entry.get("data_issue_count", 0),
                "btc_change_24h_pct": entry.get("btc_change_24h_pct"),
                "duration_seconds": entry.get("duration_seconds"),
                "no_data": bool(entry.get("no_data", False)),
                "strong_symbols": list(entry.get("strong_symbols") or []),
                "watch_symbols": list(entry.get("watch_symbols") or []),
                "has_change": diff["has_change"],
                "added_count": len(diff["added"]),
                "removed_count": len(diff["removed"]),
                "upgraded_count": len(diff["upgraded"]),
                "downgraded_count": len(diff["downgraded"]),
                "added_symbols": diff["added"],
                "removed_symbols": diff["removed"],
                "upgraded_symbols": diff["upgraded"],
                "downgraded_symbols": diff["downgraded"],
            }
        )
        prev = entry
    out_asc.reverse()
    return out_asc


def build_scan_diff(
    entries_desc: list[dict[str, Any]],
    target_stamp: str | None,
    current_result: ScanResult,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Compute run-level diff, per-candidate delta metadata, and 24h recently-removed list."""
    target_idx: int | None = None
    if target_stamp:
        for i, entry in enumerate(entries_desc):
            if entry.get("stamp") == target_stamp:
                target_idx = i
                break
    elif entries_desc:
        target_idx = 0

    if target_idx is not None:
        curr_entry = entries_desc[target_idx]
        older_entries = entries_desc[target_idx + 1 :]
    else:
        curr_entry = _entry_from_result(target_stamp or "latest", current_result)
        older_entries = entries_desc

    prev_entry = older_entries[0] if older_entries else None
    pair = _compute_pair_diff(curr_entry, prev_entry)

    # Unchanged streak count
    curr_map = _tracked_tier_map(curr_entry)
    unchanged_streak = 1
    unchanged_since_utc = curr_entry.get("end_utc") or curr_entry.get("scan_started_utc")
    for older in older_entries:
        if _tracked_tier_map(older) == curr_map:
            unchanged_streak += 1
            unchanged_since_utc = older.get("end_utc") or older.get("scan_started_utc")
        else:
            break

    run_diff = {
        "has_change": pair["has_change"],
        "unchanged_streak_runs": 0 if pair["has_change"] else unchanged_streak,
        "unchanged_since_utc": None if pair["has_change"] else unchanged_since_utc,
        "added": pair["added"],
        "removed": pair["removed"],
        "upgraded": pair["upgraded"],
        "downgraded": pair["downgraded"],
        "prev_stamp": prev_entry["stamp"] if prev_entry else None,
    }

    # Per-candidate delta & streak metadata
    curr_ts = _parse_utc_ts(
        current_result.end_utc or current_result.scan_started_utc or curr_entry.get("stamp")
    )
    prev_cands = (prev_entry.get("candidates") or {}) if prev_entry else {}
    candidate_deltas: dict[str, dict[str, Any]] = {}

    for idx, cand in enumerate(current_result.candidates, start=1):
        sym = cand.symbol
        streak_runs = 1
        first_seen_utc = current_result.end_utc or current_result.scan_started_utc or None
        first_seen_price: float | None = cand.price if cand.price > 0 else None
        broke_before_oldest = False

        for older in older_entries:
            older_cands = older.get("candidates") or {}
            if sym in older_cands:
                streak_runs += 1
                first_seen_utc = older.get("end_utc") or older.get("scan_started_utc") or first_seen_utc
                p_val = older_cands[sym].get("price")
                if isinstance(p_val, (int, float)) and p_val > 0:
                    first_seen_price = float(p_val)
            else:
                broke_before_oldest = True
                break

        since_entry_pct: float | None = None
        if first_seen_price and first_seen_price > 0 and cand.price > 0:
            since_entry_pct = round((cand.price - first_seen_price) / first_seen_price * 100.0, 2)

        is_new_run = prev_entry is not None and sym not in prev_cands
        first_ts = _parse_utc_ts(first_seen_utc)
        is_new_1h = bool(
            is_new_run
            or (
                broke_before_oldest
                and curr_ts is not None
                and first_ts is not None
                and 0 <= (curr_ts - first_ts) <= NEW_WINDOW_SECONDS
            )
        )

        prev_info = prev_cands.get(sym)
        rank_delta: int | None = None
        prev_score_text: str | None = None
        tier_change: str | None = None
        if prev_info:
            prev_rank = prev_info.get("rank")
            if isinstance(prev_rank, int):
                rank_delta = prev_rank - idx
            p_score_text = prev_info.get("score_text")
            if isinstance(p_score_text, str) and p_score_text != cand.score_text:
                prev_score_text = p_score_text
            p_tier = prev_info.get("tier")
            if p_tier != settings.TIER_STRONG and cand.tier == settings.TIER_STRONG:
                tier_change = "upgraded"
            elif p_tier == settings.TIER_STRONG and cand.tier != settings.TIER_STRONG:
                tier_change = "downgraded"

        candidate_deltas[sym] = {
            "streak_runs": streak_runs,
            "first_seen_utc": first_seen_utc,
            "first_seen_price": first_seen_price,
            "since_entry_pct": since_entry_pct,
            "is_new_run": is_new_run,
            "is_new_1h": is_new_1h,
            "rank_delta": rank_delta,
            "prev_score_text": prev_score_text,
            "tier_change": tier_change,
        }

    # 24h recently-removed list (deduplicated, newest removal first)
    current_symbols = {c.symbol for c in current_result.candidates}
    seen_removed: set[str] = set()
    recently_removed: list[dict[str, Any]] = []

    for i, older in enumerate(older_entries):
        if len(recently_removed) >= 20:
            break
        older_ts = _parse_utc_ts(older.get("end_utc") or older.get("scan_started_utc") or older.get("stamp"))
        if curr_ts is not None and older_ts is not None and (curr_ts - older_ts) > REMOVED_WINDOW_SECONDS:
            break
        if curr_ts is None and i >= 96:
            break

        next_entry = curr_entry if i == 0 else older_entries[i - 1]
        removed_at_utc = next_entry.get("end_utc") or next_entry.get("scan_started_utc")
        older_cands = older.get("candidates") or {}

        for sym, info in older_cands.items():
            if len(recently_removed) >= 20:
                break
            if sym in current_symbols or sym in seen_removed:
                continue
            tier = info.get("tier")
            if tier not in (settings.TIER_STRONG, settings.TIER_WATCH):
                continue
            seen_removed.add(sym)
            blocking = list(info.get("blocking_veto_codes") or [])
            last_chg = info.get("change_24h_pct")
            if blocking:
                reason_code = "vetoed"
            elif isinstance(last_chg, (int, float)) and last_chg < 12.0:
                reason_code = "momentum_faded"
            else:
                reason_code = "dropped_screen"
            recently_removed.append(
                {
                    "symbol": sym,
                    "name": info.get("name") or sym,
                    "last_tier": tier,
                    "last_score_text": info.get("score_text") or "",
                    "last_price": info.get("price"),
                    "last_change_24h_pct": last_chg,
                    "removed_at_utc": removed_at_utc,
                    "last_blocking_veto_codes": blocking,
                    "reason_code": reason_code,
                }
            )

    return run_diff, candidate_deltas, recently_removed
