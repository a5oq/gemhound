# How it works

## Two halves

Claude is good at understanding a need and reading code. It is bad at remembering which facts it really checked. So the work is split:

- **The skill** ([SKILL.md](../skills/gemhound/SKILL.md)) tells Claude how to run the research.
- **The tool** (`scripts/gemhound.py`) searches, fetches, clones, scans and scores. Everything it checks goes into a log for that search. Status, confidence and scores come from the log.

Claude cannot set a status by hand. The assessment it writes holds its reading of the requirements and one score with a reason; the tool refuses projects that were never verified.

## Search

Each query goes to every source that suits the kind of request, at the same time. Results are grouped by repository, so a package, a repository and a discussion about the same project become one candidate, even if the project was renamed.

Order depends on how well the project's own words cover the request, and on agreement between sources. The printed list is then filled in three lanes: best matches, established projects, and small active ones (`GEM`). Without lanes, either new toys or famous giants fill the whole list. Popularity decides who gets into the established lane, but it never adds to a final score.

| Source | Finds | Needs a key |
|---|---|---|
| GitHub search, topics and low-star search | repositories | no |
| GitLab, Codeberg | repositories | no |
| npm, crates.io, RubyGems, Packagist, NuGet | packages | no |
| skills.sh | agent skills | no |
| MCP Registry | MCP servers | no |
| Hugging Face | models and spaces | no |
| Hacker News stories and comments, Stack Exchange | discussions and mentions | no |
| PullPush | older Reddit posts, slowly | no |
| YouTube Data API | videos | yes, optional |

Verification adds ecosyste.ms, deps.dev, OpenSSF Scorecard, OSV, package registries and GitHub's public feeds. Reddit, Product Hunt, blogs and forums are left to the agent's web search.

## Scores

| Criterion | Weight | Basis |
|---|---:|---|
| Functionality and reliability | 25 | Claude's score, with a reason |
| Relevance to the request | 25 | answers to each requirement |
| Code quality | 10 | tests, CI results, stubs, lockfiles |
| Security | 10 | advisories, Scorecard, code findings |
| Maintenance | 10 | commits, releases, issues closed |
| Installation and usability | 10 | packages, releases, setup docs |
| Cost and licensing | 5 | licence class |
| Independent evidence | 5 | curated lists, discussion, downloads, confirmed pages |

Profiles for `production`, `security`, `prototype`, `commercial` and `learning` shift these weights. Single weights can be changed too.

- A failed must-have, an unexplained serious finding or a dead project rules a candidate out, whatever its score.
- Anything unknown scores 5 of 10 and lowers confidence.
- Projects under 60 are not recommended. If none passes, the report says that nothing suitable was found.
- The winner is recomputed with every weight raised and lowered. The report says how often it still wins, and calls a lead under 3 points a near tie.

Confidence is a separate number: metadata 20, source 25, passing upstream CI 10, sandbox test up to 30, independent sources up to 15.

## Limits of the method

- Functionality is a judgement by the model reading code. The reason is printed so that you can check it.
- The source scan finds known patterns only.
- Downloads, curated lists and Hacker News are partly measures of popularity. Together with other evidence they carry 5 points of 100.

## Adding to it

A search source is one function in `ghlib/providers.py` and one line in its registry. See [CONTRIBUTING.md](../CONTRIBUTING.md).
