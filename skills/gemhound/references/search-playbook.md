# Search playbook

## Contents

- Writing queries
- By kind of request
- Something better than X
- Tools for an existing codebase
- Combinations of tools
- When results are poor

## Writing queries

Turn the need into three to six short queries, each from a different angle:

| Angle | "Sync my notes between devices without a cloud" |
|---|---|
| category | `notes sync` |
| mechanism | `crdt notes` |
| property | `local first notes` |
| product replaced | `obsidian sync alternative` |
| audience jargon | `p2p markdown` |

Put the full sentence in `--need`, where long text helps. Do not put `best`, `free` or `open source` in queries, because repositories rarely describe themselves that way.

## By kind of request

**Claude Code skills** (`--kind skill`). Searches skills.sh, GitHub and topics. Verify and inspect `owner/repo//skill-name`, not only the repository. Install counts can come from bundles, so read the SKILL.md: does it add knowledge or tools that Claude lacks, or only restate good practice? Look at bundled scripts, `allowed-tools`, hooks and commands that run on load. Check that it is a real folder with working file links.

**MCP servers** (`--kind mcp`). Searches the official registry, npm and GitHub. Prefer servers from the service's own vendor when they are maintained. Check which credentials are needed, whether there is a read-only mode, whether data passes through someone else's server, and how many tools it adds, since every tool definition costs context.

**Libraries** (`--kind library --language X`). Always set the language. Check that the published package links back to the repository (`verify` does this), the supported runtime versions, and the dependency count. PyPI has no search service, so Python packages are found through GitHub and then checked on PyPI.

**Self-hosted apps and alternatives to paid software** (`--kind app`). Query `<product> alternative` as well as the category. Mine a list such as `awesome-selfhosted/awesome-selfhosted`. Check for features held back for a paid edition, licences that forbid commercial use, the services needed to run it, and whether data can be imported from the old product.

**AI models** (`--kind model`). Uses Hugging Face. Check the licence, size against the user's hardware, gating, and whether weights are safetensors. Find benchmarks not written by the model's authors.

**Agents, automation and templates** (`--kind agent|template`). These age fastest. Give weight to the last commit, and check that the APIs and model names used in the code still exist.

**Underrated projects.** Run `discover` with `--top 30` and look at `GEM` entries and ones found through `hn_comments`. Low stars are not a merit: a gem has working code, tests or real users, and does something better than the popular choice. If you cannot say what, it is not a gem.

## Something better than X

1. `verify X` and `inspect X` first. "Better" needs a baseline, and the user may be happy with it once they see the facts.
2. Find what people dislike: search the web for `X problems`, `moved away from X`, and look at X's most-discussed open issues.
3. `discover --like owner/X -q "<category>" -q "<category> <missing property>"`. Your own queries come first and count most.
4. Put X in the assessment as a candidate. If it wins, say so.

## Tools for an existing codebase

1. `project <path>` shows languages, frameworks, dependencies and what is missing. Nothing is sent anywhere.
2. Read enough of the code to find real pain: hand-written code that a library does better, missing tests, repeated boilerplate, slow or unsafe spots.
3. Choose at most three problems, by how much they cost the user. Search for each separately.
4. Check fit with the runtime versions and licence the project already has.
5. Explain what each tool would replace or change in this codebase, with file names, and what adopting it costs. Leave out tools that only tidy things.

## Combinations of tools

1. Split the goal into roles with clear edges, for example design, coding, testing and deployment.
2. Research each role on its own and pick a winner.
3. Check the joints: overlapping duties, conflicting instructions between skills, version clashes, total context or running cost.
4. Prefer the fewest parts. Drop any whose job another already covers.
5. List them under `combination` in the assessment.

## When results are poor

- Too few: drop the least important word, use the plural or an older term, remove `--language`.
- Off topic: add the word that separates your meaning from the other one.
- Only giants: raise `--top`, or use `--source github_gems --source hn_comments`.
- Only toys: mine a curated list, or search for what established companies use.
- Nothing after three rounds of different wording: it may not exist. Say so, name the nearest partial solutions, and say what is missing from each.
