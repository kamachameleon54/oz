#!/usr/bin/env python3
"""Check a second brain: structure (scarecrow's build check) and upkeep (health-check's scheduled visit).

Canonical source: the health-check skill (scripts/check_brain.py). The scarecrow skill ships a
byte-identical copy, enforced by scarecrow/tests/test_vendored_script.py. Edit this file, then copy it
over the scarecrow one; never edit the copy.

Usage:
  check_brain.py ROOT                 all checks (M1-M20), exit 1 on any FAIL
  check_brain.py ROOT --structure     structure only (M1-M10): what a fresh brain must pass
  check_brain.py ROOT --record-raw    record checksums of raw/ and projects/*/received/ in raw/.manifest.json
  check_brain.py ROOT --adopt         adopt mode: skip checks that assume a fresh layout
  check_brain.py ROOT --json          machine-readable results (for the agent running the visit)

Thresholds (flag, then the rules file, then the default):
  --stale-days N      verified date older than N days       (rules file "older than <N> days", default 90)
  --pending-days N    verified: pending for more than N days (default 14)
  --status-days N     status.md "Last updated" older than N  (default 30)
  --question-days N   open question added more than N ago    (default 60)
  --rules-lines N     rules file longer than N lines         (default 150)
  --today YYYY-MM-DD  pretend today is this date (testing)

Standard library only.
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

REQUIRED = [
    "AGENTS.md",
    "CLAUDE.md",
    "raw",
    "wiki/index.md",
    "wiki/log.md",
    "_system/corrections.md",
    "_system/changelog.md",
]
SPECIAL_WIKI = {"index.md", "log.md"}
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
DATE_LOG_RE = re.compile(r"^## \[(\d{4}-\d{2}-\d{2})\]\s*([\w-]+)?", re.M)
HEALTH_RE = re.compile(r"Next health check:\s*(\d{4}-\d{2}-\d{2})")
STALE_RULE_RE = re.compile(r"older than\s*<?(\d+)>?\s*days", re.I)
LAST_UPDATED_RE = re.compile(r"Last updated:\s*(\d{4}-\d{2}-\d{2})", re.I)
MANIFEST = ".manifest.json"
SKIP_DIRS = {".git", ".obsidian", ".trash", "node_modules", "__pycache__"}
DEFAULTS = {"stale_days": 90, "pending_days": 14, "status_days": 30, "question_days": 60, "rules_lines": 150}

results = []


def report(check, level, msg, path=None, **data):
    results.append({"check": check, "level": level, "msg": msg, "path": path, "data": data or None})


def parse_date(text):
    m = DATE_RE.search(text or "")
    if not m:
        return None
    try:
        return dt.date.fromisoformat(m.group(0))
    except ValueError:
        return None


def rel(root, p):
    return str(p.relative_to(root))


def walk_md(root):
    out = []
    for p in root.rglob("*.md"):
        if any(part in SKIP_DIRS for part in p.relative_to(root).parts):
            continue
        out.append(p)
    return sorted(out)


def immutable(root, p):
    parts = p.relative_to(root).parts
    return parts[:1] == ("raw",) or "received" in parts


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def raw_files(root):
    """Immutable files: everything under raw/ plus every project's received/ folder."""
    dirs = [root / "raw"] + sorted(root.glob("projects/*/received"))
    out = []
    for d in dirs:
        if d.is_dir():
            out += [p for p in d.rglob("*") if p.is_file() and p.name not in (MANIFEST, "README.md")
                    and not p.name.startswith(".")]
    return sorted(out)


def record_raw(root):
    manifest = {rel(root, p): sha256(p) for p in raw_files(root)}
    old = {}
    mpath = root / "raw" / MANIFEST
    if mpath.exists():
        old = json.loads(mpath.read_text())
        changed = [k for k in old if k in manifest and old[k] != manifest[k]]
        if changed:
            print("Refusing to record: these immutable files changed since they were recorded:")
            for k in changed:
                print("  " + k)
            print("Sources are immutable. Restore them, or record the fix in _system/corrections.md.")
            return 1
    old.update(manifest)
    mpath.write_text(json.dumps(old, indent=2, sort_keys=True) + "\n")
    print(f"Recorded {len(manifest)} immutable file(s) (raw/ and projects/*/received/) in raw/{MANIFEST}")
    return 0


def frontmatter(text):
    """Top-level keys of a YAML frontmatter block, as raw strings; nested lines kept under '_lines'."""
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    fields = {"_lines": text[3:end].splitlines()}
    for line in fields["_lines"]:
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if m:
            fields[m.group(1)] = m.group(2).strip()
    return fields


def verified_date(fm):
    """Latest verification date. Accepts a plain date, an OKF { by, at } mapping, or an OKF list of them."""
    raw = fm.get("verified")
    if raw is None:
        return None
    if raw.strip("'\"") == "pending":
        return "pending"
    if raw:
        return parse_date(raw)
    dates, inside = [], False
    for line in fm["_lines"]:
        if re.match(r"^verified:", line):
            inside = True
            continue
        if inside:
            if line and not line[0].isspace() and not line.startswith("-"):
                break
            d = parse_date(line)
            if d:
                dates.append(d)
    return max(dates) if dates else None


def check_links(root, path, text):
    for target in LINK_RE.findall(text):
        if re.match(r"^[a-z]+:", target) or target.startswith("#"):
            continue
        clean = target.split("#")[0]
        if not clean:
            continue
        if not (path.parent / clean).resolve().exists():
            report("M6", "FAIL", f"broken link in {rel(root, path)}: {target}", rel(root, path))


def table_rows(text):
    """Cells of every markdown table row that is not a header separator."""
    rows = []
    for line in text.splitlines():
        s = line.strip()
        if not (s.startswith("|") and s.endswith("|")):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        rows.append(cells)
    return rows


def section(text, heading_re):
    m = re.search(rf"^#+\s*{heading_re}.*$", text, re.M | re.I)
    if not m:
        return None
    nxt = re.search(r"^#{1,6}\s", text[m.end():], re.M)
    return text[m.end(): m.end() + nxt.start()] if nxt else text[m.end():]


# ---------------------------------------------------------------- structure checks (M1-M10)

def structure(root, args, th):
    for r in REQUIRED:
        if not (root / r).exists():
            report("M1", "FAIL", f"missing {r}", r)
    log = root / "wiki" / "log.md"
    if log.exists() and not DATE_LOG_RE.search(log.read_text()):
        report("M1", "WARN", "wiki/log.md has no '## [YYYY-MM-DD] ...' entries yet", "wiki/log.md")

    claude = root / "CLAUDE.md"
    if claude.exists() and not re.search(r"^@AGENTS\.md\s*$", claude.read_text(), re.M):
        report("M2", "FAIL", "CLAUDE.md has no '@AGENTS.md' line, so Claude Code will not load the rules", "CLAUDE.md")

    agents = root / "AGENTS.md"
    if agents.exists():
        text = agents.read_text()
        if not HEALTH_RE.search(text):
            report("M3", "FAIL", "AGENTS.md has no 'Next health check: YYYY-MM-DD' line", "AGENTS.md")
        if "raw/" not in text:
            report("M3", "WARN", "AGENTS.md never mentions raw/; the immutability rule may be missing", "AGENTS.md")
        check_links(root, agents, text)
        lines = text.count("\n") + 1
        if lines > th["rules_lines"]:
            report("M10", "WARN", f"AGENTS.md is {lines} lines (limit {th['rules_lines']}); it loads every session",
                   "AGENTS.md", lines=lines, limit=th["rules_lines"])

    wiki = root / "wiki"
    index_text = (wiki / "index.md").read_text() if (wiki / "index.md").exists() else ""
    if wiki.is_dir():
        for page in sorted(wiki.rglob("*.md")):
            rw = str(page.relative_to(wiki))
            if rw in SPECIAL_WIKI:
                continue
            text = page.read_text()
            fm = frontmatter(text)
            path = f"wiki/{rw}"
            if fm is None:
                report("M4", "FAIL", f"{path} has no frontmatter", path)
            else:
                if not fm.get("type"):
                    report("M4", "FAIL", f"{path} frontmatter has no type", path)
                if "verified" not in fm:
                    report("M4", "WARN", f"{path} frontmatter has no verified date", path)
                elif args.structure and verified_date(fm) == "pending":
                    report("M4", "WARN", f"{path} is verified: pending (owner has not confirmed takeaways)", path)
                if "sources" not in fm:
                    report("M4", "WARN", f"{path} frontmatter has no sources", path)
            if rw not in index_text and page.stem not in index_text:
                report("M5", "FAIL", f"{path} is not listed in wiki/index.md", path)
            check_links(root, page, text)
        if index_text:
            check_links(root, wiki / "index.md", index_text)

    files = raw_files(root)
    mpath = root / "raw" / MANIFEST
    manifest = json.loads(mpath.read_text()) if mpath.exists() else {}
    for p in files:
        r = rel(root, p)
        if r not in manifest:
            report("M7", "WARN", f"{r} not recorded; run with --record-raw after ingest", r)
        elif manifest[r] != sha256(p):
            report("M7", "FAIL", f"{r} changed after it landed; sources and received files are immutable", r)
    for r in manifest:
        if not (root / r).exists():
            report("M7", "FAIL", f"{r} is in the manifest but missing", r)

    if not (root / "open-questions.md").exists():
        report("M8", "WARN", "no open-questions.md; unknown facts have nowhere to go but guesses", "open-questions.md")

    projects = root / "projects"
    if projects.is_dir() and not args.adopt:
        for proj in sorted(p for p in projects.iterdir() if p.is_dir()):
            for need in ("_index.md", "status.md"):
                if not (proj / need).exists():
                    report("M9", "FAIL", f"projects/{proj.name}/ has no {need}", f"projects/{proj.name}/")
            for f in proj.rglob("*.md"):
                check_links(root, f, f.read_text())
    elif not projects.exists() and not args.adopt:
        report("M9", "WARN", "no projects/ folder; work has nowhere to live beside its context", "projects/")


# ---------------------------------------------------------------- upkeep checks (M11-M19)

def overdue(root, today):
    agents = root / "AGENTS.md"
    m = HEALTH_RE.search(agents.read_text()) if agents.exists() else None
    if not m:
        return
    due = dt.date.fromisoformat(m.group(1))
    if today > due:
        report("M11", "WARN", f"health check overdue since {due} ({(today - due).days} days)", "AGENTS.md",
               due=str(due), days_overdue=(today - due).days)
    else:
        report("M11", "INFO", f"health check due {due}; running early is fine", "AGENTS.md", due=str(due))


def ingest_dates(root):
    """Earliest log date that names each page (for pending age)."""
    out = {}
    log = root / "wiki" / "log.md"
    if not log.exists():
        return out
    entries = re.split(r"^(?=## \[)", log.read_text(), flags=re.M)
    for e in entries:
        m = DATE_LOG_RE.match(e)
        if not m:
            continue
        d = dt.date.fromisoformat(m.group(1))
        for name in re.findall(r"[\w./-]+\.md", e):
            stem = Path(name).stem
            out[stem] = min(out.get(stem, d), d)
    return out


def freshness(root, today, th):
    wiki = root / "wiki"
    if not wiki.is_dir():
        return
    first_seen = ingest_dates(root)
    pending_total = 0
    for page in sorted(wiki.rglob("*.md")):
        rw = str(page.relative_to(wiki))
        if rw in SPECIAL_WIKI:
            continue
        fm = frontmatter(page.read_text())
        if not fm:
            continue
        path = f"wiki/{rw}"
        v = verified_date(fm)
        stale_after = parse_date(fm.get("stale_after", ""))
        if v == "pending":
            pending_total += 1
            since = first_seen.get(page.stem) or dt.date.fromtimestamp(page.stat().st_mtime)
            age = (today - since).days
            level = "WARN" if age > th["pending_days"] else "INFO"
            report("M13", level, f"{path} verified: pending for {age} days (limit {th['pending_days']})", path,
                   pending_since=str(since), age_days=age)
            continue
        if stale_after and today >= stale_after:
            report("M12", "WARN", f"{path} is past its stale_after date {stale_after}", path,
                   verified=str(v) if v else None, stale_after=str(stale_after))
        elif v and not stale_after and (today - v).days > th["stale_days"]:
            report("M12", "WARN", f"{path} verified {v} ({(today - v).days} days ago; limit {th['stale_days']})",
                   path, verified=str(v), age_days=(today - v).days)


def link_targets(root, src, text):
    """Files a note links to, by markdown link or [[wikilink]] (wikilinks resolved by filename stem)."""
    out = set()
    for t in LINK_RE.findall(text):
        if re.match(r"^[a-z]+:", t) or t.startswith("#"):
            continue
        p = (src.parent / t.split("#")[0]).resolve()
        out.add(p)
    for name in WIKILINK_RE.findall(text):
        out.add(("stem", Path(name.strip()).stem.lower()))
    return out


def orphans(root):
    wiki = root / "wiki"
    if not wiki.is_dir():
        return
    pages = [p for p in wiki.rglob("*.md") if str(p.relative_to(wiki)) not in SPECIAL_WIKI
             and not p.name.endswith("patterns.md")]
    inbound = {p.resolve(): 0 for p in pages}
    by_stem = {p.stem.lower(): p.resolve() for p in pages}
    for src in walk_md(root):
        if immutable(root, src) or src.parent == wiki and src.name in SPECIAL_WIKI:
            continue
        for t in link_targets(root, src, src.read_text(errors="ignore")):
            target = by_stem.get(t[1]) if isinstance(t, tuple) else t
            if target in inbound and target != src.resolve():
                inbound[target] += 1
    for p, n in sorted(inbound.items()):
        if n == 0:
            r = rel(root, p)
            report("M14", "WARN", f"{r} has no inbound links besides the index", r)


def status_age(root, today, th):
    projects = root / "projects"
    if not projects.is_dir():
        return
    for proj in sorted(p for p in projects.iterdir() if p.is_dir()):
        s = proj / "status.md"
        if not s.exists():
            continue
        path = f"projects/{proj.name}/status.md"
        m = LAST_UPDATED_RE.search(s.read_text())
        if not m:
            report("M15", "WARN", f"{path} has no 'Last updated: YYYY-MM-DD' line", path)
            continue
        last = dt.date.fromisoformat(m.group(1))
        newer = [rel(root, f) for f in proj.rglob("*") if f.is_file() and f != s and not f.name.startswith(".")
                 and dt.date.fromtimestamp(f.stat().st_mtime) > last]
        age = (today - last).days
        if age > th["status_days"] or newer:
            why = f"last updated {last} ({age} days; limit {th['status_days']})"
            if newer:
                why += f"; {len(newer)} file(s) in the project changed after that"
            report("M15", "WARN", f"{path} {why}", path, last_updated=str(last), age_days=age, newer_files=newer)


def open_questions(root, today, th):
    oq = root / "open-questions.md"
    if not oq.exists():
        return
    for cells in table_rows(oq.read_text()):
        d = parse_date(cells[0]) if cells else None
        if not d:
            continue
        age = (today - d).days
        if age > th["question_days"]:
            q = cells[2] if len(cells) > 2 else " | ".join(cells[1:])
            report("M16", "WARN", f"open question added {d} ({age} days): {q}", "open-questions.md",
                   added=str(d), age_days=age, row=cells)


def folder_drift(root, adopt):
    agents = root / "AGENTS.md"
    if not agents.exists():
        return
    text = agents.read_text()
    body = section(text, r"(folder map|folders|layout|structure)")
    if body is None:
        report("M17", "INFO", "AGENTS.md has no folder map section; drift check skipped", "AGENTS.md")
        return
    mapped = set()
    for cells in table_rows(body):
        for path in re.findall(r"`([^`]+)`", cells[0] if cells else ""):
            mapped.add(path.strip().rstrip("/"))
    top_mapped = {p.split("/")[0] for p in mapped}
    real_top = {p.name for p in root.iterdir() if p.is_dir() and p.name not in SKIP_DIRS
                and not p.name.startswith(".")}
    for name in sorted(real_top - top_mapped):
        report("M17", "WARN", f"folder {name}/ exists but is not in the AGENTS.md folder map", f"{name}/")
    for p in sorted(mapped):
        if "<" in p or "*" in p or "." in Path(p).name:
            continue
        if not (root / p).exists():
            report("M17", "WARN", f"folder map lists {p}/ but it does not exist", f"{p}/")
    # One level down: when the map names concrete children of a folder (projects/acme/), every real child needs a row.
    parents = {}
    for p in mapped:
        parts = p.split("/")
        if len(parts) == 2:
            parents.setdefault(parts[0], set()).add(parts[1])
    for parent, kids in sorted(parents.items()):
        if any("<" in k or "*" in k for k in kids) or not (root / parent).is_dir():
            continue
        real = {c.name for c in (root / parent).iterdir() if c.is_dir() and not c.name.startswith(".")}
        for name in sorted(real - kids):
            report("M17", "WARN", f"{parent}/{name}/ exists but has no row in the folder map", f"{parent}/{name}/")


def corrections_file(root, override):
    if override:
        return root / override
    for c in ("_system/corrections.md", "_system/errata.md"):
        if (root / c).exists():
            return root / c
    return None


def corrections_prefilter(root, override):
    cfile = corrections_file(root, override)
    if not cfile:
        return
    rows = table_rows(cfile.read_text())
    wrongs = []
    for cells in rows[1:] if rows and not parse_date(rows[0][0]) else rows:
        if len(cells) < 3 or not cells[1] or cells[1].startswith("<"):
            continue
        wrongs.append(cells[1].strip("`\"' "))
    if not wrongs:
        return
    targets = [p for p in walk_md(root) if not immutable(root, p) and p.parts[len(root.parts)] != "_system"]
    for w in wrongs:
        if len(w) < 4:
            continue
        needle = w.lower()
        for p in targets:
            for i, line in enumerate(p.read_text(errors="ignore").splitlines(), 1):
                if needle in line.lower():
                    r = rel(root, p)
                    report("M18", "WARN", f"{r}:{i} contains a known-wrong statement: {w}", r, line=i, wrong=w)


def uncompiled(root):
    """Sources in raw/ that no wiki page lists in its sources and the log never names: landed, never ingested."""
    raw = root / "raw"
    wiki = root / "wiki"
    if not raw.is_dir():
        return
    cited = ""
    if wiki.is_dir():
        for page in wiki.rglob("*.md"):
            if page.name == "log.md":
                cited += page.read_text(errors="ignore")
                continue
            fm = frontmatter(page.read_text(errors="ignore"))
            if fm:
                cited += "\n".join(fm["_lines"])
    for p in sorted(raw.rglob("*")):
        if not p.is_file() or p.name in (MANIFEST, "README.md") or p.name.startswith("."):
            continue
        if p.name not in cited:
            r = rel(root, p)
            report("M20", "WARN", f"{r} is not cited by any wiki page and not in the log; it may never have been ingested", r)


def capsules(root):
    for p in walk_md(root):
        if not p.name.endswith("-capsule.md") or immutable(root, p):
            continue
        r = rel(root, p)
        text = p.read_text(errors="ignore")
        body = section(text, r"revision triggers")
        fm = frontmatter(text) or {}
        written = parse_date(fm.get("date", "")) or parse_date(p.name)
        if body is None:
            report("M19", "WARN", f"{r} has no 'Revision triggers' section", r)
            continue
        triggers = [re.sub(r"^[-*]\s+|^\d+\.\s+", "", ln.strip()) for ln in body.splitlines()
                    if re.match(r"^\s*([-*]|\d+\.)\s+", ln)]
        report("M19", "INFO", f"{r}: {len(triggers)} revision trigger(s)", r,
               written=str(written) if written else None, triggers=triggers)


# ---------------------------------------------------------------- main

def thresholds(root, args):
    th = dict(DEFAULTS)
    agents = root / "AGENTS.md"
    if agents.exists():
        body = section(agents.read_text(), r"health check") or ""
        m = STALE_RULE_RE.search(body)
        if m:
            th["stale_days"] = int(m.group(1))
    for k in DEFAULTS:
        v = getattr(args, k)
        if v is not None:
            th[k] = v
    return th


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--record-raw", action="store_true")
    ap.add_argument("--adopt", action="store_true")
    ap.add_argument("--structure", action="store_true", help="structure checks only (M1-M10)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--corrections", help="corrections register path relative to ROOT")
    ap.add_argument("--today")
    for k in DEFAULTS:
        ap.add_argument("--" + k.replace("_", "-"), dest=k, type=int)
    args = ap.parse_args()
    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        print(f"FAIL  {root} is not a folder")
        return 1
    if args.record_raw:
        return record_raw(root)
    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    th = thresholds(root, args)

    structure(root, args, th)
    if not args.structure:
        overdue(root, today)
        freshness(root, today, th)
        orphans(root)
        status_age(root, today, th)
        open_questions(root, today, th)
        folder_drift(root, args.adopt)
        corrections_prefilter(root, args.corrections)
        capsules(root)
        uncompiled(root)

    fails = sum(r["level"] == "FAIL" for r in results)
    warns = sum(r["level"] == "WARN" for r in results)
    if args.json:
        print(json.dumps({"root": str(root), "today": str(today),
                          "mode": "structure" if args.structure else "full", "adopt": args.adopt,
                          "thresholds": th, "summary": {"fail": fails, "warn": warns}, "results": results},
                         indent=2))
    else:
        order = {"FAIL": 0, "WARN": 1, "INFO": 2}
        for r in sorted(results, key=lambda r: (order[r["level"]], int(r["check"][1:]))):
            print(f"{r['level']:<5} [{r['check']}] {r['msg']}")
        print(f"\n{'PASS' if not fails else 'FAIL'}: {fails} fail, {warns} warn")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
