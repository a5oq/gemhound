# Research modes

Modes set how much evidence is enough, not how long to stay busy. Stop early when more checking would not change the answer, and say which mode you used.

## Quick

1. One `discover` with three queries.
2. `verify` 4 to 6 candidates in one command.
3. `inspect --readme` the top two.
4. One web search for opinions on the leader. Record a useful page with `evidence`.
5. Answer. Confidence will usually be medium, which is fine if you say so.

## Deep

1. `discover --mode deep` with four to six queries. This adds GitLab, Codeberg, Stack Exchange, a Reddit archive and, with a key, YouTube.
2. `mine` one or two relevant awesome lists. `discover` prints some under "lists to mine".
3. Web searches for what the tool cannot reach: Reddit and forum opinion, comparison articles, complaints about the leader, videos.
4. If good new names turn up, search again with `--run <id>`. That adds to the same pool.
5. `verify` 8 to 12. Include the popular default even if you expect to reject it, because the user will ask about it.
6. `inspect` the top five. For each must-have, find the code or test that implements it.
7. Aim for two independent sources for the leader, and look for negative reports as hard as for positive ones.
8. Offer a sandbox test of the winner if a container runtime is available.

## Extreme

Everything in deep, and:

1. `discover --mode extreme` in two or more rounds, using vocabulary learned in the first one.
2. Search from the other direction: dependents of a core library, forks of an abandoned leader, `--like` on the best candidate.
3. `verify` 15 to 20 and `inspect` the top eight.
4. Read the core module of each finalist, its error handling and its tests. Read the open issues about data loss, security and crashes.
5. Ask the user once to approve sandbox tests, listing every command. Run the same task in each finalist, so the results can be compared.
6. Report what you could not check.

## When time or quota runs out

GitHub allows ten searches a minute and 60 lookups an hour without a token. The tool waits for the search quota when it has to, and uses other sources for lookups. If GitHub search still fails, run `discover` again before concluding anything, because the best-known projects may be missing. `GITHUB_TOKEN` raises both limits, and a token with no scopes is enough.
