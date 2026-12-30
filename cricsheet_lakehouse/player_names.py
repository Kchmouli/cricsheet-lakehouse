"""Verified local full-name registry keyed by Cricsheet player_id.

Cricsheet registers store abbreviated scorecard names (e.g. "GJ Maxwell") plus
external IDs (key_cricinfo, key_cricketarchive). This module loads, validates,
and optionally seeds an ignored local `data/player-names.json` mapping each
player_id to a verified full display name and HTTPS source URL (for example,
Wikidata CC0 items matched via P2697/P2698 and checked for name consistency).
"""

import argparse
import csv
import json
import re
import sqlite3
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from pathlib import Path

WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
USER_AGENT = "cricsheet-lakehouse/0.7.1 (https://github.com/Kchmouli/cricsheet-lakehouse)"
_DISAMBIG_RE = re.compile(r"\s*\([^)]*\)\s*$")
_NON_ALPHA_RE = re.compile(r"[^a-z]+")


def _norm_tokens(text):
    folded = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii")
    cleaned = _DISAMBIG_RE.sub("", folded).strip().lower()
    return [t for t in _NON_ALPHA_RE.split(cleaned) if t]


def clean_display_name(raw):
    """Strip parenthetical disambiguators like '(cricketer)' and tidy whitespace."""
    return " ".join(_DISAMBIG_RE.sub("", str(raw or "")).split())


def is_valid_https_url(url):
    if not isinstance(url, str) or not url.strip():
        return False
    parsed = urllib.parse.urlparse(url.strip())
    return parsed.scheme == "https" and bool(parsed.netloc)


def name_matches_cricsheet(cricsheet_name, full_name):
    """Check that a proposed full name is consistent with Cricsheet's recorded name.

    Prevents mismatched external IDs from attaching a different player's name:
    - Requires a non-empty full name with at least one matching surname token.
    - When Cricsheet uses leading initials (e.g. 'GJ Maxwell', 'ADS Fletcher'),
      requires the first word of full_name to start with the first initial.
    - When Cricsheet already uses a full first name (e.g. 'Shafali Verma'),
      requires the first token to match (or start with the same prefix).
    """
    c_raw = " ".join(str(cricsheet_name or "").split())
    f_raw = clean_display_name(full_name)
    if not c_raw or not f_raw:
        return False
    c_tokens = _norm_tokens(c_raw)
    f_tokens = _norm_tokens(f_raw)
    if not c_tokens or not f_tokens:
        return False
    if c_tokens == f_tokens:
        return True
    # Surname check: Cricsheet's final token (e.g. "maxwell", "kapp", "dussen") must appear in full_name.
    c_last = c_tokens[-1]
    if c_last not in f_tokens:
        return False
    # If Cricsheet has only a single token, surname match suffices.
    if len(c_tokens) == 1:
        return True
    # Distinguish uppercase initials ("GJ", "ADS", "M") from spelled-out first names ("Shafali", "virat").
    first_raw = c_raw.split()[0]
    first_letters = re.sub(r"[^A-Za-z]", "", first_raw)
    is_initials = bool(first_letters) and first_letters.isupper() and len(first_letters) <= 4
    if is_initials:
        # For 1-2 initials (e.g. 'GJ Maxwell', 'M Kapp'), require the first initial to match.
        # For 3-4 initials (e.g. Sri Lankan 'GWHM Perera' -> 'Hasini Perera'), any recorded
        # initial may correspond to the player's commonly used given name.
        pre_surname = f_tokens[:-1] if f_tokens[-1] == c_last else f_tokens
        if len(first_letters) >= 3:
            allowed = set(first_letters.lower())
            return any(tok and tok[0] in allowed for tok in pre_surname)
        initial = first_letters[0].lower()
        return any(tok.startswith(initial) for tok in pre_surname)
    # Spelled-out given name: first token should match or share a prefix (e.g. Tom/Thomas, Ben/Benjamin).
    c_first = c_tokens[0]
    return any(
        tok == c_first or (len(c_first) >= 3 and (tok.startswith(c_first) or c_first.startswith(tok)))
        for tok in f_tokens
    )


def validate_entry(player_id, entry):
    if not isinstance(player_id, str) or not player_id.strip():
        raise ValueError("player_id must be a non-empty string")
    if not isinstance(entry, dict):
        raise ValueError(f"Invalid player name entry for {player_id}")
    cricsheet_name = str(entry.get("cricsheet_name", "")).strip()
    full_name = clean_display_name(entry.get("full_name", ""))
    source = str(entry.get("source", "")).strip()
    if not cricsheet_name or not full_name:
        raise ValueError(f"Missing cricsheet_name or full_name for {player_id}")
    if not is_valid_https_url(source):
        raise ValueError(f"Player name entry for {player_id} requires an https:// source URL")
    if not name_matches_cricsheet(cricsheet_name, full_name):
        raise ValueError(
            f"Full name '{full_name}' is not consistent with Cricsheet name '{cricsheet_name}' for {player_id}"
        )
    return {
        "cricsheet_name": cricsheet_name,
        "full_name": full_name,
        "source": source,
    }


def load_player_names(path=Path("data/player-names.json")):
    """Load and validate local verified player names; returns {} if the file does not exist."""
    path = Path(path)
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return {pid: validate_entry(pid, entry) for pid, entry in raw.items()}


def resolve_name(cricsheet_name, player_id=None, verified_names=None, used=None):
    """Return verified full_name for player_id when available and consistent, else cricsheet_name."""
    if player_id and verified_names and player_id in verified_names:
        entry = validate_entry(player_id, verified_names[player_id])
        if name_matches_cricsheet(cricsheet_name, entry["full_name"]):
            if used is not None:
                used[player_id] = entry
            return entry["full_name"]
    return cricsheet_name


def unambiguous_display_map(verified_names):
    """Build {cricsheet_name: full_name} only where a Cricsheet label maps uniquely."""
    by_label = {}
    for entry in (verified_names or {}).values():
        cname = entry["cricsheet_name"]
        fname = entry["full_name"]
        if cname == fname:
            continue
        by_label.setdefault(cname, set()).add(fname)
    return {cname: next(iter(fnames)) for cname, fnames in by_label.items() if len(fnames) == 1}


def match_display_map(db, match_ids, verified_names):
    """Build exact {cricsheet_name: (full_name, player_id)} for players in the given match IDs."""
    ids = [str(m) for m in match_ids if m]
    if not ids or not verified_names:
        return {}
    placeholders = ",".join("?" for _ in ids)
    rows = db.execute(
        f"SELECT DISTINCT player_id, player FROM figures WHERE match_id IN ({placeholders})",
        tuple(ids),
    ).fetchall()
    candidates = {}
    for pid, raw in rows:
        full = resolve_name(raw, pid, verified_names)
        # An unverified namesake is still evidence that the label is ambiguous.
        candidates.setdefault(raw, set()).add((full, pid))
    result = {}
    for raw, pairs in candidates.items():
        if len(pairs) == 1:
            full, pid = next(iter(pairs))
            if full != raw:
                result[raw] = (full, pid)
    return result


def replace_display_names(text, name_map, verified_names=None, used=None):
    """Replace whole-token Cricsheet player labels with verified full names."""
    if not isinstance(text, str) or not text or not name_map:
        return text
    out = text
    for raw in sorted(name_map, key=len, reverse=True):
        val = name_map[raw]
        full, pid = val if isinstance(val, tuple) else (val, None)
        if not raw or not full or raw == full or raw not in out:
            continue
        pattern = re.compile(r"(?<![A-Za-z])" + re.escape(raw) + r"(?![A-Za-z])")
        updated, count = pattern.subn(full, out)
        if count:
            out = updated
            if used is not None and pid and verified_names and pid in verified_names:
                used[pid] = validate_entry(pid, verified_names[pid])
    return out


def apply_to_daily_picks(db, picks, verified_names, *, strict=False):
    """Replace player display names in daily Idea picks using verified names (fallback: Cricsheet)."""
    if not verified_names or not picks:
        return picks
    fallback_map = {} if strict else unambiguous_display_map(verified_names)
    for item in picks:
        mids = set()
        if item.get("kind") in ("critical", "match", "milestone", "bowling", "archive", "discovery") and item.get("subject"):
            mids.add(str(item["subject"]))
        if item.get("match_id"):
            mids.add(str(item["match_id"]))
        for m in item.get("matches") or ():
            mids.add(str(m))
        for ev in item.get("evidence") or ():
            if isinstance(ev, dict) and ev.get("match_id"):
                mids.add(str(ev["match_id"]))
        cmap = match_display_map(db, mids, verified_names) if mids else {}
        if item.get("player_id") and item.get("player"):
            full = resolve_name(item["player"], item["player_id"], verified_names)
            if full != item["player"] and not strict:
                cmap[item["player"]] = (full, item["player_id"])
            item["player"] = full
        merged_map = {**fallback_map, **cmap}
        for field in ("headline", "summary", "why_selected", "angle"):
            if item.get(field):
                item[field] = replace_display_names(item[field], merged_map)
        thread = item.get("deep_thread")
        if isinstance(thread, dict) and isinstance(thread.get("cards"), list):
            for card in thread["cards"]:
                for field in ("title", "body"):
                    if card.get(field):
                        card[field] = replace_display_names(card[field], merged_map)
    return picks


def latest_people_csv(root=Path("data")):
    """Return the newest local Cricsheet register people.csv, or None if absent."""
    candidates = sorted((Path(root) / "registers").glob("*/people.csv"))
    return candidates[-1] if candidates else None


def read_people_register(people_csv):
    """Read people.csv into dict[player_id] -> row dict."""
    rows = {}
    with Path(people_csv).open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            pid = (row.get("identifier") or "").strip()
            if pid:
                rows[pid] = row
    return rows


def _sparql_csv(query, timeout=45, retries=3):
    body = urllib.parse.urlencode({"query": query}).encode("utf-8")
    last_err = None
    for attempt in range(retries):
        req = urllib.request.Request(
            WIKIDATA_SPARQL,
            data=body,
            method="POST",
            headers={
                "Accept": "text/csv",
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                text = resp.read().decode("utf-8")
            return list(csv.DictReader(text.splitlines()))
        except (OSError, urllib.error.URLError) as exc:
            last_err = exc
            if attempt + 1 < retries:
                time.sleep(2.0 * (attempt + 1))
    raise last_err


def fetch_wikidata_map(keys, prop="P2697", *, batch_size=250, timeout=45, pause=0.35):
    """Query Wikidata CC0 in polite bounded POST/CSV batches with retry."""
    safe_keys = sorted({k.strip() for k in keys if k and '"' not in k and "\\" not in k})
    mapping = {}
    for idx, start in enumerate(range(0, len(safe_keys), batch_size)):
        if idx > 0 and pause:
            time.sleep(pause)
        chunk = safe_keys[start : start + batch_size]
        vals = " ".join(f'"{k}"' for k in chunk)
        query = (
            "SELECT ?item ?itemLabel ?ext WHERE { "
            f"VALUES ?ext {{ {vals} }} "
            f"?item wdt:{prop} ?ext . "
            "?item rdfs:label ?itemLabel . "
            'FILTER(LANG(?itemLabel) = "en") '
            "}"
        )
        for row in _sparql_csv(query, timeout=timeout):
            ext = (row.get("ext") or "").strip()
            label = clean_display_name(row.get("itemLabel") or "")
            item_url = (row.get("item") or "").strip()
            if item_url.startswith("http://www.wikidata.org/entity/"):
                item_url = "https://www.wikidata.org/wiki/" + item_url.rsplit("/", 1)[-1]
            elif item_url.startswith("https://www.wikidata.org/entity/"):
                item_url = "https://www.wikidata.org/wiki/" + item_url.rsplit("/", 1)[-1]
            if ext and label and is_valid_https_url(item_url):
                prev = mapping.get(ext)
                if prev is None or len(label) > len(prev[0]):
                    mapping[ext] = (label, item_url)
    return mapping


def merge_register_with_wikidata(register_rows, cricinfo_map, cricketarchive_map=None, existing=None):
    """Pure matching function joining people.csv rows against Wikidata ID maps."""
    cricketarchive_map = cricketarchive_map or {}
    merged = dict(existing or {})
    stats = {
        "register_players": len(register_rows),
        "preserved_existing": 0,
        "matched_external_id": 0,
        "accepted": 0,
        "rejected_mismatch": 0,
    }
    for pid, row in sorted(register_rows.items()):
        if pid in merged:
            stats["preserved_existing"] += 1
            continue
        cname = (row.get("name") or row.get("unique_name") or "").strip()
        if not cname:
            continue
        candidate = None
        for col in ("key_cricinfo", "key_cricinfo_2", "key_cricinfo_3"):
            key = (row.get(col) or "").strip()
            if key and key in cricinfo_map:
                candidate = cricinfo_map[key]
                break
        if candidate is None:
            for col in ("key_cricketarchive", "key_cricketarchive_2"):
                key = (row.get(col) or "").strip()
                if key and key in cricketarchive_map:
                    candidate = cricketarchive_map[key]
                    break
        if candidate is None:
            continue
        stats["matched_external_id"] += 1
        full_name, source = candidate
        if not name_matches_cricsheet(cname, full_name):
            stats["rejected_mismatch"] += 1
            continue
        merged[pid] = {
            "cricsheet_name": cname,
            "full_name": full_name,
            "source": source,
        }
        stats["accepted"] += 1
    stats["total_entries"] = len(merged)
    return merged, stats


def _save_names(out, entries):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(
        json.dumps(dict(sorted(entries.items())), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    tmp.replace(out)


def _select_target_pids(root, register_rows, *, match_ids=(), limit_players=None):
    if match_ids:
        db_path = Path(root) / "analytics.sqlite"
        if not db_path.is_file():
            raise ValueError(f"Catalog database required for --match-id: {db_path}")
        placeholders = ",".join("?" for _ in match_ids)
        with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            pids = [
                r[0]
                for r in db.execute(
                    f"SELECT DISTINCT player_id FROM figures WHERE match_id IN ({placeholders})",
                    tuple(match_ids),
                ).fetchall()
                if r[0] in register_rows
            ]
        return pids
    db_path = Path(root) / "analytics.sqlite"
    if db_path.is_file():
        with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            pids = [
                r[0]
                for r in db.execute(
                    """SELECT player_id FROM figures
                       GROUP BY player_id
                       ORDER BY COUNT(DISTINCT match_id) DESC, player_id"""
                ).fetchall()
                if r[0] in register_rows
            ]
    else:
        pids = sorted(register_rows)
    if limit_players is not None:
        pids = pids[:limit_players]
    return pids


def sync_wikidata(
    root=Path("data"),
    out=None,
    *,
    include_cricketarchive=True,
    match_ids=(),
    limit_players=None,
    chunk_players=500,
    timeout=45,
):
    """Populate or resume data/player-names.json from Wikidata CC0 joined to local people.csv."""
    root = Path(root)
    out = Path(out) if out else root / "player-names.json"
    people_csv = latest_people_csv(root)
    if not people_csv:
        raise ValueError(f"No people.csv found under {root / 'registers'}")
    register_rows = read_people_register(people_csv)
    merged = load_player_names(out)
    target_pids = _select_target_pids(
        root, register_rows, match_ids=match_ids, limit_players=limit_players
    )
    pending_pids = [pid for pid in target_pids if pid not in merged]
    totals = {
        "target_players": len(target_pids),
        "preserved_existing": len(target_pids) - len(pending_pids),
        "matched_external_id": 0,
        "accepted": 0,
        "rejected_mismatch": 0,
    }
    for start in range(0, len(pending_pids), chunk_players):
        sub_pids = pending_pids[start : start + chunk_players]
        sub_rows = {pid: register_rows[pid] for pid in sub_pids}
        cricinfo_keys = {
            (row.get(col) or "").strip()
            for row in sub_rows.values()
            for col in ("key_cricinfo", "key_cricinfo_2", "key_cricinfo_3")
            if (row.get(col) or "").strip()
        }
        cricinfo_map = fetch_wikidata_map(cricinfo_keys, "P2697", timeout=timeout) if cricinfo_keys else {}
        ca_map = {}
        if include_cricketarchive:
            ca_keys = {
                (row.get(col) or "").strip()
                for row in sub_rows.values()
                if not any(
                    (row.get(ci) or "").strip() in cricinfo_map
                    for ci in ("key_cricinfo", "key_cricinfo_2", "key_cricinfo_3")
                )
                for col in ("key_cricketarchive", "key_cricketarchive_2")
                if (row.get(col) or "").strip()
            }
            if ca_keys:
                ca_map = fetch_wikidata_map(ca_keys, "P2698", timeout=timeout)
        merged, chunk_stats = merge_register_with_wikidata(
            sub_rows, cricinfo_map, ca_map, existing=merged
        )
        totals["matched_external_id"] += chunk_stats["matched_external_id"]
        totals["accepted"] += chunk_stats["accepted"]
        totals["rejected_mismatch"] += chunk_stats["rejected_mismatch"]
        _save_names(out, merged)
    if not out.exists():
        _save_names(out, merged)
    totals["total_entries"] = len(merged)
    totals["people_csv"] = str(people_csv)
    totals["output"] = str(out)
    return totals


def lookup_match_players(root, match_id):
    """Show resolved vs missing full names for players in a catalog match."""
    root = Path(root)
    names = load_player_names(root / "player-names.json")
    people_csv = latest_people_csv(root)
    reg = read_people_register(people_csv) if people_csv else {}
    with closing(sqlite3.connect((root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(
            """SELECT DISTINCT player_id, player, team, MAX(runs), MAX(wickets)
               FROM figures WHERE match_id=?
               GROUP BY player_id, player, team
               ORDER BY MAX(runs) DESC, MAX(wickets) DESC, player""",
            (match_id,),
        ).fetchall()
    out = []
    for pid, cname, team, runs, wkts in rows:
        entry = names.get(pid)
        r = reg.get(pid, {})
        out.append(
            {
                "player_id": pid,
                "cricsheet_name": cname,
                "team": team,
                "full_name": entry["full_name"] if entry else None,
                "source": entry["source"] if entry else None,
                "key_cricinfo": (r.get("key_cricinfo") or "").strip() or None,
                "key_bigbash": (r.get("key_bigbash") or "").strip() or None,
            }
        )
    return out


def add_entry(root, player_id, full_name, source, *, out=None):
    """Validate and save one verified player name entry into data/player-names.json."""
    root = Path(root)
    out = Path(out) if out else root / "player-names.json"
    people_csv = latest_people_csv(root)
    if not people_csv:
        raise ValueError(f"No people.csv found under {root / 'registers'}")
    reg = read_people_register(people_csv)
    if player_id not in reg:
        raise ValueError(f"Unknown Cricsheet player_id: {player_id}")
    cname = (reg[player_id].get("name") or reg[player_id].get("unique_name") or "").strip()
    entry = validate_entry(
        player_id,
        {"cricsheet_name": cname, "full_name": full_name, "source": source},
    )
    existing = load_player_names(out)
    existing[player_id] = entry
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dict(sorted(existing.items())), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {player_id: entry}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    ps = sub.add_parser("sync", help="Seed data/player-names.json from Wikidata CC0 via people.csv IDs")
    ps.add_argument("--root", type=Path, default=Path("data"))
    ps.add_argument("--out", type=Path)
    ps.add_argument("--match-id", action="append", default=[], help="Sync only players in the given match ID(s)")
    ps.add_argument("--limit", type=int, help="Limit to the top N most-capped catalog players")
    ps.add_argument("--no-cricketarchive", action="store_true")

    pl = sub.add_parser("lookup", help="Inspect verified vs missing player names for a match")
    pl.add_argument("match_id")
    pl.add_argument("--root", type=Path, default=Path("data"))

    pa = sub.add_parser("add", help="Add or update one verified player name entry")
    pa.add_argument("player_id")
    pa.add_argument("full_name")
    pa.add_argument("--source", required=True, help="Verified HTTPS source URL")
    pa.add_argument("--root", type=Path, default=Path("data"))
    pa.add_argument("--out", type=Path)

    args = p.parse_args(argv)
    try:
        if args.cmd == "sync":
            res = sync_wikidata(
                args.root,
                args.out,
                include_cricketarchive=not args.no_cricketarchive,
                match_ids=args.match_id,
                limit_players=args.limit,
            )
        elif args.cmd == "lookup":
            res = lookup_match_players(args.root, args.match_id)
        else:
            res = add_entry(args.root, args.player_id, args.full_name, args.source, out=args.out)
        print(json.dumps(res, indent=2, ensure_ascii=False))
    except (OSError, ValueError, sqlite3.Error, urllib.error.URLError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
