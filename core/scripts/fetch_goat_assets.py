#!/usr/bin/env python3
"""Fetch, verify, and index 2005.04 GOAT Format assets for ygo-goat-ai.

Uses Python 3 standard library only (zero external pip dependencies required)
so it can run out-of-the-box in bare Python environments during Phase 0-A/0-B.

Key capabilities:
  - Clone/update manifest repositories (edo9300/ygopro-core with submodules,
    ProjectIgnis/BabelCDB, ProjectIgnis/CardScripts, ProjectIgnis/LFLists).
  - Verify presence and pinned SHA-256 digests (--verify-only).
  - Build deterministic official .ydk passcode -> GOAT pre-errata ID mapping
    from GOAT.lflist.conf + goat-entries.cdb + cards.cdb (+ optional script
    coverage check against CardScripts/) (--build-id-map).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

# Standard Yu-Gi-Oh! card type bitflags (ocgapi_constants.h / constant.lua)
TYPE_MONSTER = 0x1
TYPE_NORMAL = 0x10
TYPE_EFFECT = 0x20

DEFAULT_SCRIPT_SEARCH_ORDER: tuple[str, ...] = (
    "goat",
    "pre-errata",
    "official",
    "unofficial",
    ".",
)


def repo_root() -> Path:
    """Resolve repository root relative to core/scripts/fetch_goat_assets.py."""
    return Path(__file__).resolve().parents[2]


def sha256_file(path: Path) -> str:
    """Return lowercase hex SHA-256 digest of a file."""
    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _parse_yaml_scalar(raw: str) -> Any:
    """Parse a scalar value from our simple YAML manifest format."""
    value = raw.strip()
    if not value or value in ("null", "~"):
        return None
    if value == "true":
        return True
    if value == "false":
        return False
    if (value.startswith('"') and value.endswith('"')) or (
        value.startswith("'") and value.endswith("'")
    ):
        return value[1:-1]
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    return value


def _strip_yaml_comment(line: str) -> str:
    """Strip unquoted '#' comments from a YAML line."""
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            return line[:idx]
    return line


def _load_manifest_stdlib(text: str) -> dict[str, Any]:
    """Minimal stdlib YAML loader tailored for assets_manifest.yaml."""
    result: dict[str, Any] = {}
    current_section: str | None = None
    current_item: dict[str, Any] | None = None
    current_list_key: str | None = None

    for raw_line in text.splitlines():
        cleaned = _strip_yaml_comment(raw_line).rstrip()
        if not cleaned.strip():
            continue

        indent = len(cleaned) - len(cleaned.lstrip(" "))
        stripped = cleaned.strip()

        if indent == 0:
            current_item = None
            current_list_key = None
            key, _, val = stripped.partition(":")
            key = key.strip()
            val = val.strip()
            if val:
                result[key] = _parse_yaml_scalar(val)
                current_section = None
            else:
                result[key] = []
                current_section = key
            continue

        if current_section is None:
            continue

        if indent == 2 and stripped.startswith("- "):
            current_list_key = None
            current_item = {}
            result[current_section].append(current_item)
            rest = stripped[2:].strip()
            if ":" in rest:
                k, _, v = rest.partition(":")
                current_item[k.strip()] = _parse_yaml_scalar(v)
            continue

        if indent == 4 and current_item is not None:
            if stripped.startswith("- "):
                if current_list_key is not None:
                    current_item[current_list_key].append(
                        _parse_yaml_scalar(stripped[2:])
                    )
                continue
            k, _, v = stripped.partition(":")
            k = k.strip()
            v = v.strip()
            if v:
                current_item[k] = _parse_yaml_scalar(v)
                current_list_key = None
            else:
                current_item[k] = []
                current_list_key = k
            continue

        if indent >= 6 and current_item is not None and current_list_key is not None:
            if stripped.startswith("- "):
                current_item[current_list_key].append(
                    _parse_yaml_scalar(stripped[2:])
                )

    return result


def load_manifest(manifest_path: Path) -> dict[str, Any]:
    """Load assets_manifest.yaml using PyYAML if available, else stdlib fallback."""
    text = manifest_path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore[import-not-found]

        loaded = yaml.safe_load(text)
        if not isinstance(loaded, dict):
            raise ValueError(f"Manifest {manifest_path} did not parse to a mapping")
        return loaded
    except ImportError:
        return _load_manifest_stdlib(text)


def parse_lflist_whitelist(
    lflist_path: Path,
    section_prefix: str = "!2005.4 GOAT",
) -> dict[int, int]:
    """Parse ProjectIgnis GOAT.lflist.conf whitelist section -> {goat_id: limit}.

    Reads lines under the section starting with ``section_prefix`` (e.g.
    ``!2005.4 GOAT $whitelist``) until the next ``!`` section header or EOF.
    """
    in_section = False
    found_section = False
    banlist: dict[int, int] = {}

    for raw_line in lflist_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("!"):
            if line.startswith(section_prefix):
                in_section = True
                found_section = True
                continue
            if in_section:
                break
            continue
        if not in_section:
            continue

        # Strip inline "--Card Name" comments
        entry = line.split("--", 1)[0].strip()
        if not entry:
            continue
        parts = entry.split()
        if len(parts) < 2:
            continue
        try:
            card_id = int(parts[0])
            limit = int(parts[1])
        except ValueError:
            continue
        banlist[card_id] = limit

    if not found_section:
        raise ValueError(
            f"Section starting with {section_prefix!r} not found in {lflist_path}"
        )
    return banlist


def resolve_script_path(
    card_id: int,
    alias: int,
    scripts_root: Path,
    search_order: tuple[str, ...] = DEFAULT_SCRIPT_SEARCH_ORDER,
) -> Path | None:
    """Resolve Lua script following GOAT priority order: c<id>.lua -> c<alias>.lua."""
    candidate_names = [f"c{card_id}.lua"]
    if alias and alias != card_id:
        candidate_names.append(f"c{alias}.lua")

    for filename in candidate_names:
        for subdir in search_order:
            base = scripts_root if subdir == "." else scripts_root / subdir
            candidate = base / filename
            if candidate.is_file():
                return candidate
    return None


def _read_cdb_cards(cdb_path: Path) -> dict[int, dict[str, Any]]:
    """Read (id, alias, type, name) metadata from a YGOPro SQLite3 .cdb file."""
    cards: dict[int, dict[str, Any]] = {}
    conn = sqlite3.connect(f"file:{cdb_path}?mode=ro", uri=True)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT d.id, d.alias, d.type, COALESCE(t.name, '')
            FROM datas AS d
            LEFT JOIN texts AS t ON d.id = t.id
            """
        )
        for card_id, alias, card_type, name in cur.fetchall():
            cards[int(card_id)] = {
                "id": int(card_id),
                "alias": int(alias or 0),
                "type": int(card_type or 0),
                "name": str(name or "").strip(),
            }
    finally:
        conn.close()
    return cards


def _is_normal_monster(card_type: int) -> bool:
    """Return True if card is a Normal Monster that requires no Lua effect script."""
    return bool(card_type & TYPE_MONSTER) and bool(card_type & TYPE_NORMAL) and not bool(
        card_type & TYPE_EFFECT
    )


def _normalize_card_name(name: str) -> str:
    """Normalize card name for deterministic fallback matching (strips '(Pre-Errata)' suffix)."""
    cleaned = re.sub(r"\s*\(pre-errata\)\s*$", "", name.strip(), flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).casefold()


def sha256_target_files(repo_dir: Path, target_files: list[str]) -> str:
    """Compute a deterministic SHA-256 digest over a repo's manifest target_files."""
    hasher = hashlib.sha256()
    for target in target_files:
        target_path = repo_dir / target
        if target_path.is_file():
            hasher.update(f"file:{target}:{sha256_file(target_path)}\n".encode("utf-8"))
        elif target_path.is_dir():
            for child in sorted(p for p in target_path.rglob("*") if p.is_file()):
                rel = child.relative_to(repo_dir).as_posix()
                hasher.update(f"file:{rel}:{sha256_file(child)}\n".encode("utf-8"))
    return hasher.hexdigest()


def build_goat_id_mapping(
    lflist_path: Path,
    goat_cdb_path: Path,
    cards_cdb_path: Path,
    scripts_root: Path | None = None,
    section_prefix: str = "!2005.4 GOAT",
    unofficial_cdb_path: Path | None = None,
) -> dict[str, Any]:
    """Build deterministic official .ydk passcode -> GOAT pre-errata ID mapping.

    Pipeline (verified in docs/phase0/goat_rules_and_assets.md):
      1. Parse GOAT.lflist.conf (!2005.4 GOAT $whitelist) -> authoritative (goat_id, limit).
      2. Query goat-entries.cdb (and optional cards-unofficial.cdb for legacy pre-errata
         IDs such as 16226796 / 511xxxxxx) where datas.alias != 0, filtered to IDs in
         GOAT.lflist.conf -> exact official_passcode -> goat_id entries.
      3. Cross-check remaining non-official IDs via texts.name join against cards.cdb.
      4. Optionally verify every legal non-Normal-Monster goat_id resolves a .lua script
         under scripts_root in priority order (goat/ -> pre-errata/ -> official/ ->
         unofficial/ -> root).
    """
    banlist = parse_lflist_whitelist(lflist_path, section_prefix=section_prefix)
    base_cards = _read_cdb_cards(cards_cdb_path)
    unofficial_cards = (
        _read_cdb_cards(unofficial_cdb_path)
        if (unofficial_cdb_path is not None and unofficial_cdb_path.is_file())
        else {}
    )
    goat_cards = _read_cdb_cards(goat_cdb_path)

    # Combined view mirrors OCG_DataReader overlay order:
    # cards.cdb -> cards-unofficial.cdb -> goat-entries.cdb
    merged_cards: dict[int, dict[str, Any]] = dict(base_cards)
    merged_cards.update(unofficial_cards)
    merged_cards.update(goat_cards)

    # Name -> official ID index from cards.cdb (prefer entries with alias == 0)
    official_by_name: dict[str, list[int]] = {}
    for cid, meta in sorted(base_cards.items()):
        norm = _normalize_card_name(meta["name"])
        if not norm:
            continue
        if meta["alias"] == 0:
            official_by_name.setdefault(norm, []).append(cid)

    official_to_goat: dict[int, int] = {}
    goat_to_official: dict[int, int] = {}
    mapping_sources: dict[int, str] = {}
    unresolved_ids: list[int] = []

    # Step 2: Authoritative datas.alias links from goat-entries.cdb & cards-unofficial.cdb
    for goat_id in sorted(banlist.keys()):
        goat_meta = goat_cards.get(goat_id)
        if goat_meta is not None and goat_meta["alias"] != 0:
            official_id = goat_meta["alias"]
            official_to_goat.setdefault(official_id, goat_id)
            goat_to_official[goat_id] = official_id
            mapping_sources[goat_id] = "goat_cdb_alias"
            continue

        unoff_meta = unofficial_cards.get(goat_id)
        if unoff_meta is not None and unoff_meta["alias"] != 0:
            official_id = unoff_meta["alias"]
            official_to_goat.setdefault(official_id, goat_id)
            goat_to_official[goat_id] = official_id
            mapping_sources[goat_id] = "unofficial_cdb_alias"

    # Step 3: Direct identity in cards.cdb or texts.name fallback join
    for goat_id in sorted(banlist.keys()):
        if goat_id in goat_to_official:
            continue
        if goat_id in base_cards:
            # Official passcode is directly used in GOAT whitelist
            official_to_goat.setdefault(goat_id, goat_id)
            goat_to_official[goat_id] = goat_id
            mapping_sources[goat_id] = "direct_official"
            continue

        overlay_meta = goat_cards.get(goat_id) or unofficial_cards.get(goat_id)
        if overlay_meta is not None and overlay_meta["name"]:
            candidates = official_by_name.get(_normalize_card_name(overlay_meta["name"]), [])
            if len(candidates) == 1:
                official_id = candidates[0]
                official_to_goat.setdefault(official_id, goat_id)
                goat_to_official[goat_id] = official_id
                mapping_sources[goat_id] = "texts_name_join"
                continue

        unresolved_ids.append(goat_id)

    # Step 4: Optional script verification for legal (limit > 0) GOAT cards
    missing_scripts: list[int] = []
    if scripts_root is not None:
        for goat_id, limit in sorted(banlist.items()):
            if limit <= 0:
                continue
            meta = merged_cards.get(goat_id)
            if meta is None:
                missing_scripts.append(goat_id)
                continue
            if _is_normal_monster(meta["type"]):
                continue
            script = resolve_script_path(goat_id, meta["alias"], scripts_root)
            if script is None:
                missing_scripts.append(goat_id)

    legal_count = sum(1 for lim in banlist.values() if lim > 0)
    forbidden_count = sum(1 for lim in banlist.values() if lim == 0)

    sources_meta: dict[str, str] = {
        "lflist": str(lflist_path.name),
        "lflist_sha256": sha256_file(lflist_path),
        "goat_cdb": str(goat_cdb_path.name),
        "goat_cdb_sha256": sha256_file(goat_cdb_path),
        "cards_cdb": str(cards_cdb_path.name),
        "cards_cdb_sha256": sha256_file(cards_cdb_path),
    }
    if unofficial_cdb_path is not None and unofficial_cdb_path.is_file():
        sources_meta["unofficial_cdb"] = str(unofficial_cdb_path.name)
        sources_meta["unofficial_cdb_sha256"] = sha256_file(unofficial_cdb_path)

    return {
        "schema_version": "0.1.0",
        "format_id": "goat_2005_04",
        "sources": sources_meta,
        "banlist": {str(k): banlist[k] for k in sorted(banlist.keys())},
        "official_to_goat": {
            str(k): official_to_goat[k] for k in sorted(official_to_goat.keys())
        },
        "goat_to_official": {
            str(k): goat_to_official[k] for k in sorted(goat_to_official.keys())
        },
        "mapping_sources": {
            str(k): mapping_sources[k] for k in sorted(mapping_sources.keys())
        },
        "unresolved_ids": unresolved_ids,
        "missing_scripts": missing_scripts,
        "stats": {
            "total_whitelist_entries": len(banlist),
            "legal_cards": legal_count,
            "forbidden_cards": forbidden_count,
            "mapped_official_passcodes": len(official_to_goat),
            "unresolved_count": len(unresolved_ids),
            "missing_script_count": len(missing_scripts),
            "scripts_checked": scripts_root is not None,
        },
    }


def _resolve_repo_target(repo_entry: dict[str, Any], assets_dir: Path) -> Path:
    """Resolve local checkout directory inside assets_dir for a manifest repo entry."""
    return assets_dir / str(repo_entry["name"])


def fetch_assets(
    manifest: dict[str, Any],
    assets_dir: Path,
    dry_run: bool = False,
) -> int:
    """Clone or update pinned repositories listed in assets_manifest.yaml."""
    repos = manifest.get("repositories", [])
    if not repos:
        print("No repositories listed in manifest.", file=sys.stderr)
        return 1

    if not dry_run:
        assets_dir.mkdir(parents=True, exist_ok=True)

    for entry in repos:
        name = str(entry["name"])
        url = str(entry["url"])
        ref = str(entry.get("pinned_commit") or "")
        branch_or_tag = str(entry.get("branch_or_tag") or "master")
        recurse = bool(entry.get("recurse_submodules", False))
        dest = _resolve_repo_target(entry, assets_dir)

        use_pinned = bool(ref and not ref.startswith("TBD"))
        checkout_ref = ref if use_pinned else branch_or_tag

        if not dest.exists():
            cmd = ["git", "clone"]
            if recurse:
                cmd.append("--recurse-submodules")
            if not use_pinned:
                cmd.extend(["--branch", branch_or_tag, "--depth", "1"])
            cmd.extend([url, str(dest)])
            if dry_run:
                print(f"[dry-run] Would run: {' '.join(cmd)}")
                if use_pinned:
                    print(f"[dry-run] Would checkout pinned commit: {checkout_ref} in {dest}")
            else:
                print(f"[fetch] Cloning {name} -> {dest}")
                subprocess.run(cmd, check=True)
                if use_pinned:
                    subprocess.run(["git", "-C", str(dest), "checkout", checkout_ref], check=True)
                    if recurse:
                        subprocess.run(
                            ["git", "-C", str(dest), "submodule", "update", "--init", "--recursive"],
                            check=True,
                        )
        else:
            if dry_run:
                print(
                    f"[dry-run] Repository {name} exists at {dest}; would fetch and checkout {checkout_ref}"
                )
            else:
                print(f"[fetch] Updating {name} at {dest} -> {checkout_ref}")
                subprocess.run(["git", "-C", str(dest), "fetch", "--tags", "origin"], check=True)
                subprocess.run(["git", "-C", str(dest), "checkout", checkout_ref], check=True)
                if recurse:
                    subprocess.run(
                        ["git", "-C", str(dest), "submodule", "update", "--init", "--recursive"],
                        check=True,
                    )

    return 0


def verify_assets(
    manifest: dict[str, Any],
    assets_dir: Path,
    id_map_path: Path | None = None,
) -> tuple[bool, list[str]]:
    """Verify presence of manifest target files and any pinned SHA-256 digests."""
    issues: list[str] = []

    for entry in manifest.get("repositories", []):
        name = str(entry["name"])
        dest = _resolve_repo_target(entry, assets_dir)
        if not dest.exists():
            issues.append(f"Missing repository directory: {dest} ({name})")
            continue

        for target in entry.get("target_files", []):
            target_path = dest / str(target)
            if not target_path.exists():
                issues.append(f"Missing target path in {name}: {target_path}")

        pinned = entry.get("pinned_commit")
        if pinned and not str(pinned).startswith("TBD") and (dest / ".git").exists():
            proc = subprocess.run(
                ["git", "-C", str(dest), "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip() != str(pinned):
                issues.append(
                    f"Commit mismatch in {name}: expected {pinned}, got {proc.stdout.strip()}"
                )

        expected_sha = entry.get("sha256")
        if expected_sha:
            target_files = [str(t) for t in entry.get("target_files", [])]
            actual_sha = sha256_target_files(dest, target_files)
            if actual_sha != str(expected_sha):
                issues.append(
                    f"Target-files SHA-256 mismatch in {name}: expected {expected_sha}, got {actual_sha}"
                )

    for artifact in manifest.get("generated_artifacts", []):
        art_name = str(artifact.get("name", ""))
        art_path = (
            id_map_path
            if (art_name == "goat_id_map" and id_map_path is not None)
            else assets_dir / Path(str(artifact["local_path"])).name
        )
        expected_sha = artifact.get("sha256")
        if expected_sha:
            if not art_path.is_file():
                issues.append(f"Missing generated artifact {art_name}: {art_path}")
            else:
                actual_sha = sha256_file(art_path)
                if actual_sha != str(expected_sha):
                    issues.append(
                        f"SHA-256 mismatch for {art_name}: expected {expected_sha}, got {actual_sha}"
                    )

    return (len(issues) == 0, issues)


def _download_file(url: str, dest: Path) -> None:
    """Download a single HTTP(S) file using urllib (stdlib helper for direct mirrors)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url) as resp, dest.open("wb") as fh:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            fh.write(chunk)


def build_arg_parser() -> argparse.ArgumentParser:
    root = repo_root()
    parser = argparse.ArgumentParser(
        prog="fetch_goat_assets.py",
        description=(
            "Fetch, verify, and index pinned 2005.04 GOAT Format assets "
            "(edo9300/ygopro-core, ProjectIgnis BabelCDB, CardScripts, LFLists)."
        ),
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=root / "core" / "configs" / "assets_manifest.yaml",
        help="Path to assets_manifest.yaml (default: core/configs/assets_manifest.yaml).",
    )
    parser.add_argument(
        "--assets-dir",
        type=Path,
        default=root / "core" / "assets",
        help="Target directory for fetched assets (default: core/assets).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned actions without downloading files or writing to disk.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Verify local assets and pinned SHA-256 hashes without fetching.",
    )
    parser.add_argument(
        "--build-id-map",
        action="store_true",
        help=(
            "Build deterministic official .ydk passcode -> GOAT pre-errata ID JSON map "
            "from GOAT.lflist.conf, goat-entries.cdb, and cards.cdb."
        ),
    )
    parser.add_argument(
        "--id-map-out",
        type=Path,
        default=None,
        help="Output path for goat_id_map.json (default: <assets-dir>/goat_id_map.json).",
    )
    parser.add_argument(
        "--lflist",
        type=Path,
        default=None,
        help="Override path to GOAT.lflist.conf for --build-id-map.",
    )
    parser.add_argument(
        "--goat-cdb",
        type=Path,
        default=None,
        help="Override path to goat-entries.cdb for --build-id-map.",
    )
    parser.add_argument(
        "--cards-cdb",
        type=Path,
        default=None,
        help="Override path to cards.cdb for --build-id-map.",
    )
    parser.add_argument(
        "--unofficial-cdb",
        type=Path,
        default=None,
        help="Override path to cards-unofficial.cdb for --build-id-map.",
    )
    parser.add_argument(
        "--scripts-dir",
        type=Path,
        default=None,
        help="Override path to CardScripts/ directory for script coverage verification.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if not args.manifest.is_file():
        print(f"ERROR: Manifest not found: {args.manifest}", file=sys.stderr)
        return 2

    manifest = load_manifest(args.manifest)
    assets_dir: Path = args.assets_dir
    id_map_out: Path = args.id_map_out or (assets_dir / "goat_id_map.json")

    if args.verify_only:
        ok, issues = verify_assets(manifest, assets_dir, id_map_path=id_map_out)
        if ok:
            print(f"[verify] OK: all required manifest targets present under {assets_dir}")
            return 0
        print(f"[verify] FAILED ({len(issues)} issue(s)):", file=sys.stderr)
        for issue in issues:
            print(f"  - {issue}", file=sys.stderr)
        return 1

    if not args.build_id_map:
        rc = fetch_assets(manifest, assets_dir, dry_run=args.dry_run)
        if rc != 0:
            return rc

    if args.build_id_map:
        lflist_path = args.lflist or (assets_dir / "LFLists" / "GOAT.lflist.conf")
        goat_cdb_path = args.goat_cdb or (assets_dir / "BabelCDB" / "goat-entries.cdb")
        cards_cdb_path = args.cards_cdb or (assets_dir / "BabelCDB" / "cards.cdb")
        default_unoff = assets_dir / "BabelCDB" / "cards-unofficial.cdb"
        unofficial_cdb_path = args.unofficial_cdb or (default_unoff if default_unoff.is_file() else None)
        scripts_dir = args.scripts_dir or (assets_dir / "CardScripts")
        scripts_root = scripts_dir if scripts_dir.is_dir() else None

        if args.dry_run:
            print("[dry-run] Would build deterministic GOAT ID map:")
            print(f"  lflist:         {lflist_path}")
            print(f"  goat_cdb:       {goat_cdb_path}")
            print(f"  unofficial_cdb: {unofficial_cdb_path or '(not found)'}")
            print(f"  cards_cdb:      {cards_cdb_path}")
            print(f"  scripts_dir:    {scripts_root or '(not found; script check skipped)'}")
            print(f"  output:         {id_map_out}")
            return 0

        for label, req_path in (
            ("GOAT.lflist.conf", lflist_path),
            ("goat-entries.cdb", goat_cdb_path),
            ("cards.cdb", cards_cdb_path),
        ):
            if not req_path.is_file():
                print(f"ERROR: Missing required input {label}: {req_path}", file=sys.stderr)
                return 2

        mapping = build_goat_id_mapping(
            lflist_path=lflist_path,
            goat_cdb_path=goat_cdb_path,
            cards_cdb_path=cards_cdb_path,
            scripts_root=scripts_root,
            unofficial_cdb_path=unofficial_cdb_path,
        )
        id_map_out.parent.mkdir(parents=True, exist_ok=True)
        id_map_out.write_text(json.dumps(mapping, indent=2, sort_keys=False) + "\n", encoding="utf-8")
        stats = mapping["stats"]
        print(
            f"[id-map] Wrote {id_map_out} "
            f"(legal={stats['legal_cards']}, mapped={stats['mapped_official_passcodes']}, "
            f"unresolved={stats['unresolved_count']}, missing_scripts={stats['missing_script_count']})"
        )
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
