#!/usr/bin/env python3
"""Split a commit range into units and write <LABEL>.units.json and the <LABEL>.notes.json skeleton.

usage: dr_extract.py --tree TREE --base REV --tip REV --out OUT --label LABEL --kind own|others
                     [--squash] [--prev-base REV --prev-tip REV [--prev-label NAME]]
                     [--paths PATHSPEC...] [--src FILE_OR_DIR...] [--workdir DIR] [--title TEXT]

A unit is one changed function, type, multi-line #define or initializer, or the
changed file-scope lines of one file, in one commit. Each commit is split on its
own (<c>^..<c>); --squash splits BASE..TIP as one.

An existing notes file is merged: notes of a unit whose diff hash is unchanged
stay, a unit whose hash changed gets "stale": true (text kept), a unit that is
gone moves to "orphaned". Nothing is deleted.

Exit 1 when the unit sums do not match git diff --numstat, 2 when the range is
too large for one page.
"""
import argparse
import email.utils
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dr_common as C  # noqa: E402


def guess_source(path):
    base = os.path.basename(path)
    sid = os.path.splitext(base)[0]
    typ, who, date = "doc", "", ""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            head = fh.read(4096)
    except OSError:
        head = ""
    if base == "STATUS.md":
        typ = "status"
    elif "cover" in base.lower():
        typ = "cover"
    elif head.startswith("From") and "\nSubject:" in head:
        typ = "mail"
    elif "review" in path.lower():
        typ = "review"
    for line in head.split("\n")[:30]:
        if line.startswith("From: ") and not who:
            who = line[6:].split("<")[0].strip().strip('"')
        elif line.startswith("Date: ") and not date:
            try:
                date = email.utils.parsedate_to_datetime(line[6:].strip()).strftime("%Y-%m-%d")
            except (TypeError, ValueError):
                pass
    return {"id": sid, "type": typ, "path": os.path.abspath(path), "who": who, "date": date}


def collect_sources(paths):
    out = []
    for p in paths or []:
        if os.path.isdir(p):
            for root, _, files in os.walk(p):
                for f in sorted(files):
                    out.append(guess_source(os.path.join(root, f)))
        elif os.path.exists(p):
            out.append(guess_source(p))
        else:
            print("볼 것: --src %s 가 없습니다" % p)
    seen = {}
    for s in out:
        if s["id"] in seen:
            s["id"] = "%s-%d" % (s["id"], seen[s["id"]] + 1)
        seen[s["id"]] = seen.get(s["id"], 0) + 1
    return out


def units_json(ex, prev):
    commits = []
    for c in ex["commits"]:
        commits.append({k: c[k] for k in ("idx", "sha", "parent", "subject", "numstat", "unit_sum", "files", "units")})
    units = {}
    for k, u in ex["units"].items():
        d = {x: u[x] for x in ("commit_idx", "commit", "path", "old_path", "name", "old_name", "kind",
                               "old_range", "new_range", "plus", "minus", "moved_out", "moved_in",
                               "hunks", "hash", "also_in")}
        if prev:
            d.update(prev["units"].get(k, {}))
        units[k] = d
    out = {"schema": 1, "tree": ex["tree"], "base": ex["base"], "tip": ex["tip"],
           "base_name": ex["base_name"], "tip_name": ex["tip_name"], "squash": ex["squash"],
           "paths": ex["paths"], "changed": ex["changed"], "commits": commits, "units": units}
    if prev:
        out["prev"] = {k: prev[k] for k in ("prev_base", "prev_tip", "pairs", "range_diff", "only_in_prev")}
    return out


def merge_notes(path, ex, args, sources):
    if os.path.exists(path):
        notes = C.load_json(path)
        if notes.get("base") != ex["base"]:
            C.die("notes의 base %s 와 이번 base %s 가 다릅니다. 새 LABEL로 만듭니다" % (C.short(notes.get("base")), C.short(ex["base"])))
    else:
        notes = {"schema": 1, "kind": args.kind, "title": args.title or "", "short_title": "",
                 "tree": ex["tree"], "base": ex["base"], "tip": ex["tip"],
                 "base_name": args.base, "tip_name": args.tip, "label": args.label,
                 "workspace": "", "workdir": os.path.abspath(args.workdir) if args.workdir else "",
                 "tool": "Claude Code", "model": "", "sources": [],
                 "verdict": {"what": "", "concern": "", "next": "", "extra": []},
                 "behaviour": [], "message_claims": [], "questions": [], "not_covered": [],
                 "commits": [], "units": {}, "orphaned": {}}
    notes["tip"] = ex["tip"]
    notes["tip_name"] = args.tip
    if args.prev_base:
        notes["prev_label"] = args.prev_label or notes.get("prev_label") or "앞 판"
    have = {s["path"] for s in notes.get("sources", [])}
    for s in sources:
        if s["path"] not in have:
            notes.setdefault("sources", []).append(s)
    stale, new, orphan = [], [], []
    units = notes.setdefault("units", {})
    for k, u in ex["units"].items():
        if k not in units:
            units[k] = C.empty_unit(u)
            new.append(k)
        elif units[k].get("hash") != u["hash"]:
            units[k]["stale"] = True
            stale.append(k)
        for f, v in C.empty_unit(u).items():      # notes written before a field existed
            units[k].setdefault(f, v)
    for k in list(units):
        if k not in ex["units"]:
            notes.setdefault("orphaned", {})[k] = units.pop(k)
            orphan.append(k)
    by_sha = {c.get("sha"): c for c in notes.get("commits", [])}
    commits = []
    for c in ex["commits"]:
        old = by_sha.get(c["sha"], {})
        order = [k for k in old.get("order", []) if k in ex["units"]]
        order += [k for k in c["units"] if k not in order]
        commits.append({"sha": c["sha"], "summary": old.get("summary", ""), "background": old.get("background", ""),
                        "leaves": old.get("leaves", []), "order": order})
    notes["commits"] = commits
    C.save_json(path, notes)
    return stale, new, orphan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", required=True)
    ap.add_argument("--base", required=True)
    ap.add_argument("--tip", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--kind", required=True, choices=("own", "others"))
    ap.add_argument("--squash", action="store_true")
    ap.add_argument("--prev-base")
    ap.add_argument("--prev-tip")
    ap.add_argument("--prev-label")
    ap.add_argument("--paths", nargs="*", default=[])
    ap.add_argument("--src", nargs="*", default=[])
    ap.add_argument("--workdir")
    ap.add_argument("--title")
    args = ap.parse_args()
    if bool(args.prev_base) != bool(args.prev_tip):
        C.die("--prev-base와 --prev-tip은 함께 줍니다")

    try:
        ex = C.extract(args.tree, args.base, args.tip, args.paths, args.squash)
    except C.GitError as e:
        C.die("git: %s" % e)
    if ex["problems"]:
        for p in ex["problems"]:
            print("결함: unit 합이 numstat과 다릅니다:", p)
        sys.exit(1)
    nunits = len(ex["units"])
    if ex["changed"] > C.MAX_CHANGED:
        C.die("바뀐 줄 %d개 (상한 %d). page를 만들지 않습니다. commit 하나나 --paths로 좁혀 다시 부릅니다"
              % (ex["changed"], C.MAX_CHANGED), 2)
    if ex["changed"] > C.PAGE_CHANGED or nunits > C.PAGE_UNITS:
        C.die("바뀐 줄 %d개, unit %d개 (한 page 상한 %d줄, %d개). commit 하나나 --paths로 좁혀 다시 부릅니다"
              % (ex["changed"], nunits, C.PAGE_CHANGED, C.PAGE_UNITS), 2)

    prev = None
    if args.prev_base:
        try:
            prev = C.prev_compare(ex, args.prev_base, args.prev_tip)
        except C.GitError as e:
            C.die("git (앞 판): %s" % e)

    os.makedirs(args.out, exist_ok=True)
    upath = os.path.join(args.out, "%s.units.json" % args.label)
    npath = os.path.join(args.out, "%s.notes.json" % args.label)
    C.save_json(upath, units_json(ex, prev))
    stale, new, orphan = merge_notes(npath, ex, args, collect_sources(args.src))

    print("range %s..%s (%s..%s), commit %d, 바뀐 줄 %d, unit %d"
          % (C.short(ex["base"]), C.short(ex["tip"]), args.base, args.tip, len(ex["commits"]), ex["changed"], nunits))
    for c in ex["commits"]:
        print("\ncommit %d/%d %s %s" % (c["idx"], len(ex["commits"]), C.short(c["sha"]), c["subject"]))
        print("  numstat +%d -%d, unit 합 +%d -%d: %s" % (c["numstat"][0], c["numstat"][1], c["unit_sum"][0],
              c["unit_sum"][1], "같음" if c["numstat"] == c["unit_sum"] else "다름"))
        for k in c["units"]:
            u = ex["units"][k]
            st = []
            if k in new:
                st.append("새로 씀")
            if k in stale:
                st.append("stale")
            if prev:
                p = prev["units"].get(k, {})
                st.append("앞 판 %s%s" % (p.get("prev"), ", base 바뀜" if p.get("base_changed") else ""))
            name = u["name"] if not u.get("old_name") else "%s -> %s" % (u["old_name"], u["name"])
            print("  %-60s %-10s +%-3d -%-3d 옮김 -%d +%d  hash %s  %s"
                  % ("%s:%s" % (u["path"], name), u["kind"], u["plus"], u["minus"], u["moved_out"],
                     u["moved_in"], u["hash"], ", ".join(st)))
    if prev:
        print("\nrange-diff (%s..%s):" % (C.short(prev["prev_base"]), C.short(prev["prev_tip"])))
        print("  " + prev["pairs"].replace("\n", "\n  "))
        if prev["only_in_prev"]:
            print("  앞 판에만 있는 unit:", ", ".join(prev["only_in_prev"]))
    if orphan:
        print("\norphaned (notes에서 옮김):", ", ".join(orphan))
    print("\n쓴 file: %s\n         %s" % (upath, npath))


if __name__ == "__main__":
    main()
