#!/usr/bin/env python3
"""Check a diff-review notes file against git and its sources before the page is built.

usage: dr_check.py OUT/LABEL.notes.json [--src FILE_OR_DIR...]

The range is split again from git (the same code as dr_extract.py), so a notes
file written for older code shows up as stale. Sections:

  1 범위        base/tip are full SHAs that exist; tip_name still points at tip
  2 낡음        every unit's diff hash equals the hash in the notes
  3 덮임        every changed line is in a unit; every unit has its text fields
  4 file:line   every REF (rev, path, lines, quote) exists and quotes those lines;
                path:line written in free text exists at the revision it refers to
  5 base 주장   behaviour[].base has a REF at the base; line_notes name a line the
                unit shows, leaves name a function the commit's functions call
  6 왜의 출처   quotes are in the commit message or the named source file
  7 message     message_claims quotes are in the message; a sentence with an
                @...@ placeholder can only be judged "placeholder"
  8 실행 주장   certainty "run" has a log file that contains the quote
  9 수          numbers of 3+ digits and numbers with a unit appear in a source
 10 글 규칙     no hanja, circled numbers, super/subscripts, TL;DR, two spaces
                after an English sentence end, transliterated terms
 11 분량        size limits (볼 것 only)

"결함" lines fail the check (exit 1). "볼 것" lines are for the writer to read and
either fix or keep with a reason. Last line: "결함 N, 볼 것 M".
"""
import argparse
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dr_common as C  # noqa: E402

SRC_TYPES = ("commit-msg", "mail", "status", "cover", "review", "doc", "own-choice", "none")
NUM_RE = re.compile(r"(?<![\w.@])\d{3,}(?![\w.@])")
UNIT_NUM_RE = re.compile(r"(?<![\w.@])(\d[\d,.]*)\s?(?:KiB|MiB|GiB|TiB|KB|MB|GB|byte|bytes|block|blocks|us|ms|"
                         r"초|분|줄|번|회|배|%)")
SHA_RE = re.compile(r"(?<![0-9a-zA-Z])[0-9a-f]{7,40}(?![0-9a-zA-Z])")
SENT_END = re.compile(r"[.?!](?:\s|$)")


class Result:
    def __init__(self):
        self.defects = []
        self.looks = []
        self.lines = []
        self.counts = {"refs": 0, "inline_refs": 0, "base_refs": 0, "quotes": 0, "own_choice": 0,
                       "none": 0, "open": 0}

    def sec(self, title):
        self.lines.append("\n== %s" % title)
        self._mark = (len(self.defects), len(self.looks))

    def bad(self, msg):
        self.defects.append(msg)
        self.lines.append("  결함: " + msg)

    def look(self, msg):
        self.looks.append(msg)
        self.lines.append("  볼 것: " + msg)

    def ok(self, msg):
        self.lines.append("  " + msg)

    def end_sec(self):
        if (len(self.defects), len(self.looks)) == self._mark:
            self.lines.append("  (결함, 볼 것 없음)")


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


class Checker:
    def __init__(self, notes_path, extra_src=()):
        self.notes_path = os.path.abspath(notes_path)
        self.notes = C.load_json(notes_path)
        self.units_path = self.notes_path[: -len(".notes.json")] + ".units.json"
        self.ujson = C.load_json(self.units_path) if os.path.exists(self.units_path) else {}
        self.extra_src = list(extra_src or [])
        self.r = Result()
        self.git = C.Git(self.notes["tree"])
        self.ex = None
        self._file_lines = {}
        self._src_text = {}

    # -- helpers
    def rev(self, rev):
        return C.resolve_rev(self.git, self.notes, rev, self.ex["commits"] if self.ex else None)

    def flines(self, rev, path):
        key = (rev, path)
        if key not in self._file_lines:
            self._file_lines[key] = C.lines_of(self.git.show(rev, path)) if self.git.exists(rev, path) else None
        return self._file_lines[key]

    def source(self, sid):
        for s in self.notes.get("sources", []):
            if s.get("id") == sid:
                return s
        return None

    def source_text(self, sid):
        if sid not in self._src_text:
            s = self.source(sid)
            t = read_text(s["path"]) if s and s.get("path") else None
            self._src_text[sid] = C.mailnorm(t) if t is not None else None
        return self._src_text[sid]

    def check_ref(self, where, ref, need_quote=True):
        r = self.r
        sha = self.rev(ref.get("rev"))
        if not sha:
            r.bad("%s: rev %r 가 없습니다" % (where, ref.get("rev")))
            return False
        path = ref.get("path", "")
        if "/" not in path and not self.git.exists(sha, path):
            r.bad("%s: 경로 %r 는 저장소 root부터 씁니다" % (where, path))
            return False
        lines = self.flines(sha, path)
        if lines is None:
            r.bad("%s: %s 에 %s 가 없습니다" % (where, C.short(sha), path))
            return False
        rng = C.parse_lines(ref.get("lines"))
        if not rng or rng[1] > len(lines):
            r.bad("%s: %s:%s 는 file 밖입니다 (%d줄)" % (where, path, ref.get("lines"), len(lines)))
            return False
        q = C.wsnorm(ref.get("quote", ""))
        if not q:
            if need_quote:
                r.bad("%s: %s:%s 에 quote가 없습니다" % (where, path, ref.get("lines")))
                return False
        elif not C.quote_in_lines(q, lines[rng[0] - 1:rng[1]]):
            r.bad("%s: %s:%s 에 인용 %r 가 없습니다" % (where, path, ref.get("lines"), q[:60]))
            return False
        self.r.counts["refs"] += 1
        return True

    def is_base_like(self, ref, unit=None):
        sha = self.rev(ref.get("rev"))
        if sha == self.notes["base"]:
            return True
        return bool(unit and sha == unit["parent"])

    def check_src(self, where, src, commit_hint=None):
        r = self.r
        if not src or not isinstance(src, dict):
            r.bad("%s: 출처가 없습니다" % where)
            return
        t = src.get("type")
        if t not in SRC_TYPES:
            r.bad("%s: 출처 type %r 는 %s 가운데 하나입니다" % (where, t, ", ".join(SRC_TYPES)))
            return
        if t == "own-choice":
            if self.notes.get("kind") != "own":
                r.bad("%s: own-choice는 kind가 own일 때만 씁니다" % where)
            self.r.counts["own_choice"] += 1
            return
        if t == "none":
            self.r.counts["none"] += 1
            return
        q = C.mailnorm(src.get("quote", ""))
        if not q:
            r.bad("%s: 인용이 없습니다" % where)
            return
        if t == "commit-msg":
            sha = self.rev(src.get("commit") or commit_hint or "")
            if not sha:
                r.bad("%s: commit %r 가 없습니다" % (where, src.get("commit")))
                return
            if q not in C.mailnorm(self.git.message(sha)):
                r.bad("%s: 인용 %r 가 %s 의 message에 없습니다" % (where, q[:60], C.short(sha)))
                return
        else:
            sid = src.get("source")
            if not self.source(sid):
                r.bad("%s: source %r 가 sources에 없습니다" % (where, sid))
                return
            text = self.source_text(sid)
            if text is None:
                r.bad("%s: source %r 의 file을 읽지 못했습니다" % (where, sid))
                return
            if q not in text:
                r.bad("%s: 인용 %r 가 source %s 에 없습니다" % (where, q[:60], sid))
                return
        self.r.counts["quotes"] += 1

    # -- sections
    def run(self):
        r = self.r
        n = self.notes
        r.sec("1. 범위")
        for k in ("base", "tip"):
            if not re.fullmatch(r"[0-9a-f]{40}", n.get(k, "")) or not self.git.rev(n[k]):
                r.bad("%s %r 는 full SHA가 아니거나 없습니다" % (k, n.get(k)))
        if r.defects:
            r.end_sec()
            return r
        now = self.git.rev(n.get("tip_name") or n["tip"])
        if now and now != n["tip"]:
            r.look("tip_name %s 는 지금 %s 를 가리킵니다 (notes는 %s). 다시 extract할지 정합니다"
                   % (n.get("tip_name"), C.short(now), C.short(n["tip"])))
        try:
            self.ex = C.extract(n["tree"], n["base"], n["tip"], self.ujson.get("paths", []),
                                self.ujson.get("squash", False))
        except C.GitError as e:
            r.bad("git: %s" % e)
            r.end_sec()
            return r
        r.ok("%s..%s, commit %d, 바뀐 줄 %d, unit %d" % (C.short(n["base"]), C.short(n["tip"]),
             len(self.ex["commits"]), self.ex["changed"], len(self.ex["units"])))
        r.end_sec()

        units = n.get("units", {})
        r.sec("2. 낡음")
        for k, u in self.ex["units"].items():
            nu = units.get(k)
            if nu and (nu.get("hash") != u["hash"] or nu.get("stale")):
                r.bad("%s: code가 notes를 쓴 뒤 바뀌었습니다 (notes %s, 지금 %s). 다시 읽고 글을 고친 뒤 hash를 지금 값으로, stale을 false로"
                      % (k, nu.get("hash"), u["hash"]))
        r.end_sec()

        r.sec("3. 덮임")
        for p in self.ex["problems"]:
            r.bad("unit 합이 numstat과 다릅니다: " + p)
        for c in self.ex["commits"]:
            r.ok("commit %d %s: numstat +%d -%d, unit 합 +%d -%d" % (c["idx"], C.short(c["sha"]), c["numstat"][0],
                 c["numstat"][1], c["unit_sum"][0], c["unit_sum"][1]))
        for k, u in self.ex["units"].items():
            nu = units.get(k)
            if nu is None:
                r.bad("%s: notes에 없습니다 (dr_extract.py를 다시 돕니다)" % k)
                continue
            role = nu.get("role") or {}
            need = {"file-scope": ("short",), "binary": ("short",), "type": ("short", "does")}.get(
                u["kind"], ("short", "does", "when"))
            for f in need:
                if not (role.get(f) or "").strip():
                    r.bad("%s: role.%s 가 비었습니다 (이 함수가 무엇을 하고 언제 불리나)" % (k, f))
            if nu.get("kind") == "mechanical":
                if not nu.get("mechanical_reason", "").strip():
                    r.bad("%s: mechanical인데 mechanical_reason이 비었습니다" % k)
                moved = u["moved_in"] + u["moved_out"]
                total = u["plus"] + u["minus"]
                if "옮" in nu.get("mechanical_reason", "") and total and moved / total < 0.9:
                    r.look("%s: '옮김'이라고 썼지만 옮긴 줄은 %d/%d 입니다" % (k, moved, total))
                continue
            if nu.get("kind") != "logic":
                r.bad("%s: kind는 logic이나 mechanical입니다" % k)
            for f in ("change", "why"):
                if not nu.get(f, "").strip():
                    r.bad("%s: %s 가 비었습니다" % (k, f))
            if not nu.get("why_source"):
                r.bad("%s: why_source가 없습니다" % k)
        for k in units:
            if k not in self.ex["units"]:
                r.look("%s: 지금 range에 없는 unit입니다 (orphaned로 옮겨야 합니다)" % k)
        for c in n.get("commits", []):
            if not c.get("summary", "").strip():
                r.bad("commit %s: summary가 비었습니다" % C.short(c.get("sha")))
            if not c.get("background", "").strip():
                r.bad("commit %s: background가 비었습니다 (이 commit을 읽기 전에 알아야 할 것)" % C.short(c.get("sha")))
        v = n.get("verdict", {})
        for f in ("what", "concern", "next"):
            if not v.get(f, "").strip():
                r.bad("verdict.%s 가 비었습니다" % f)
        if not n.get("title", "").strip():
            r.bad("title이 비었습니다")
        r.end_sec()

        r.sec("4. file:line")
        for where, ref in C.iter_refs(n):
            if where.startswith("orphaned"):
                continue
            self.check_ref(where, ref)
        self.inline_refs()
        r.ok("REF %d개, 글 안의 path:line %d개 확인" % (r.counts["refs"], r.counts["inline_refs"]))
        r.end_sec()

        r.sec("5. base 주장")
        for k, nu in units.items():
            u = self.ex["units"].get(k)
            for x in nu.get("line_notes", []) if u else []:
                hits = sum(1 for row in u["rows"] if row[3].strip() == x.get("line", "").strip())
                if not hits or not x.get("line", "").strip():
                    r.bad("%s: line_notes의 줄 %r 이 이 함수에 없습니다" % (k, x.get("line", "")[:60]))
                elif hits > 1:
                    r.look("%s: line_notes의 줄 %r 이 %d번 나옵니다. 첫 줄에 붙습니다" % (k, x["line"][:60], hits))
        by_sha = {c["sha"]: c for c in self.ex["commits"]}
        for nc in n.get("commits", []):
            c = by_sha.get(nc.get("sha"))
            text = "\n".join(row[3] for k in c["units"] for row in self.ex["units"][k]["rows"]) if c else ""
            for x in nc.get("leaves", []):
                if not re.search(r"\b%s\s*\(" % re.escape(x.get("name", "")), text) or not x.get("note", "").strip():
                    r.bad("commit %s: leaves의 %r 을 바뀐 함수가 부르지 않거나 note가 비었습니다" % (C.short(nc.get("sha")), x.get("name")))
        for i, b in enumerate(n.get("behaviour", [])):
            ev = [x for x in b.get("base_evidence", []) if self.is_base_like(x)]
            if b.get("base", "").strip() and not ev:
                r.bad("behaviour %s: base 칸에 base의 REF가 없습니다" % b.get("id", i))
            r.counts["base_refs"] += len(ev)
        r.end_sec()

        r.sec("6. 왜의 출처")
        for k, nu in units.items():
            u = self.ex["units"].get(k)
            if not u or nu.get("kind") != "logic":
                continue
            self.check_src("%s.why_source" % k, nu.get("why_source"), u["commit"])
            for i, rk in enumerate(nu.get("risks", [])):
                if rk.get("source"):
                    self.check_src("%s.risks[%d].source" % (k, i), rk["source"], u["commit"])
        for i, q in enumerate(n.get("questions", [])):
            if q.get("answer_source"):
                self.check_src("questions[%d].answer_source" % i, q["answer_source"])
        r.end_sec()

        r.sec("7. commit message")
        for i, mc in enumerate(n.get("message_claims", [])):
            sha = self.rev(mc.get("commit", ""))
            where = "message_claims[%d]" % i
            if not sha:
                r.bad("%s: commit %r 가 없습니다" % (where, mc.get("commit")))
                continue
            q = C.wsnorm(mc.get("quote", ""))
            if not q or q not in C.wsnorm(self.git.message(sha)):
                r.bad("%s: 인용 %r 가 %s 의 message에 없습니다" % (where, q[:60], C.short(sha)))
                continue
            self.r.counts["quotes"] += 1
            ph = re.search(r"@[A-Za-z0-9_]+@", q)
            verdict = mc.get("verdict")
            if verdict not in ("holds", "differs", "unverified", "needs-run", "placeholder"):
                r.bad("%s: verdict %r" % (where, verdict))
            if ph and verdict != "placeholder":
                r.bad("%s: 자리표시자 %s 가 든 문장에 판정 %r 를 했습니다 (placeholder만 됩니다)" % (where, ph.group(0), verdict))
            if not ph and verdict == "placeholder":
                r.look("%s: 자리표시자가 없는 문장을 placeholder로 두었습니다" % where)
        for c in self.ex["commits"]:
            msg = self.git.message(c["sha"]) if not c.get("squash") else ""
            for ph in sorted(set(re.findall(r"@[A-Za-z0-9_]+@", msg))):
                covered = any(ph in mc.get("quote", "") for mc in n.get("message_claims", []))
                if not covered:
                    r.look("commit %d message의 자리표시자 %s 가 든 문장이 message_claims에 없습니다" % (c["idx"], ph))
        r.end_sec()

        r.sec("8. 실행 주장")
        for i, b in enumerate(n.get("behaviour", [])):
            if b.get("certainty") == "run":
                ev = b.get("run_evidence") or {}
                t = read_text(ev.get("path", "")) if ev.get("path") else None
                if t is None:
                    r.bad("behaviour %s: 실행 근거 file %r 가 없습니다" % (b.get("id", i), ev.get("path")))
                elif C.wsnorm(ev.get("quote", "")) not in C.wsnorm(t) or not ev.get("quote"):
                    r.bad("behaviour %s: 실행 근거 file에 %r 가 없습니다" % (b.get("id", i), ev.get("quote", "")[:60]))
            elif b.get("certainty") not in ("code", "open"):
                r.bad("behaviour %s: certainty %r" % (b.get("id", i), b.get("certainty")))
        r.end_sec()

        r.sec("9. 수")
        self.numbers()
        r.end_sec()

        r.sec("10. 글 규칙")
        for where, text in C.iter_texts(n):
            if where.startswith(("orphaned", "sources")):
                continue
            for name, hit in C.rule_hits(text):
                r.bad("%s: %s %r" % (where, name, hit))
        r.end_sec()

        r.sec("11. 분량")
        self.volume()
        r.end_sec()

        self.count_open()
        return r

    def inline_refs(self):
        n = self.notes
        for where, text in C.iter_texts(n):
            if where.startswith(("orphaned", "sources")):
                continue
            rev = n["tip"]
            m = re.match(r"units\.(.+?)\.(role|change|line_notes|why|mechanical_reason|cases|risks)", where)
            if m and m.group(1) in self.ex["units"]:
                u = self.ex["units"][m.group(1)]
                rev = u["commit"]
            for mm in C.PATHLINE_RE.finditer(text):
                path, a, b = mm.group(1), int(mm.group(2)), int(mm.group(3) or mm.group(2))
                if "/" not in path and not self.git.exists(rev, path):
                    self.r.bad("%s: %s 는 basename만 썼습니다. 저장소 root부터 씁니다" % (where, mm.group(0)))
                    continue
                lines = self.flines(rev, path)
                if lines is None:
                    self.r.bad("%s: %s 가 %s 에 없습니다" % (where, path, C.short(rev)))
                elif b > len(lines) or a > b:
                    self.r.bad("%s: %s 는 %s 의 file 밖입니다 (%d줄)" % (where, mm.group(0), C.short(rev), len(lines)))
                else:
                    self.r.counts["inline_refs"] += 1

    def numbers(self):
        pool = []
        for c in self.ex["commits"]:
            pool.append(self.git.message(c["sha"]) if not c.get("squash") else c["message"])
            pool.append("%d %d %d %d" % tuple(c["numstat"] + c["unit_sum"]))
        for info in self.ex["files"].values():
            pool.append(info["old_text"])
            pool.append(info["new_text"])
        for u in self.ex["units"].values():
            pool.append("%d %d %d %d %d" % (u["plus"], u["minus"], u["moved_in"], u["moved_out"],
                                            u["plus"] + u["minus"]))
        pool.append("%d %d %d" % (self.ex["changed"], len(self.ex["units"]), len(self.ex["commits"])))
        for s in self.notes.get("sources", []):
            t = read_text(s.get("path", ""))
            if t:
                pool.append(t)
        for p in self.extra_src:
            if os.path.isdir(p):
                for root, _, files in os.walk(p):
                    for f in files:
                        t = read_text(os.path.join(root, f))
                        if t:
                            pool.append(t)
            else:
                t = read_text(p)
                if t:
                    pool.append(t)
        for where, ref in C.iter_refs(self.notes):
            pool.append(str(ref.get("lines", "")))
        pool = "\n".join(pool).replace(",", "")
        seen = set()
        for where, text in C.iter_texts(self.notes):
            if where.startswith(("orphaned", "sources")):
                continue
            t = C.PATHLINE_RE.sub(" ", text)
            t = SHA_RE.sub(" ", t)
            toks = [m.group(0) for m in NUM_RE.finditer(t)]
            toks += [m.group(1).rstrip(".,") for m in UNIT_NUM_RE.finditer(t)]
            for tok in toks:
                num = tok.replace(",", "")
                if not num or num in seen:
                    continue
                seen.add(num)
                if not re.search(r"(?<![\d.])%s(?![\d])" % re.escape(num), pool):
                    self.r.bad("%s: 수 %s 의 출처가 diff, 본문, commit message, source 어디에도 없습니다" % (where, tok))

    def volume(self):
        n = self.notes
        r = self.r
        v = n.get("verdict", {})
        nl = sum(1 for f in ("what", "concern", "next") if v.get(f)) + len(v.get("extra", []))
        if nl > 5:
            r.look("verdict가 %d줄입니다 (다섯 줄까지)" % nl)
        for k, nu in n.get("units", {}).items():
            role = nu.get("role") or {}
            for f, t, top in (("role.does", role.get("does"), 3), ("role.when", role.get("when"), 2),
                              ("change", nu.get("change"), 3), ("why", nu.get("why"), 2)):
                s = len(SENT_END.findall(t or ""))
                if s > top:
                    r.look("%s.%s: %d문장 (%d문장까지)" % (k, f, s, top))
            if len(role.get("short") or "") > 32:
                r.look("%s.role.short: %d자 (32자까지. 함수 목록에 한 줄로 들어간다)" % (k, len(role["short"])))
            if len(nu.get("cases", [])) > 6:
                r.look("%s: cases %d개 (여섯까지)" % (k, len(nu["cases"])))
            if len(nu.get("risks", [])) > 4:
                r.look("%s: risks %d개 (넷까지)" % (k, len(nu["risks"])))
        for c in n.get("commits", []):
            s = len(SENT_END.findall(c.get("background", "")))
            if s > 5:
                r.look("commit %s background: %d문장 (다섯 문장까지)" % (C.short(c.get("sha")), s))
        if len(n.get("behaviour", [])) > 12:
            r.look("behaviour %d행 (열두 행까지)" % len(n["behaviour"]))
        if len(n.get("questions", [])) > 8:
            r.look("questions %d개 (여덟까지)" % len(n["questions"]))
        asked = set()
        for q in n.get("questions", []):
            asked.update(q.get("units", []))
        for k, nu in n.get("units", {}).items():
            t = (nu.get("why_source") or {}).get("type")
            if t in ("own-choice", "none") and k not in asked:
                r.look("%s: why_source가 %s 인데 questions에 이 unit을 묻는 항목이 없습니다" % (k, t))

    def count_open(self):
        n = self.notes
        c = 0
        for nu in n.get("units", {}).values():
            c += sum(1 for x in nu.get("cases", []) if x.get("status") == "unverified")
            c += sum(1 for x in nu.get("risks", []) if x.get("certainty") == "open")
        c += sum(1 for b in n.get("behaviour", []) if b.get("certainty") == "open")
        c += sum(1 for m in n.get("message_claims", []) if m.get("verdict") in ("unverified", "needs-run"))
        self.r.counts["open"] = c


def run_check(notes_path, extra_src=()):
    ck = Checker(notes_path, extra_src)
    res = ck.run()
    return ck, res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("notes")
    ap.add_argument("--src", nargs="*", default=[])
    args = ap.parse_args()
    ck, res = run_check(args.notes, args.src)
    print("dr_check %s" % os.path.abspath(args.notes))
    print("\n".join(res.lines))
    print("\n결함 %d, 볼 것 %d" % (len(res.defects), len(res.looks)))
    sys.exit(1 if res.defects else 0)


if __name__ == "__main__":
    main()
