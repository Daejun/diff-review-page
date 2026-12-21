"""Shared code of the diff-review-page scripts.

Git access (read-only), the outline of a source file, the split of a commit
range into units (one changed function, type or file-scope block each), the
notes file, inline markup of note text and the text rules.

Only these git subcommands are used: rev-parse, log, show <rev>:<path>, diff,
range-diff, cat-file -e. Nothing here checks out, stashes, fetches or writes
to the tree.
"""
import bisect
import hashlib
import json
import os
import re
import subprocess
import sys

MAX_COMMITS = 12
MAX_CHANGED = 1500          # do not build a page above this many +/- lines
PAGE_CHANGED = 800          # one page holds at most this many
PAGE_UNITS = 40


class GitError(Exception):
    pass


class Git:
    def __init__(self, tree):
        self.tree = os.path.abspath(tree)
        self._show = {}

    def run(self, *args, ok=(0,), raw=False):
        cmd = ["git", "--no-optional-locks", "-c", "core.quotepath=off", "-C", self.tree] + list(args)
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if p.returncode not in ok:
            raise GitError("%s: %s" % (" ".join(cmd[5:]), p.stderr.decode("utf-8", "replace").strip()))
        return p.stdout if raw else p.stdout.decode("utf-8", "replace")

    def rev(self, name):
        """Full SHA of a commit-ish, or None."""
        try:
            return self.run("rev-parse", "--verify", "--quiet", name + "^{commit}").strip() or None
        except GitError:
            return None

    def exists(self, rev, path):
        p = subprocess.run(["git", "--no-optional-locks", "-C", self.tree, "cat-file", "-e", "%s:%s" % (rev, path)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return p.returncode == 0

    def show(self, rev, path):
        """File text at rev, '' when the file does not exist there."""
        key = (rev, path)
        if key not in self._show:
            if not path or not self.exists(rev, path):
                self._show[key] = ""
            else:
                self._show[key] = self.run("show", "%s:%s" % (rev, path))
        return self._show[key]

    def message(self, rev):
        return self.run("log", "-1", "--format=%B", rev)


DIFF_OPTS = ["--no-ext-diff", "--no-textconv", "--no-color", "--find-renames"]


def short(sha, n=12):
    return (sha or "")[:n]


def slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")


def lines_of(text):
    if not text:
        return []
    out = text.split("\n")
    if out and out[-1] == "":
        out.pop()
    return out


# ---------------------------------------------------------------- outline

C_EXT = (".c", ".h", ".S")
PY_EXT = (".py",)
SH_EXT = (".sh", ".bash")
TYPE_RE = re.compile(r"^(typedef\s+)?(struct|union|enum)\s+(\w+)\s*\{\s*$")
INIT_RE = re.compile(r"^[A-Za-z_][\w\s\*]*?\b(\w+)\s*(\[[^\]]*\])?\s*=\s*\{\s*$")
DEFINE_RE = re.compile(r"^#\s*define\s+(\w+)")
IDENT_PAREN = re.compile(r"([A-Za-z_]\w*)\s*\(")


def _attached_comment(lines, top):
    """Index of the first line of a comment block that ends right above lines[top]."""
    i = top - 1
    if i < 0 or not lines[i].rstrip().endswith("*/"):
        return top
    while i >= 0:
        if lines[i].lstrip().startswith("/*"):
            return i
        i -= 1
    return top


def _c_outline(lines):
    items = []
    n = len(lines)
    i = 0
    while i < n:
        line = lines[i].rstrip()
        kind = name = None
        head = i
        if line == "{":
            # function body. Head: the declaration lines above it.
            j = i - 1
            while j >= 0:
                t = lines[j].rstrip()
                if not t.strip() or t.endswith(";") or t.endswith("}") or t.startswith("#") or t.endswith("*/"):
                    break
                j -= 1
            head = j + 1
            decl = " ".join(l.strip() for l in lines[head:i])
            m = IDENT_PAREN.search(decl)
            if m:
                name = m.group(1)
                if name.isupper():
                    arg = re.match(r"\s*\(\s*(\w+)", decl[m.end() - 1:])
                    if arg:
                        name = "%s(%s)" % (name, arg.group(1))
                kind = "func"
            end_re = re.compile(r"^\}")
        else:
            m = TYPE_RE.match(line)
            if m:
                kind, name = "type", "%s %s" % (m.group(2), m.group(3))
                end_re = re.compile(r"^\}.*;")
            else:
                m = INIT_RE.match(line) if not line.startswith((" ", "\t", "#")) else None
                if m:
                    kind, name = "init", m.group(1)
                    end_re = re.compile(r"^\}\s*;")
                else:
                    m = DEFINE_RE.match(line)
                    if m and line.endswith("\\"):
                        j = i
                        while j < n and lines[j].rstrip().endswith("\\"):
                            j += 1
                        start = _attached_comment(lines, i)
                        items.append({"name": m.group(1), "kind": "define", "start": start + 1, "end": j + 1})
                        i = j + 1
                        continue
        if kind and name:
            j = i + 1
            while j < n and not end_re.match(lines[j]):
                j += 1
            if j < n:
                start = _attached_comment(lines, head)
                items.append({"name": name, "kind": kind, "start": start + 1, "end": j + 1})
                i = j + 1
                continue
        i += 1
    return items


def _py_outline(lines):
    items = []
    rx = re.compile(r"^(def|class|async def)\s+(\w+)")
    n = len(lines)
    i = 0
    while i < n:
        m = rx.match(lines[i])
        if not m:
            i += 1
            continue
        start = i
        while start > 0 and lines[start - 1].startswith("@"):
            start -= 1
        j = i + 1
        while j < n and (not lines[j].strip() or lines[j][0] in " \t#"):
            j += 1
        end = j
        while end > i + 1 and not lines[end - 1].strip():
            end -= 1
        items.append({"name": m.group(2), "kind": "func" if "def" in m.group(1) else "type",
                      "start": start + 1, "end": end})
        i = j
    return items


def _sh_outline(lines):
    items = []
    rx = re.compile(r"^(?:function\s+)?([A-Za-z_][\w-]*)\s*(\(\))?\s*\{?\s*$")
    n = len(lines)
    i = 0
    while i < n:
        m = rx.match(lines[i])
        if m and (m.group(2) or lines[i].startswith("function")):
            j = i + 1
            while j < n and not lines[j].startswith("}"):
                j += 1
            if j < n:
                start = i
                while start > 0 and lines[start - 1].startswith("#"):
                    start -= 1
                items.append({"name": m.group(1), "kind": "func", "start": start + 1, "end": j + 1})
                i = j + 1
                continue
        i += 1
    return items


def outline(text, path):
    lines = lines_of(text)
    if path.endswith(C_EXT):
        items = _c_outline(lines)
    elif path.endswith(PY_EXT):
        items = _py_outline(lines)
    elif path.endswith(SH_EXT):
        items = _sh_outline(lines)
    else:
        items = []
    seen = {}
    for it in items:
        seen[it["name"]] = seen.get(it["name"], 0) + 1
        if seen[it["name"]] > 1:
            it["name"] = "%s#%d" % (it["name"], seen[it["name"]])
    return items


def find_item(items, starts, line):
    if line is None:
        return None
    k = bisect.bisect_right(starts, line) - 1
    if k >= 0 and items[k]["start"] <= line <= items[k]["end"]:
        return items[k]
    return None


# ---------------------------------------------------------------- diff parsing

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)$")
SGR_RE = re.compile(r"\x1b\[[0-9;]*m")


def parse_rows(diff_text):
    """Rows (tag, old_no, new_no, text) of a unified diff of one file."""
    rows = []
    o = n = 0
    in_hunk = False
    for line in diff_text.split("\n"):
        m = HUNK_RE.match(line)
        if m:
            o, n = int(m.group(1)), int(m.group(3))
            in_hunk = True
            continue
        if not in_hunk:
            continue
        if line.startswith("\\"):
            continue
        if line.startswith("+"):
            rows.append(["+", None, n, line[1:]])
            n += 1
        elif line.startswith("-"):
            rows.append(["-", o, None, line[1:]])
            o += 1
        elif line.startswith(" "):
            rows.append([" ", o, n, line[1:]])
            o += 1
            n += 1
        elif line.startswith("diff --git"):
            in_hunk = False
    return rows


def hunk_heads(diff_text):
    heads = []
    for line in diff_text.split("\n"):
        m = HUNK_RE.match(line)
        if m:
            heads.append({"text": line, "old": (int(m.group(1)), int(m.group(2) or 1)),
                          "new": (int(m.group(3)), int(m.group(4) or 1))})
    return heads


def moved_lines(git, a, b, paths):
    """Old line numbers moved out and new line numbers moved in (git --color-moved=blocks)."""
    out = git.run("-c", "color.diff.old=red", "-c", "color.diff.new=green",
                  "-c", "color.diff.oldMoved=magenta", "-c", "color.diff.newMoved=cyan",
                  "-c", "color.diff.oldMovedAlternative=magenta", "-c", "color.diff.newMovedAlternative=cyan",
                  "diff", "--no-ext-diff", "--no-textconv", "--find-renames", "--color=always",
                  "--color-moved=blocks", "--color-moved-ws=allow-indentation-change", "-U0",
                  a, b, "--", *paths)
    moved_old, moved_new = set(), set()
    o = n = 0
    for line in out.split("\n"):
        plain = SGR_RE.sub("", line)
        m = HUNK_RE.match(plain)
        if m:
            o, n = int(m.group(1)), int(m.group(3))
            continue
        mm = re.match(r"^\x1b\[([0-9;]*)m([+-])", line)
        if not mm:
            continue
        codes = mm.group(1).split(";")
        sign = mm.group(2)
        if plain.startswith(("+++", "---")) and "1" in codes:
            continue
        if sign == "-":
            if "35" in codes:
                moved_old.add(o)
            o += 1
        else:
            if "36" in codes:
                moved_new.add(n)
            n += 1
    return moved_old, moved_new


# ---------------------------------------------------------------- extraction

def resolve_range(git, base, tip):
    b, t = git.rev(base), git.rev(tip)
    if not b:
        raise GitError("BASE %s: no such commit" % base)
    if not t:
        raise GitError("TIP %s: no such commit" % tip)
    return b, t


def list_commits(git, base, tip, squash=False):
    out = git.run("log", "--reverse", "--format=%H%x09%P%x09%s", "%s..%s" % (base, tip)).strip()
    commits = []
    for line in out.split("\n") if out else []:
        sha, parents, subject = line.split("\t", 2)
        commits.append({"sha": sha, "parents": parents.split(), "subject": subject})
    if not commits:
        raise GitError("no commits in %s..%s" % (short(base), short(tip)))
    if squash:
        msg = "\n".join("%d/%d %s" % (i + 1, len(commits), c["subject"]) for i, c in enumerate(commits))
        return [{"idx": 1, "sha": tip, "parent": base, "subject": "%s..%s (squash)" % (short(base), short(tip)),
                 "message": msg, "squash": True}]
    prev = base
    for i, c in enumerate(commits, 1):
        if len(c["parents"]) != 1:
            raise GitError("%s is a merge; give a linear range or --squash" % short(c["sha"]))
        if c["parents"][0] != prev:
            raise GitError("%s does not sit on %s; the range is not linear" % (short(c["sha"]), short(prev)))
        c["idx"] = i
        c["parent"] = prev
        c["message"] = git.message(c["sha"])
        prev = c["sha"]
    return commits


def name_status(git, a, b, paths):
    out = git.run("diff", "--name-status", "-z", *DIFF_OPTS, a, b, "--", *paths)
    parts = out.split("\0")
    files = []
    i = 0
    while i < len(parts) and parts[i]:
        st = parts[i]
        if st[0] in "RC":
            files.append({"status": st[0], "old": parts[i + 1], "new": parts[i + 2]})
            i += 3
        else:
            p = parts[i + 1]
            files.append({"status": st[0], "old": None if st[0] == "A" else p, "new": None if st[0] == "D" else p})
            i += 2
    return files


def numstat(git, a, b, paths):
    out = git.run("diff", "--numstat", *DIFF_OPTS, a, b, "--", *paths)
    plus = minus = 0
    binary = []
    for line in out.strip().split("\n"):
        if not line:
            continue
        ad, de, path = line.split("\t", 2)
        if ad == "-":
            binary.append(path)
            continue
        plus += int(ad)
        minus += int(de)
    return plus, minus, binary


def unit_hash(rows):
    h = hashlib.sha1()
    for r in rows:
        if r[0] in "+-":
            h.update((r[0] + r[3] + "\n").encode("utf-8", "replace"))
    return h.hexdigest()[:12]


def _file_units(git, c, f, paths_opt):
    """Units of one file in one commit."""
    a, b = c["parent"], c["sha"]
    path = f["new"] or f["old"]
    old_path = f["old"]
    old_text = git.show(a, old_path) if old_path else ""
    new_text = git.show(b, f["new"]) if f["new"] else ""
    pathspec = [p for p in (f["old"], f["new"]) if p]
    pathspec = list(dict.fromkeys(pathspec))
    ctx = max(len(lines_of(old_text)), len(lines_of(new_text))) + 1
    full = git.run("diff", "-U%d" % ctx, *DIFF_OPTS, a, b, "--", *pathspec)
    rows = parse_rows(full)
    heads = hunk_heads(git.run("diff", "-U3", *DIFF_OPTS, a, b, "--", *pathspec))
    m_old, m_new = moved_lines(git, a, b, pathspec)
    for r in rows:
        r.append(bool((r[0] == "-" and r[1] in m_old) or (r[0] == "+" and r[2] in m_new)))
    file_info = {"path": path, "old_path": old_path, "old_text": old_text, "new_text": new_text,
                 "status": f["status"], "rows": rows}
    if f.get("binary"):
        key = "%d:%s:(binary)" % (c["idx"], path)
        return file_info, [{"key": key, "name": "(binary)", "old_name": None, "kind": "binary", "path": path,
                            "old_path": old_path, "rows": [], "old_range": None, "new_range": None}]
    old_items, new_items = outline(old_text, old_path or path), outline(new_text, path)
    o_starts = [it["start"] for it in old_items]
    n_starts = [it["start"] for it in new_items]
    old_names = {it["name"] for it in old_items}
    new_names = {it["name"] for it in new_items}
    groups = {}   # name -> {"old": item, "new": item, "changed": [row idx]}

    def item_of(i):
        r = rows[i]
        if r[0] == "-":
            return find_item(old_items, o_starts, r[1]), "old"
        if r[0] == "+":
            return find_item(new_items, n_starts, r[2]), "new"
        return None, None

    for i, r in enumerate(rows):
        if r[0] not in "+-":
            continue
        it, side = item_of(i)
        if it is None and not r[3].strip():
            # a blank line added or removed next to an item belongs to it
            for j in (i - 1, i + 1):
                if 0 <= j < len(rows) and rows[j][0] == r[0]:
                    it = item_of(j)[0]
                    if it:
                        break
        name = it["name"] if it else "(file scope)"
        g = groups.setdefault(name, {"old": None, "new": None, "changed": []})
        if it:
            g[side] = it
        g["changed"].append(i)
    # complete the other side of modified items by name
    for name, g in groups.items():
        if name == "(file scope)":
            continue
        if g["old"] is None and name in old_names:
            g["old"] = next(it for it in old_items if it["name"] == name)
        if g["new"] is None and name in new_names:
            g["new"] = next(it for it in new_items if it["name"] == name)
    # renamed functions: old-only A and new-only B that share a context row
    only_old = [n for n, g in groups.items() if g["new"] is None and n != "(file scope)" and n not in new_names]
    only_new = [n for n, g in groups.items() if g["old"] is None and n != "(file scope)" and n not in old_names]
    for an in list(only_old):
        A = groups[an]["old"]
        for bn in list(only_new):
            B = groups[bn]["new"]
            if any(r[0] == " " and A["start"] <= r[1] <= A["end"] and B["start"] <= r[2] <= B["end"] for r in rows):
                gb = groups[bn]
                gb["old"] = A
                gb["old_name"] = an
                gb["changed"] = sorted(gb["changed"] + groups[an]["changed"])
                del groups[an]
                only_new.remove(bn)
                break
    units = []
    for name, g in groups.items():
        if name == "(file scope)":
            own = set(g["changed"])
            idx = set(own)
            for i in g["changed"]:
                idx.update(range(max(0, i - 3), min(len(rows), i + 4)))
            # context rows only, and only those outside any item; changed rows only our own
            sel = []
            for i in sorted(idx):
                r = rows[i]
                if i in own:
                    sel.append(i)
                elif r[0] == " " and not (find_item(old_items, o_starts, r[1]) or find_item(new_items, n_starts, r[2])):
                    sel.append(i)
            kind = "file-scope"
            old_range = new_range = None
        else:
            o, n = g["old"], g["new"]
            sel = sorted(set(g["changed"]) | {
                i for i, r in enumerate(rows)
                if (o and r[1] is not None and o["start"] <= r[1] <= o["end"])
                or (n and r[2] is not None and n["start"] <= r[2] <= n["end"])})
            it = n or o
            if it["kind"] in ("type", "init", "define"):
                kind = "type"
            elif o is None:
                kind = "new"
            elif n is None:
                kind = "removed"
            elif g.get("old_name"):
                kind = "renamed"
            else:
                kind = "modified"
            old_range = [o["start"], o["end"]] if o else None
            new_range = [n["start"], n["end"]] if n else None
        urows = [rows[i] for i in sel]
        units.append({"key": "%d:%s:%s" % (c["idx"], path, name), "name": name,
                      "old_name": g.get("old_name"), "kind": kind, "path": path, "old_path": old_path,
                      "old_range": old_range, "new_range": new_range, "row_idx": sel, "rows": urows})
    for u in units:
        rs = u["rows"]
        u["plus"] = sum(1 for r in rs if r[0] == "+")
        u["minus"] = sum(1 for r in rs if r[0] == "-")
        u["moved_in"] = sum(1 for r in rs if r[0] == "+" and r[4])
        u["moved_out"] = sum(1 for r in rs if r[0] == "-" and r[4])
        u["hash"] = unit_hash(rs)
        olds = [r[1] for r in rs if r[0] == "-"]
        news = [r[2] for r in rs if r[0] == "+"]
        hs = []
        for h in heads:
            ho, hn = h["old"], h["new"]
            if any(ho[0] <= x < ho[0] + max(ho[1], 1) for x in olds) or \
               any(hn[0] <= x < hn[0] + max(hn[1], 1) for x in news):
                hs.append(h["text"])
        u["hunks"] = hs
        first = min([r[2] for r in rs if r[2]] or [0])
        u["sort"] = first or min([r[1] for r in rs if r[1]] or [0])
    units.sort(key=lambda u: u["sort"])
    return file_info, units


def extract(tree, base, tip, paths=(), squash=False):
    """Split base..tip into units. Returns a dict; file texts are kept in memory only."""
    git = Git(tree)
    b, t = resolve_range(git, base, tip)
    commits = list_commits(git, b, t, squash)
    if len(commits) > MAX_COMMITS:
        raise GitError("%d commits in the range; the limit is %d. Narrow it (one commit, --paths, --squash)"
                       % (len(commits), MAX_COMMITS))
    paths = list(paths or [])
    units = {}
    files = {}
    problems = []
    for c in commits:
        a, s = c["parent"], c["sha"]
        plus, minus, binary = numstat(git, a, s, paths)
        c["numstat"] = [plus, minus]
        c["units"] = []
        c["files"] = []
        for f in name_status(git, a, s, paths):
            f["binary"] = (f["new"] or f["old"]) in binary
            info, us = _file_units(git, c, f, paths)
            files[(c["idx"], info["path"])] = info
            c["files"].append(info["path"])
            for u in us:
                u["commit_idx"] = c["idx"]
                u["commit"] = s
                u["parent"] = a
                units[u["key"]] = u
                c["units"].append(u["key"])
        up = sum(units[k]["plus"] for k in c["units"])
        um = sum(units[k]["minus"] for k in c["units"])
        c["unit_sum"] = [up, um]
        if [up, um] != [plus, minus]:
            problems.append("commit %d %s: units +%d -%d, numstat +%d -%d" % (c["idx"], short(s), up, um, plus, minus))
    # same path:name in several commits
    by_name = {}
    for k, u in units.items():
        by_name.setdefault((u["path"], u["name"]), []).append(k)
    for ks in by_name.values():
        for k in ks:
            units[k]["also_in"] = [x for x in ks if x != k]
    changed = sum(c["numstat"][0] + c["numstat"][1] for c in commits)
    return {"tree": git.tree, "base": b, "tip": t, "base_name": base, "tip_name": tip,
            "commits": commits, "units": units, "files": files, "problems": problems,
            "changed": changed, "git": git, "squash": squash, "paths": paths}


def item_text(git, rev, path, name):
    """Text of the outline item `name` in path at rev, or None."""
    text = git.show(rev, path)
    if not text:
        return None
    lines = lines_of(text)
    for it in outline(text, path):
        if it["name"] == name:
            return "\n".join(lines[it["start"] - 1:it["end"]])
    return None


PAIR_RE = re.compile(r"^\s*(\d+|-+):\s+([0-9a-f]+|-+)\s+([=!<>])\s+(\d+|-+):\s+([0-9a-f]+|-+)\s")


def prev_compare(ex, prev_base, prev_tip):
    """Range-diff pairs and the state of each unit against an earlier version.

    A unit is compared with the commit range-diff pairs with its commit; with no
    pair, the two tips are compared. "same": the item text is equal, "changed":
    it differs, "new-in-this": the earlier version did not touch this item.
    base_changed: the item differs between the two bases (parents).
    """
    git = ex["git"]
    pb, pt = resolve_range(git, prev_base, prev_tip)
    pairs = git.run("range-diff", "--no-color", "--no-patch", "%s..%s" % (pb, pt),
                    "%s..%s" % (ex["base"], ex["tip"])).rstrip("\n")
    full = git.run("range-diff", "--no-color", "%s..%s" % (pb, pt), "%s..%s" % (ex["base"], ex["tip"]))
    pex = extract(ex["tree"], pb, pt)
    pmap = {}
    for line in pairs.split("\n"):
        m = PAIR_RE.match(line)
        if m and m.group(4).isdigit() and m.group(1).isdigit():
            pc = pex["commits"][int(m.group(1)) - 1]
            pmap[int(m.group(4))] = (pc["parent"], pc["sha"])
    prev_names = set()
    for u in pex["units"].values():
        prev_names.add((u["path"], u["name"]))
        if u.get("old_name"):
            prev_names.add((u["path"], u["old_name"]))
    state = {}
    for k, u in ex["units"].items():
        if u["kind"] in ("file-scope", "binary"):
            state[k] = {"prev": "n/a"}
            continue
        names = {(u["path"], u["name"])}
        if u.get("old_name"):
            names.add((u["path"], u["old_name"]))
        if not names & prev_names:
            state[k] = {"prev": "new-in-this"}
            continue
        pa, pc = pmap.get(u["commit_idx"], (pb, pt))
        ca, cc = (u["parent"], u["commit"]) if u["commit_idx"] in pmap else (ex["base"], ex["tip"])
        st = "same" if item_text(git, cc, u["path"], u["name"]) == item_text(git, pc, u["path"], u["name"]) \
            else "changed"
        oname, opath = u.get("old_name") or u["name"], u["old_path"] or u["path"]
        state[k] = {"prev": st, "prev_commit": pc, "paired": u["commit_idx"] in pmap,
                    "base_changed": item_text(git, ca, opath, oname) != item_text(git, pa, opath, oname)}
    ours = set()
    for u in ex["units"].values():
        ours.add((u["path"], u["name"]))
        if u.get("old_name"):
            ours.add((u["path"], u["old_name"]))
    only_prev = sorted("%s:%s" % pn for pn in prev_names if pn not in ours and pn[1] != "(file scope)")
    return {"prev_base": pb, "prev_tip": pt, "pairs": pairs, "range_diff": full,
            "units": state, "only_in_prev": only_prev}


# ---------------------------------------------------------------- notes

def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


def empty_unit(u):
    return {"hash": u["hash"], "stale": False, "kind": "logic", "mechanical_reason": "",
            "role": {"short": "", "does": "", "when": ""}, "change": "", "line_notes": [],
            "why": "", "why_source": None, "cases": [], "risks": []}


def resolve_rev(git, notes, rev, commits=None):
    """'base', 'tip', 'c<k>' (k-th commit of the range, c0 = base) or a SHA prefix."""
    if rev in (None, "", "tip"):
        return notes["tip"]
    if rev == "base":
        return notes["base"]
    m = re.fullmatch(r"c(\d+)", rev)
    if m and commits is not None:
        k = int(m.group(1))
        if k == 0:
            return notes["base"]
        if 1 <= k <= len(commits):
            return commits[k - 1]["sha"]
        return None
    return git.rev(rev)


def parse_lines(spec):
    s = str(spec).strip()
    m = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?", s)
    if not m:
        return None
    a = int(m.group(1))
    b = int(m.group(2) or a)
    return (a, b) if a <= b else None


def wsnorm(s):
    return re.sub(r"\s+", " ", s or "").strip()


COMMENT_LEAD = re.compile(r"^\s*(?:/\*+|\*+/?|//)\s?")


def quote_in_lines(quote, lines):
    """True when quote (whitespace-normalized) is in the lines, also with comment leaders removed."""
    q = wsnorm(quote)
    qs = {q, wsnorm(re.sub(r"\s\*\s", " ", " " + q + " "))}
    hay = {wsnorm(" ".join(lines)), wsnorm(" ".join(COMMENT_LEAD.sub("", l) for l in lines))}
    return any(x and x in h for x in qs for h in hay)


def mailnorm(s):
    """Text of a mail with quote markers and line breaks removed, for quote lookup."""
    out = []
    for line in (s or "").split("\n"):
        out.append(re.sub(r"^\s*(>\s*)+", "", line))
    return wsnorm(" ".join(out))


def iter_refs(obj, where=""):
    """Every REF dict (rev/path/lines) inside obj, with a path-like location string."""
    if isinstance(obj, dict):
        if "path" in obj and "lines" in obj and ("rev" in obj or "quote" in obj):
            yield where, obj
            return
        for k, v in obj.items():
            yield from iter_refs(v, "%s.%s" % (where, k) if where else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from iter_refs(v, "%s[%d]" % (where, i))


TOP_SKIP = {"tree", "base", "tip", "base_name", "tip_name", "label", "kind", "schema", "workdir", "workspace",
            "tool", "model", "short_title", "prev_label", "sources", "orphaned", "commits_meta"}
NESTED_SKIP = {"quote", "hash", "path", "lines", "rev", "commit", "sha", "source", "id", "type", "sev", "status",
               "certainty", "date", "who", "units", "order", "related", "kind", "stale", "line", "name"}


def iter_texts(obj, where="", depth=0):
    """Every free-text string of the notes: not quotes, ids, paths, hashes or enum values."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if depth == 0 and k in TOP_SKIP:
                continue
            if depth > 0 and k in NESTED_SKIP:
                continue
            if k == "verdict" and isinstance(v, str):
                continue
            if depth == 1 and where == "units":
                k_where = "units.%s" % k
            else:
                k_where = "%s.%s" % (where, k) if where else k
            yield from iter_texts(v, k_where, depth + 1)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from iter_texts(v, "%s[%d]" % (where, i), depth + 1)
    elif isinstance(obj, str) and obj.strip():
        yield where, obj


# ---------------------------------------------------------------- text rules

RULES = [
    ("한자", re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")),
    ("원문자", re.compile(r"[\u2460-\u24ff\u3260-\u327f\u2776-\u2793]")),
    ("위첨자/아래첨자", re.compile(r"[\u00b2\u00b3\u00b9\u2070-\u209f]")),
    ("TL;DR", re.compile(r"TL;?DR", re.I)),
    ("문장 끝 뒤 두 칸", re.compile(r"[.?!]  [A-Za-z(]")),
    ("음차어", re.compile(r"아이노드|익스텐트|체크포인트|온디스크|(?<![가-힣])존(?=[은는이가을를에의도과와]|\s|$)")),
]


def rule_hits(text):
    out = []
    for name, rx in RULES:
        for m in rx.finditer(text):
            out.append((name, m.group(0)))
    return out


# ---------------------------------------------------------------- inline markup

PATHLINE_RE = re.compile(
    r"(?<![\w/.-])((?:[\w.+-]+/)*[\w.+-]+\.(?:c|h|S|rs|py|sh|rst|txt|md|json|ya?ml|mk|bt|awk))"
    r":(\d+)(?:-(\d+))?(?!\d)")


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def inline(text, link=None):
    """Escape text, turn `x` into <code>x</code>, and path:line into a link when link() gives a target."""
    parts = re.split(r"(`[^`]+`)", text or "")
    out = []
    for p in parts:
        if len(p) > 1 and p.startswith("`") and p.endswith("`"):
            inner = p[1:-1]
            m = PATHLINE_RE.fullmatch(inner)
            href = link(m.group(1), int(m.group(2))) if (m and link) else None
            if href:
                out.append('<a href="#%s"><code>%s</code></a>' % (href, esc(inner)))
            else:
                out.append("<code>%s</code>" % esc(inner))
            continue
        pos = 0
        seg = []
        for m in PATHLINE_RE.finditer(p):
            seg.append(esc(p[pos:m.start()]))
            href = link(m.group(1), int(m.group(2))) if link else None
            if href:
                seg.append('<a class="mono" href="#%s">%s</a>' % (href, esc(m.group(0))))
            else:
                seg.append('<span class="mono">%s</span>' % esc(m.group(0)))
            pos = m.end()
        seg.append(esc(p[pos:]))
        out.append("".join(seg))
    return "".join(out)


def die(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)
