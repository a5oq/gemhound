# Configuration

Nothing needs configuring. These settings make it faster or change limits.

## GitHub token

Without a token, GitHub allows 10 searches a minute and 60 other requests an hour. A token raises that to 30 and 5,000. Create a [fine-grained token](https://github.com/settings/personal-access-tokens) with access to public repositories only and **no** extra permissions, then set it in your shell as `GITHUB_TOKEN`.

The token is sent only to `api.github.com`. It is never written to disk or logged. If you use the `gh` command, set `use_gh_cli_token` to `true` below to borrow its login.

## Settings file

Optional JSON at `~/.config/gemhound/config.json`:

```json
{
  "cache_ttl_hours": 12,
  "disabled_providers": ["reddit_archive"],
  "sandbox_memory": "4g"
}
```

| Setting | Default | Meaning |
|---|---|---|
| `cache_dir` | `~/.cache/gemhound` | where searches, responses and clones are kept |
| `cache_ttl_hours` | 12 | how long responses are reused |
| `http_timeout` | 15 | seconds per request |
| `max_clone_mb` | 400 | larger repositories are not cloned |
| `gem_max_stars` | 1500 | upper limit for a hidden gem |
| `disabled_providers` | none | sources to skip; `doctor` and an unknown `--source` list the names |
| `use_gh_cli_token` | false | borrow the login of the `gh` command |
| `sandbox_memory`, `sandbox_cpus` | `2g`, `2` | container limits |
| `sandbox_timeout` | 600 | seconds per sandbox step |

Settings are never read from the project you are working in, so a repository cannot change them.

## Environment variables

| Variable | Meaning |
|---|---|
| `GITHUB_TOKEN` or `GH_TOKEN` | higher GitHub limits |
| `YOUTUBE_API_KEY` | turns on YouTube search |
| `GEMHOUND_CACHE_DIR` | replaces `cache_dir` |
| `GEMHOUND_CONFIG` | path of the settings file |
| `HTTPS_PROXY` | used as usual |
