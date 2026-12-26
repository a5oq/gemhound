"""Scoring. Quality and confidence are computed separately, from recorded evidence.

Relevance comes from requirement checks and functionality from the agent, with a
written reason. Everything else is calculated from the ledger, and an override
needs a reason too.
"""
import math

from .models import days_since, parse_ref
from .verify import license_name

CRITERIA = {
    "functionality": "Functionality and reliability", "relevance": "Relevance to the request",
    "code_quality": "Code quality", "security": "Security", "maintenance": "Maintenance",
    "install": "Installation and usability", "cost_license": "Cost and licensing", "evidence": "Independent evidence"}
PROFILES = {
    "default": {"functionality": 25, "relevance": 25, "code_quality": 10, "security": 10, "maintenance": 10,
                "install": 10, "cost_license": 5, "evidence": 5},
    "production": {"functionality": 25, "relevance": 20, "code_quality": 10, "security": 15, "maintenance": 15,
                   "install": 5, "cost_license": 5, "evidence": 5},
    "security": {"functionality": 20, "relevance": 20, "code_quality": 10, "security": 30, "maintenance": 10,
                 "install": 3, "cost_license": 2, "evidence": 5},
    "prototype": {"functionality": 25, "relevance": 30, "code_quality": 5, "security": 5, "maintenance": 5,
                  "install": 20, "cost_license": 5, "evidence": 5},
    "commercial": {"functionality": 22, "relevance": 22, "code_quality": 8, "security": 12, "maintenance": 10,
                   "install": 6, "cost_license": 16, "evidence": 4},
    "learning": {"functionality": 15, "relevance": 30, "code_quality": 25, "security": 3, "maintenance": 7,
                 "install": 12, "cost_license": 3, "evidence": 5},
}
LICENSE_SCORE = {"permissive": 10, "weak-copyleft": 8.5, "strong-copyleft": 7, "network-copyleft": 6, "custom": 4,
                 "restricted": 3, "none": 1}
OPEN_SOURCE = ("permissive", "weak-copyleft", "strong-copyleft", "network-copyleft")
MEETS = {"yes": 1.0, "partial": 0.5, "unknown": 0.3, "no": 0.0}
# Below this score a project is listed as considered, not recommended.
MIN_RECOMMEND = 60
STATUS = ("Successfully tested", "Independently verified", "Source-code inspected", "Documentation verified",
          "Unverified", "Broken or abandoned")


class AssessmentError(ValueError):
    pass


def weights(profile="default", changes=None):
    if profile not in PROFILES:
        raise AssessmentError("unknown profile %r; use one of: %s" % (profile, ", ".join(PROFILES)))
    values = dict(PROFILES[profile])
    for name, value in (changes or {}).items():
        if name not in CRITERIA:
            raise AssessmentError("unknown criterion %r; use one of: %s" % (name, ", ".join(CRITERIA)))
        if value < 0:
            raise AssessmentError("weights cannot be negative")
        values[name] = value
    total = sum(values.values())
    if not total:
        raise AssessmentError("weights add up to zero")
    return {k: 100.0 * v / total for k, v in values.items()}


def _clamp(value):
    return round(max(0.0, min(10.0, value)), 1)


def gather(run, ref):
    """Everything the ledger holds about one candidate."""
    pages = {}
    for entry in run.evidence(ref, "page"):
        pages[entry["data"]["url"]] = entry["data"]
    return {"facts": run.latest(ref, "facts"), "source": run.latest(ref, "source"),
            "sandbox": run.latest(ref, "sandbox"), "pages": list(pages.values())}


def _independent(ev):
    good = [p for p in ev["pages"] if p.get("state") == "confirmed" and p.get("independent")
            and p.get("kind") in ("review", "benchmark", "usage", "video")]
    return {p["domain"]: p for p in good}


def status(ev):
    """Verification status earned by the recorded evidence."""
    facts = ev["facts"]
    if facts and any(level == "stop" for level, _, _ in facts.get("flags", [])):
        return "Broken or abandoned"
    if ev["sandbox"] and ev["sandbox"].get("passed"):
        return "Successfully tested"
    if len(_independent(ev)) >= 2:
        return "Independently verified"
    if ev["source"]:
        return "Source-code inspected"
    if any(p.get("state") == "confirmed" and p.get("kind") == "docs" for p in ev["pages"]):
        return "Documentation verified"
    return "Unverified"


def confidence(ev):
    """0-100: how much of the picture rests on checks, not on assumptions."""
    points, basis = 0, []
    facts, source, sandbox = ev["facts"], ev["source"], ev["sandbox"]
    if facts and facts.get("exists"):
        points += 20
        basis.append("metadata checked")
    if source:
        points += 25
        basis.append("source inspected")
        if "success" in _ci_summary(source):
            points += 10
            basis.append("upstream CI passing")
    if sandbox and sandbox.get("passed"):
        points += 30 if sandbox.get("expect") else 22
        basis.append("ran in sandbox")
    outside = len(_independent(ev))
    if outside:
        points += min(15, 7.5 * outside)
        basis.append("%d independent source%s" % (outside, "" if outside == 1 else "s"))
    label = "High" if points >= 70 else "Medium" if points >= 45 else "Low"
    return int(points), label, basis


def _ci_summary(source):
    states = set((source.get("ci") or {}).values())
    if not states:
        return "unknown"
    return "success" if states <= {"passing"} else "mixed" if "passing" in states else "failing"


# --- computed criteria ----------------------------------------------------

def score_maintenance(f):
    if not f or not f.get("exists"):
        return None, "not checked"
    if f.get("archived"):
        return 0.0, "archived"
    age = days_since(f.get("last_commit") or f.get("pushed"))
    if age is None:
        return None, "no commit date"
    total = 5 if age <= 30 else 4.5 if age <= 90 else 3.5 if age <= 180 else 2 if age <= 365 else 0
    why = ["last commit %s" % ("today" if age == 0 else "1 day ago" if age == 1 else "%d days ago" % age)]
    if "releases" in f:
        recent = f["releases"]["past_year"]
        total += 2.5 if recent >= 3 else 1.5 if recent else 0
        why.append("%s release%s in a year" % ("10+" if recent >= 10 else recent, "" if recent == 1 else "s"))
    else:
        total += 1
    year = f.get("issues") or {}
    opened, closed = year.get("past_year_issues_count") or 0, year.get("past_year_issues_closed_count") or 0
    if opened >= 3:
        ratio = min(1.0, closed / opened)
        total += 1.5 * ratio
        why.append("%d%% of the year's issues closed" % (100 * ratio))
    else:
        total += 0.75
    people = f.get("committers") or 0
    total += 1 if people >= 10 else 0.5
    return _clamp(total), ", ".join(why)


def score_security(f, source, cleared):
    if not f and not source:
        return None, "not checked"
    f, why, total = f or {}, [], 6.0
    card = f.get("scorecard")
    if card and card.get("score") is not None:
        total += (card["score"] - 5) * 0.4
        why.append("OpenSSF Scorecard %.1f" % card["score"])
    for p in f.get("packages") or []:
        if p.get("advisories"):
            total -= min(4, 2 * len(p["advisories"]))
            why.append("%d known advisories" % len(p["advisories"]))
        elif p.get("advisories") == []:
            total += 1
            why.append("no advisories for the latest release")
            break
    codes = {c for _, c, _ in f.get("flags", [])}
    total -= "PAST_MALWARE" in codes
    total -= 2 * ("PACKAGE_MISMATCH" in codes) + 1.5 * ("DANGEROUS_WORKFLOW" in codes) + 0.5 * ("INSTALL_SCRIPT" in codes) \
        + 2 * ("PICKLE_WEIGHTS" in codes)
    if source:
        open_high = open_findings(source, cleared)
        medium = sum(1 for x in source["findings"] if x["level"] == "medium" and x["id"] not in cleared)
        total += -4 if open_high else 1.5 if not medium else 0
        total -= min(1.5, 0.5 * medium)
        total += 0.5 * bool(source.get("security_policy"))
        why.append("%d serious and %d minor code findings" % (len(open_high), medium))
    else:
        total = min(total, 6.5)
        why.append("code not inspected")
    return _clamp(total), ", ".join(why)


def open_findings(source, cleared):
    return [x for x in (source or {}).get("findings", []) if x["level"] == "high" and x["id"] not in cleared]


def score_code(source, ref):
    if not source:
        return None, "code not inspected"
    if ref.skill or (source["skills"] and source["code_lines"] < 300):
        problems = sum(len(s["problems"]) for s in source["skills"])
        return _clamp(8 - problems), "%d skill format problems" % problems
    total, why = 4.0, []
    ratio = source["test_files"] / max(1, source["code_files"])
    total += 2.5 if ratio >= 0.1 else 1.2 if source["test_files"] else 0
    why.append("%d test files for %d code files" % (source["test_files"], source["code_files"]))
    total += 1 if source["workflows"] else 0
    ci = _ci_summary(source)
    total += {"success": 1.5, "mixed": 0.5, "failing": -1}.get(ci, 0)
    if ci != "unknown":
        why.append("upstream CI " + ("passing" if ci == "success" else ci))
    total += 0.5 * bool(source["lockfiles"]) + 0.5 * (source["readme_words"] > 150)
    if source["code_lines"] < 50:
        total -= 3
    if any("stub" in v for v in source["verdicts"]):
        total -= 2
        why.append("stub code present")
    return _clamp(total), ", ".join(why)


def score_install(f, source, ref):
    if not f and not source:
        return None, "not checked"
    if ref.skill:
        return 9.0, "installs as a skill folder"
    f, total, why = f or {}, 4.0, []
    packages = [p for p in f.get("packages") or [] if p.get("links_back") is not False and not p.get("deprecated")]
    if packages:
        total += 2.5
        why.append("published as %s:%s" % (packages[0]["ecosystem"], packages[0]["name"]))
    if (f.get("releases") or {}).get("latest"):
        total += 1
        why.append("tagged releases")
    if source:
        if source["readme_install"]:
            total += 1.5
            why.append("documented setup")
        if any("ocker" in m or "compose" in m for m in source["manifests"]):
            total += 1
            why.append("container files")
    return _clamp(total), ", ".join(why) or "no packages, releases or setup docs seen"


def score_license(f):
    if not f or not f.get("exists"):
        return None, "not checked"
    kind = f.get("license_class", "none")
    return float(LICENSE_SCORE[kind]), "%s (%s)" % (license_name(f), kind)


def score_evidence(f, ev):
    if not f or not f.get("exists"):
        return None, "not checked"
    total, why = 0.0, []
    lists = f.get("awesome_lists") or 0
    if lists:
        total += min(3, 1 + math.log2(lists) * 0.6)
        why.append("on %d curated list%s" % (lists, "" if lists == 1 else "s"))
    hn = f.get("hacker_news")
    if hn:
        total += 2.5 if hn["points"] >= 100 else 1.5 if hn["points"] >= 20 else 0.5
        why.append("Hacker News %d points" % hn["points"])
    used = max([p.get("downloads_month") or 0 for p in f.get("packages") or []] + [f.get("downloads") or 0, 0])
    if used >= 1000:
        total += min(2.5, (math.log10(used) - 2) * 0.6)
        why.append("%s downloads a month" % compact(used))
    outside = _independent(ev)
    if outside:
        total += min(4, 2 * len(outside))
        why.append("confirmed by " + ", ".join(sorted(outside)[:3]))
    return _clamp(total), ", ".join(why) or "none found"


def compact(number):
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if number >= size:
            return "%.3g%s" % (number / size, unit)
    return str(int(number))


# --- assessment -----------------------------------------------------------

def _judged(entry, name, label):
    value = entry.get(name)
    if not isinstance(value, dict) or not isinstance(value.get("score"), (int, float)) or not str(value.get("why") or "").strip():
        raise AssessmentError('%s: "%s" needs {"score": 0-10, "why": "evidence"}' % (label, name))
    if not 0 <= value["score"] <= 10:
        raise AssessmentError("%s: %s score must be between 0 and 10" % (label, name))
    return float(value["score"]), str(value["why"])


def _relevance(entry, requirements, label):
    if not requirements:
        return _judged(entry, "relevance", label) + ([],)
    meets = entry.get("meets") or {}
    total = weight_sum = 0.0
    missed, unknown, partial = [], [], []
    for req in requirements:
        answer = str(meets.get(req["id"], "unknown")).lower()
        if answer not in MEETS:
            raise AssessmentError('%s: meets[%r] must be yes, partial, no or unknown' % (label, req["id"]))
        weight = 2.0 if req.get("must") else 1.0
        total += weight * MEETS[answer]
        weight_sum += weight
        if answer == "no" and req.get("must"):
            missed.append(req["id"])
        unknown += [req["id"]] if answer == "unknown" else []
        partial += [req["id"]] if answer in ("partial", "no") else []
    why = "%d of %d requirements fully met" % (len(requirements) - len(unknown) - len(partial), len(requirements))
    if partial:
        why += "; short on " + ", ".join(partial)
    if unknown:
        why += "; unknown: " + ", ".join(unknown)
    return _clamp(10 * total / weight_sum), why, missed


def evaluate(run, assessment, profile=None, changes=None):
    """Score every candidate in an assessment. Returns the full ranking."""
    if not isinstance(assessment, dict) or not isinstance(assessment.get("candidates"), list) or not assessment["candidates"]:
        raise AssessmentError('assessment needs a non-empty "candidates" list')
    requirements = assessment.get("requirements") or []
    if any(not isinstance(r, dict) or not r.get("id") for r in requirements):
        raise AssessmentError('each requirement needs an "id"')
    merged = dict(assessment.get("weights") or {})
    merged.update(changes or {})
    profile = profile or assessment.get("profile") or "default"
    weight = weights(profile, merged)
    rows, seen = [], set()
    for entry in assessment["candidates"]:
        ref = parse_ref(entry.get("repo", ""))
        if not ref:
            raise AssessmentError("not a repository: %r" % entry.get("repo"))
        if ref.key in seen:
            raise AssessmentError("%s is listed twice" % ref.short)
        seen.add(ref.key)
        ev = gather(run, ref)
        if not ev["facts"]:
            raise AssessmentError("%s was never verified in this run; run: verify %s" % (ref.short, ref.short))
        cleared = entry.get("cleared") or {}
        relevance, relevance_why, missed = _relevance(entry, requirements, ref.short)
        scores = {
            "functionality": _judged(entry, "functionality", ref.short), "relevance": (relevance, relevance_why),
            "code_quality": score_code(ev["source"], ref), "security": score_security(ev["facts"], ev["source"], cleared),
            "maintenance": score_maintenance(ev["facts"]), "install": score_install(ev["facts"], ev["source"], ref),
            "cost_license": score_license(ev["facts"]), "evidence": score_evidence(ev["facts"], ev)}
        for name in entry.get("overrides") or {}:
            if name not in scores or name in ("functionality", "relevance"):
                raise AssessmentError("%s: cannot override %r" % (ref.short, name))
            value, why = _judged(entry["overrides"], name, ref.short)
            scores[name] = (value, "adjusted by reviewer: " + why)
        # Unknown is neutral. It costs confidence instead of quietly helping or hurting.
        filled = {k: (5.0 if v is None else v) for k, (v, _) in scores.items()}
        blocked = [text for level, _, text in ev["facts"].get("flags", []) if level == "stop"]
        blocked += ["misses a must-have: " + m for m in missed]
        blocked += ["unexplained serious finding: %s in %s" % (x["id"], x["file"]) for x in open_findings(ev["source"], cleared)][:3]
        if ev["sandbox"] and not ev["sandbox"].get("passed") and entry.get("sandbox_failure_is_real"):
            blocked.append("failed its sandbox test: " + str(entry["sandbox_failure_is_real"]))
        points, label, basis = confidence(ev)
        rows.append({
            "ref": ref, "entry": entry, "evidence": ev, "filled": filled, "blocked": blocked,
            "scores": {k: {"score": v, "why": w} for k, (v, w) in scores.items()},
            "total": round(sum(filled[k] * weight[k] for k in CRITERIA) / 10, 1),
            "status": status(ev), "confidence": points, "confidence_label": label, "basis": basis})
    rows.sort(key=lambda r: (bool(r["blocked"]), -r["total"], -r["confidence"], r["ref"].key))
    return {"rows": rows, "weights": weight, "profile": profile, "stability": stability(rows, weight)}


def stability(rows, weight):
    """Does the winner survive different priorities? Tries each profile and each criterion at half and double weight."""
    eligible = [r for r in rows if not r["blocked"] and r["total"] >= MIN_RECOMMEND]
    if len(eligible) < 2:
        return None
    variants = [{k: float(v) for k, v in p.items()} for p in PROFILES.values()]
    for name in CRITERIA:
        for factor in (0.5, 2.0):
            variants.append(dict(weight, **{name: weight[name] * factor}))
    winner, losses = eligible[0], {}
    for variant in variants:
        total = sum(variant.values())
        best = max(eligible, key=lambda r: sum(r["filled"][k] * variant[k] for k in CRITERIA) / total)
        if best is not winner:
            losses[best["ref"].short] = losses.get(best["ref"].short, 0) + 1
    return {"tried": len(variants), "held": len(variants) - sum(losses.values()), "losses": losses,
            "margin": round(winner["total"] - eligible[1]["total"], 1)}
