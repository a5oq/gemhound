# Assessment file

Write this JSON, then run `gemhound report assessment.json -o report.md`. Every candidate must have been through `verify` in the same run.

```json
{
  "need": "Networking library for a 4-player co-op Unity game",
  "requirements": [
    {"id": "client prediction", "must": true},
    {"id": "Unity 6 support", "must": true},
    {"id": "Steam transport"}
  ],
  "profile": "production",
  "candidates": [
    {
      "repo": "FirstGearGames/FishNet",
      "best_for": "Co-op games that need prediction without fees",
      "meets": {"client prediction": "yes", "Unity 6 support": "yes", "Steam transport": "partial"},
      "functionality": {"score": 8, "why": "prediction code read in Runtime/; upstream CI passing; not run here"},
      "pros": ["Prediction is built in"],
      "cons": ["Steam transport is a separate download"],
      "compat": "Unity 2021.3 and later",
      "cost": "Free; optional paid support",
      "install": "Add the package by Git URL in the Unity Package Manager",
      "docs": "https://fish-networking.gitbook.io/docs",
      "videos": [{"title": "Getting started", "url": "https://www.youtube.com/watch?v=..."}],
      "cleared": {"curl-pipe-shell": "only in the CI helper, never shipped"}
    }
  ],
  "rejected": [{"repo": "owner/name", "why": "tutorial project, not a library"}],
  "combination": [{"role": "Transport", "repo": "owner/name", "why": "Steam relay"}],
  "verdict": "Two or three sentences: what to use and what would change the answer."
}
```

Only `candidates` with `repo` and `functionality` are required, plus either `requirements` with `meets`, or a `relevance` score with a reason. The example shows the format; it is not a finding.

- `meets`: `yes`, `partial`, `no` or `unknown`. Must-haves count double, and a `no` on one rules the candidate out. Say `yes` only if you saw it in code, docs or a test.
- `functionality`: 9-10 needs a passed sandbox test or strong independent proof. 7-8 is complete code with tests or wide real use. 5-6 looks right but has little proof. Below 5, important parts are missing.
- `overrides`: replaces a computed score, for example `{"install": {"score": 3, "why": "needs a Kafka cluster"}}`. The report marks it as adjusted.
- `paid: true`: keeps it from being named the best open-source option.

## Weights

| Criterion | Default | Comes from |
|---|---:|---|
| Functionality and reliability | 25 | you, with a reason |
| Relevance to the request | 25 | your requirement answers |
| Code quality | 10 | tests, CI results, stubs, lockfiles |
| Security | 10 | advisories, OpenSSF Scorecard, code findings |
| Maintenance | 10 | commits, releases, issues closed |
| Installation and usability | 10 | packages, releases, setup docs, containers |
| Cost and licensing | 5 | licence class |
| Independent evidence | 5 | curated lists, discussion, downloads, confirmed pages |

Choose a profile to match the user's priorities: `default`, `production`, `security`, `prototype`, `commercial` or `learning`. Change one weight with `--weight security=25`; the rest are rescaled. Set these from what the user said, before you see the scores.

Projects below 60 are listed as considered, not recommended. The report also says how often the winner still wins when the weights change. If the lead is under 3 points, call it close.
