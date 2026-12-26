"""Render the ranked assessment as Markdown. Every number comes from the ledger."""
import datetime as dt
import re

from . import __version__
from .models import clean
from .rank import CRITERIA, MIN_RECOMMEND, OPEN_SOURCE, compact
from .verify import license_name


def _cell(text, limit=200):
    return clean(text, limit).replace("|", "\\|")


def pick_open(rows):
    return next((r for r in rows if not r["blocked"] and not r["entry"].get("paid")
                 and r["evidence"]["facts"].get("license_class") in OPEN_SOURCE), None)


def pick_gem(rows, max_stars):
    small = [r for r in rows if not r["blocked"] and (r["evidence"]["facts"].get("stars") or 0) <= max_stars]
    return small[:2]


def advantages(winner, other, weight):
    """Criteria that decide the gap between two candidates, largest first."""
    gaps = [(round((winner["filled"][k] - other["filled"][k]) * weight[k] / 10, 1), k) for k in CRITERIA]
    ahead = sorted((g for g in gaps if g[0] >= 0.5), reverse=True)[:3]
    behind = sorted(g for g in gaps if g[0] <= -0.5)[:2]
    return ahead, behind


def _links(entry, links):
    """Drop dead links and mark the ones that could not be checked."""
    def ok(url):
        return links.get(url, "unchecked") != "missing"

    def show(title, url):
        note = "" if links.get(url) == "ok" else " (link not confirmed)"
        return "[%s](%s)%s" % (_cell(title, 90).replace("[", "(").replace("]", ")"), url, note)
    docs = [show("Documentation", entry["docs"])] if entry.get("docs") and ok(entry["docs"]) else []
    videos = [show(v.get("title") or "Video", v["url"]) for v in entry.get("videos") or [] if v.get("url") and ok(v["url"])]
    return docs, videos


def all_links(assessment):
    urls = []
    for entry in assessment["candidates"]:
        urls += [entry["docs"]] if entry.get("docs") else []
        urls += [v["url"] for v in entry.get("videos") or [] if v.get("url")]
    return urls


def verdict_warning(result, assessment):
    """The verdict is written by hand, so it can contradict the computed ranking."""
    best = next((r for r in result["rows"] if not r["blocked"] and r["total"] >= MIN_RECOMMEND), None)
    text = re.sub(r"[-_.\s/]+", "", str(assessment.get("verdict") or "").lower())

    def position(row):
        found = [text.find(re.sub(r"[-_.\s/]+", "", n.lower())) for n in (row["ref"].short, row["ref"].skill or row["ref"].name)]
        return min([f for f in found if f >= 0], default=None)
    if not best or not text:
        return None
    named = [(position(r), r["ref"].short) for r in result["rows"] if position(r) is not None]
    if named and min(named)[1] != best["ref"].short:
        return "the verdict leads with %s, but %s scored highest. Check the facts again, then make the two agree." % (min(named)[1], best["ref"].short)
    return None


def table(result):
    """Compact ranking for the terminal."""
    lines = []
    for i, r in enumerate(result["rows"], 1):
        mark = "OUT" if r["blocked"] else "%3d" % i
        lines.append("%s  %-42s %5.1f/100  %-22s confidence %d (%s)" % (
            mark, r["ref"].short[:42], r["total"], r["status"], r["confidence"], r["confidence_label"]))
        lines.append("     " + "  ".join("%s %s" % (k, "?" if v["score"] is None else "%g" % v["score"])
                                          for k, v in r["scores"].items()))
        lines += ["     ! " + b for b in r["blocked"]]
    s = result["stability"]
    if s:
        lines.append("Lead over second place: %.1f points. Winner held in %d of %d weightings%s." % (
            s["margin"], s["held"], s["tried"],
            "" if not s["losses"] else "; otherwise " + ", ".join("%s (%d)" % kv for kv in s["losses"].items())))
    return "\n".join(lines)


def markdown(result, assessment, run_info, links, gem_max_stars):
    rows, weight = result["rows"], result["weights"]
    eligible = [r for r in rows if not r["blocked"] and r["total"] >= MIN_RECOMMEND]
    weak = [r for r in rows if not r["blocked"] and r["total"] < MIN_RECOMMEND]
    out = ["# %s" % clean(assessment.get("title") or assessment.get("need") or run_info["need"], 120), ""]
    if not eligible:
        out += ["**No suitable solution found.** Every candidate was ruled out or scored too low to recommend; the reasons are below.", ""]
        out += [clean(assessment["verdict"], 2000), ""] if assessment.get("verdict") else []
    else:
        out += _summary(eligible, assessment, weight, result, gem_max_stars)
        for index, row in enumerate(eligible):
            out += _candidate(row, index == 0, links)
    if weak:
        out += ["## Considered, not recommended", ""]
        for r in weak:
            low = sorted(CRITERIA, key=lambda k: (r["filled"][k] - 7) * weight[k])[:2]
            out.append("- [%s](%s), %.1f/100, %s: weakest on %s" % (r["ref"].short, r["ref"].url, r["total"], r["status"].lower(), "; ".join(
                "%s (%s)" % (CRITERIA[k].lower(), clean(r["scores"][k]["why"], 160)) for k in low)))
        out.append("")
    ruled_out = [(r["ref"].short, r["ref"].url, "; ".join(r["blocked"])) for r in rows if r["blocked"]]
    ruled_out += [(clean(x.get("repo"), 80), "", clean(x.get("why"), 300)) for x in assessment.get("rejected") or []]
    if ruled_out:
        out += ["## Ruled out", ""]
        out += ["- %s: %s" % ("[%s](%s)" % (n, u) if u else "`%s`" % n, why) for n, u, why in ruled_out] + [""]
    out += _method(result, run_info, rows)
    return "\n".join(out).rstrip() + "\n"


def _summary(eligible, assessment, weight, result, gem_max_stars):
    best = eligible[0]
    out = ["**Best overall: [%s](%s)**, %.1f/100, %s, %s confidence." % (
        best["ref"].short, best["ref"].url, best["total"], best["status"].lower(), best["confidence_label"].lower()), ""]
    if assessment.get("verdict"):
        out += [clean(assessment["verdict"], 2000), ""]
    out += ["| | Project | Score | Verification | Confidence | Best for |", "|---|---|---:|---|---|---|"]
    free, gems = pick_open(eligible), pick_gem(eligible, gem_max_stars)
    for i, r in enumerate(eligible):
        role = ["Best overall"] if i == 0 else ["Alternative"]
        role += ["best open source"] if r is free else []
        role += ["hidden gem"] if r in gems else []
        out.append("| %s | [%s](%s) | %.1f | %s | %s (%d) | %s |" % (
            ", ".join(role), r["ref"].short, r["ref"].url, r["total"], r["status"], r["confidence_label"], r["confidence"],
            _cell(r["entry"].get("best_for", ""), 120)))
    out.append("")
    if not free:
        out += ["None of the recommended options is open source.", ""]
    if not gems:
        out += ["No lesser-known project scored well enough to recommend.", ""]
    if len(eligible) > 1:
        out += ["## Why %s wins" % best["ref"].short, ""]
        for other in eligible[1:]:
            ahead, behind = advantages(best, other, weight)
            text = "- Over %s (%+.1f points): " % (other["ref"].short, best["total"] - other["total"])
            text += "ahead on " + "; ".join("%s (%s against %s)" % (
                CRITERIA[k].lower(), best["scores"][k]["why"], other["scores"][k]["why"]) for _, k in ahead) if ahead \
                else "no single criterion separates them"
            if behind:
                text += ". Behind on " + ", ".join(CRITERIA[k].lower() for _, k in behind)
            out.append(text + ".")
        s = result["stability"]
        note = "The winner stayed first in %d of %d alternative weightings" % (s["held"], s["tried"])
        note += "." if not s["losses"] else "; %s would win in the others." % " or ".join(s["losses"])
        if s["margin"] < 3:
            note = "**This is close to a tie** (%.1f points). " % s["margin"] + note
        out += ["", note, ""]
    stack = assessment.get("combination") or []
    if stack:
        out += ["## Recommended combination", ""]
        out += ["- **%s**: %s" % (clean(x.get("role"), 80), clean(x.get("repo"), 80)
                                    + (" - " + clean(x["why"], 300) if x.get("why") else "")) for x in stack] + [""]
    return out


def _candidate(r, winner, links):
    entry, f, source, sandbox = r["entry"], r["evidence"]["facts"], r["evidence"]["source"], r["evidence"]["sandbox"]
    docs, videos = _links(entry, links)
    numbers = []
    if f.get("stars") is not None:
        numbers.append("%s stars" % compact(f["stars"]))
    if f.get("last_commit") or f.get("pushed"):
        numbers.append("last commit %s" % str(f.get("last_commit") or f["pushed"])[:10])
    if (f.get("releases") or {}).get("latest"):
        numbers.append("release %s (%s)" % (clean(f["releases"]["latest"]["tag"], 40), f["releases"]["latest"]["date"]))
    numbers.append("licence %s" % license_name(f))
    out = ["## %s%s" % (r["ref"].short, " (recommended)" if winner else ""), "",
           "%s  " % clean(f.get("description"), 240), "%s." % ", ".join(numbers), "",
           "Repository: %s" % r["ref"].url]
    out += ["", " · ".join(docs + videos)] if docs or videos else []
    for title, key in (("Advantages", "pros"), ("Disadvantages", "cons")):
        if entry.get(key):
            out += ["", "**%s**" % title, ""] + ["- " + clean(x, 300) for x in entry[key]]
    if entry.get("compat"):
        out += ["", "**Compatibility:** " + clean(entry["compat"], 400)]
    if entry.get("cost"):
        out += ["", "**Cost:** " + clean(entry["cost"], 300)]
    if entry.get("install"):
        out += ["", "**Install**", "", "```sh", str(entry["install"]).replace("```", "").strip(), "```"]
    warnings = [text for level, _, text in f.get("flags", []) if level != "stop"]
    if source:
        for x in source["findings"]:
            if x["level"] == "high" or (x["level"] == "medium" and len(warnings) < 8):
                note = (entry.get("cleared") or {}).get(x["id"])
                warnings.append("%s (`%s:%d`)%s" % (x["meaning"], x["file"], x["line"],
                                                   ". Reviewed: " + clean(note, 240) if note else ""))
        warnings += source["verdicts"]
    out += ["", "**Security and risks**", ""] + (["- " + clean(w, 420) for w in warnings] or
                                                ["- Nothing flagged by the checks that ran. That is not a security audit."])
    out += ["", "**Verification: %s.** Confidence %d/100 (%s)." % (r["status"], r["confidence"], ", ".join(r["basis"]) or "nothing checked")]
    if sandbox:
        stage = sandbox.get("run_result") or sandbox.get("setup_result") or {}
        out += ["Sandbox test %s: `%s` in `%s` at commit `%s`, exit code %s." % (
            "passed" if sandbox["passed"] else "**failed** during " + sandbox["stage"], clean(sandbox["run"], 200),
            sandbox["image"], (sandbox.get("commit") or "")[:10], stage.get("exit"))]
    else:
        out += ["Not executed; whether it runs is judged from source, docs and reports."]
    out += ["", "| Criterion | Score | Basis |", "|---|---:|---|"]
    out += ["| %s | %s | %s |" % (CRITERIA[k], "unknown" if v["score"] is None else "%g" % v["score"], _cell(v["why"], 240))
            for k, v in r["scores"].items()]
    return out + [""]


def _method(result, info, rows):
    calls = [s for search in info.get("searches", []) for s in search["status"].items()]
    working = sorted({name for name, s in calls if s["hits"]})
    failed = sorted({"%s (%s)" % (name, s["errors"][0]) for name, s in calls if s["errors"] and not s["hits"]})
    changed = "" if result["profile"] == "default" else ", %s profile" % result["profile"]
    rounds = len(info.get("searches", []))
    out = ["## How this was checked", "",
           "- %d candidates from %d search round%s, %d assessed in depth. Sources that answered: %s." % (
               len(info.get("candidates", {})), rounds, "" if rounds == 1 else "s", len(rows), ", ".join(working) or "none")]
    if failed:
        out.append("- Sources that failed: %s." % "; ".join(failed))
    out.append("- Weights%s: %s." % (changed, ", ".join("%s %.0f%%" % (CRITERIA[k].lower(), v) for k, v in result["weights"].items())))
    out.append("- Quality scores and confidence are separate. An unknown criterion counts as 5 out of 10 and lowers confidence.")
    out.append("- Gemhound %s, run `%s`, %s." % (__version__, info["id"], dt.date.today().isoformat()))
    return out
