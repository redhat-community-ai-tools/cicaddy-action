---
name: cicaddy-action
description: >
  Use this skill when working with cicaddy-action, the GitHub Action that wraps
  cicaddy for running AI agent tasks in GitHub Actions workflows. Covers the
  action inputs, Docker entrypoint, plugin architecture, task definitions, and
  local development.
---

# cicaddy-action

GitHub Action that wraps [cicaddy](https://github.com/waynesun09/cicaddy)
for running AI agent tasks in GitHub Actions workflows. The `cicaddy-github`
plugin extends cicaddy with GitHub-specific agents, tools, and configuration.

## Working Directory

- **Repository root**: `cicaddy-action/` (project root)
- **Plugin source**: `src/cicaddy_github/`
- **Task definitions**: `tasks/`
- **GitHub workflows**: `.github/workflows/`
- **Docker files**: `Dockerfile`, `entrypoint.sh`
- **Action definition**: `action.yml`

## Project Structure

```
cicaddy-action/
  action.yml                  # GitHub Action definition (inputs/outputs)
  Dockerfile                  # Container image (python:3.12-slim + uv)
  entrypoint.sh               # Maps GitHub Action inputs to cicaddy env vars
  pyproject.toml              # Package config (cicaddy-github plugin)
  tasks/
    pr_review.yml             # DSPy task for PR code review
    changelog_report.yml      # DSPy task for changelog generation
  src/cicaddy_github/
    plugin.py                 # Entry points: register_agents, get_cli_args, etc.
    config/settings.py        # Settings class extending CoreSettings
    github_integration/
      agents.py               # GitHubPRAgent, GitHubTaskAgent
      analyzer.py             # PyGithub wrapper (diff, PR data, comments)
      detector.py             # Auto-detect agent type from GitHub env
      tools.py                # Git operations (@tool decorated)
    security/
      leak_detector.py        # Secret redaction via detect-secrets
  .github/workflows/
    ci.yml                    # Lint, test (3.11-3.13), docker build
    pr-review.yml             # AI code review on PRs (uses ./action)
    changelog.yml             # Changelog report on releases
    release.yml               # PyPI publish
```

## Key Commands

```bash
# Install with test dependencies
uv pip install -e ".[test]"

# Run tests with coverage
pytest tests/ -q --cov=src/cicaddy_github

# Run all linters (pre-commit)
pre-commit run --all-files

# Build Docker image
docker build -t cicaddy-action:test .

# Test Docker image
docker run --rm --entrypoint cicaddy cicaddy-action:test --version
```

## GitHub Secrets

AI API keys must be configured in GitHub repository settings
(Settings > Secrets and variables > Actions). Two approaches work:

**Option 1: Generic secret via `ai_api_key` input (recommended)**

Set `AI_API_KEY` as a GitHub secret. The entrypoint maps it to the correct
provider-specific env var (`GEMINI_API_KEY`, `OPENAI_API_KEY`, or
`ANTHROPIC_API_KEY`) based on the `ai_provider` input.

```yaml
with:
  ai_provider: gemini
  ai_api_key: ${{ secrets.AI_API_KEY }}
```

**Option 2: Provider-specific secret via `env:`**

Set the provider-specific secret directly (e.g. `GEMINI_API_KEY`) and pass
it as an environment variable. Cicaddy reads these env vars directly.

```yaml
with:
  ai_provider: gemini
env:
  GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
```

| Secret | Required | Description |
|--------|----------|-------------|
| `AI_API_KEY` | Yes* | Generic AI provider API key (used via `ai_api_key` input) |
| `GEMINI_API_KEY` | Yes* | Gemini API key (alternative, passed via `env:`) |
| `OPENAI_API_KEY` | Yes* | OpenAI API key (alternative, passed via `env:`) |
| `ANTHROPIC_API_KEY` | Yes* | Anthropic API key (alternative, passed via `env:`) |
| `CONTEXT7_API_KEY` | No | API key for Context7 MCP server (optional) |

*One of `AI_API_KEY` or the provider-specific key is required.

`GITHUB_TOKEN` is provided automatically by GitHub Actions.

## Action Inputs

All inputs use **underscores** (not hyphens) so GitHub Actions Docker containers
can reference them as bash variables (`INPUT_AI_PROVIDER`, `INPUT_AI_API_KEY`, etc.).

| Input | Required | Description |
|-------|----------|-------------|
| `ai_provider` | Yes | `gemini`, `openai`, `claude`, `anthropic-vertex`, `gemini-vertex` |
| `ai_model` | Yes | Model identifier |
| `ai_api_key` | No* | AI provider API key (not needed for `anthropic-vertex` or `gemini-vertex`) |
| `vertex_project_id` | No | GCP project ID for Vertex AI Claude (falls back to `google_cloud_project`) |
| `google_cloud_project` | No | GCP project ID for Vertex AI (required for `gemini-vertex`) |
| `google_cloud_location` | No | Vertex AI location (default: `global`) |
| `task_file` | No | Path to DSPy YAML task file |
| `task_prompt` | No | Inline task prompt |
| `post_pr_comment` | No | Post results as PR comment (default: `false`) |
| `submit_review` | No | Submit formal PR review with APPROVE/REQUEST_CHANGES (default: `false`) |
| `inline_review_comments` | No | Post AI findings as inline comments on PR diff lines (default: `false`) |
| `run_govulncheck` | No | Run govulncheck for vulnerability reachability analysis (default: `false`) |
| `dep_review_severity_threshold` | No | Minimum semver bump to analyze: `minor` or `major` (default: `minor`) |
| `delegation_mode` | No | `none` (default) or `auto` for sub-agent delegation |
| `max_sub_agents` | No | Max concurrent sub-agents, 1-10 (default: `3`) |
| `delegation_verify_findings` | No | Verify sub-agent findings against codebase (default: `false`) |
| `github_token` | No | GitHub token (default: `${{ github.token }}`) |
| `mcp_servers_config` | No | JSON array of MCP server configs |
| `slack_webhook_url` | No | Slack webhook URL |
| `report_template` | No | Custom HTML report template path |

*Not required if provider-specific key is set via `env:`.

## Entrypoint Flow

`entrypoint.sh` bridges GitHub Action inputs to cicaddy environment:

1. Exports `AI_PROVIDER` and `AI_MODEL` from `INPUT_*` vars
2. Maps `INPUT_AI_API_KEY` to provider-specific env var (`GEMINI_API_KEY`, etc.)
3. Resolves `AI_TASK_FILE` and `REPORT_TEMPLATE` to absolute paths (required
   because step 5 changes the working directory)
4. Extracts `GITHUB_PR_NUMBER` from `GITHUB_REF` (`refs/pull/<N>/merge`)
5. Creates `.cicaddy/` subdirectory and `cd`s into it (cicaddy writes reports
   to `../` relative to cwd; this ensures `../` resolves to the writable workspace)
6. Runs `cicaddy run`

### Known Pitfalls

- **Relative paths break after `cd .cicaddy/`**: Any file path input (task file,
  report template) must be resolved to an absolute path before the `cd`. The
  entrypoint handles this with a `_to_abs` helper. If new file-path inputs are
  added, they must also use this helper.
- **Secrets in workflow `run:` blocks**: Never use `${{ secrets.* }}` directly
  in `run:` shell blocks. Pass secrets via `env:` to avoid literal interpolation
  in logs. See `.github/workflows/pr-review.yml` for the correct pattern.

## Plugin Architecture

The `cicaddy-github` package registers with cicaddy via `pyproject.toml` entry points:

```toml
[project.entry-points."cicaddy.agents"]
github = "cicaddy_github.plugin:register_agents"

[project.entry-points."cicaddy.settings_loader"]
github = "cicaddy_github.config.settings:load_settings"

[project.entry-points."cicaddy.cli_args"]
github = "cicaddy_github.plugin:get_cli_args"

[project.entry-points."cicaddy.env_vars"]
github = "cicaddy_github.plugin:get_env_vars"

[project.entry-points."cicaddy.validators"]
github = "cicaddy_github.plugin:validate"
```

### Registered Agents

| Type | Class | Triggered by |
|------|-------|--------------|
| `github_pr` | `GitHubPRAgent` | `GITHUB_EVENT_NAME=pull_request` + `GITHUB_PR_NUMBER` |
| `github_task` | `GitHubTaskAgent` | `GITHUB_EVENT_NAME` present but not a PR |

### Settings

`Settings` extends `CoreSettings` with GitHub-specific fields:

- `github_token`, `github_repository`, `github_ref`, `github_event_name`
- `github_sha`, `github_run_id`, `github_pr_number`
- `post_pr_comment` (bool)
- `submit_review` (bool)
- `inline_review_comments` (bool)

All loaded from environment variables via `load_settings()`.

## DSPy Task Files

Task YAML files define analysis prompts. Inputs use `{{VAR}}` placeholders
resolved from environment variables.

```yaml
name: pr_code_review
type: code_review
version: "1.0"

persona: >
  expert code reviewer

tools:
  servers:
    - local
  required_tools:
    - read_file
    - glob_files

output_format: markdown

context: |
  Review the PR diff for the repository...
```

## Workflow Usage

The PR review workflow uses `pull_request_target` so secrets are available for
fork PRs. Internal PRs run automatically; fork PRs require a maintainer to add
the `safe-to-review` label. The label is auto-removed on new pushes to prevent
TOCTOU bypasses.

```yaml
- uses: redhat-community-ai-tools/cicaddy-action@v0.7.1
  with:
    ai_provider: gemini
    ai_model: gemini-3.5-flash
    ai_api_key: ${{ secrets.AI_API_KEY }}
    task_file: tasks/pr_review.yml
    post_pr_comment: 'true'
```

## Running Locally

Cicaddy can run locally to review PRs without GitHub Actions. Create an env
file and use `uv run cicaddy run --env-file <file>`.

### Env File Template (PR Review)

```bash
# AI Provider
AI_PROVIDER=gemini
AI_MODEL=gemini-3.5-flash
GEMINI_API_KEY=<key>

# GitHub Configuration
GITHUB_TOKEN=<token>            # gh auth token
GITHUB_REPOSITORY=owner/repo
GITHUB_EVENT_NAME=pull_request
GITHUB_PR_NUMBER=42

# Agent Settings
POST_PR_COMMENT=true
ENABLE_LOCAL_TOOLS=true
LOCAL_TOOLS_WORKING_DIR=.

# Optional: MCP servers
MCP_SERVERS_CONFIG=[{"name": "context7", "protocol": "http", "endpoint": "https://mcp.context7.com/mcp", "headers": {"CONTEXT7_API_KEY": "<key>"}}]

LOG_LEVEL=INFO
```

### Key Commands

```bash
# Install plugin in editable mode (uses live code)
uv pip install -e ".[test]"

# Run a PR review
uv run cicaddy run --env-file .env.my-review

# Validate configuration
uv run cicaddy validate --env-file .env.my-review
```

### Agent Type Detection

The agent type is auto-detected by `_detect_github_agent_type` in
`src/cicaddy_github/github_integration/detector.py` (registered at priority 40):
- `GITHUB_EVENT_NAME=pull_request` → `github_pr`
- `GITHUB_PR_NUMBER` set (fallback) → `github_pr`
- Otherwise → falls through to core detectors

### Additional Env Vars

- `AI_TASK_FILE`: Path to DSPy YAML task file for custom workflows
- `GIT_DIFF_CONTEXT_LINES`: Number of context lines in diffs (default: 10)

### MCP Server Config Format

JSON array. Each server object has:
- `name` (string): Server identifier
- `protocol` (string): `http`, `sse`, `stdio`, or `websocket`
- `endpoint` (string): Server URL
- `headers` (object, optional): HTTP headers (e.g. API keys)

### Notes

- **Never commit env files with secrets.** Use `.env.*` pattern (already in `.gitignore`)
- `POST_PR_COMMENT=true` requires a token with write access to pull requests
  (`repo` scope includes this; for fine-grained tokens, enable "Pull requests: Write")
- The `github_pr` agent updates its PR comment in-place on re-runs
- Use `gh auth token` to generate a GitHub token quickly

## Sub-Agent Delegation

cicaddy-action v0.5.0+ supports AI-powered sub-agent delegation via cicaddy>=0.8.0. When enabled, the framework uses a triage AI to select specialized sub-agents that run in parallel.

### How It Works

1. **Triage** — AI analyzes the PR diff/context and selects reviewers (security, architecture, performance, etc.)
2. **Parallel Execution** — Selected sub-agents run concurrently with focused prompts and filtered tools
3. **Aggregation** — Results merged into a single PR comment with per-agent sections

### Configuration

**Action Inputs:**
- `delegation_mode`: `none` (default) or `auto`
- `max_sub_agents`: 1-10 (default: `3`)
- `delegation_verify_findings`: `false` (default) — verify findings against codebase

**Environment Variables:**
- `DELEGATION_MODE`: `none` or `auto`
- `MAX_SUB_AGENTS`: 1-10 (default: `3`)
- `SUB_AGENT_MAX_ITERS`: 1-15 (default: `5`)
- `DELEGATION_VERIFY_FINDINGS`: verify findings against codebase (`true`/`false`)
- `DELEGATION_AGENTS_DIR`: `.agents/delegation` (custom agent YAML directory)
- `DELEGATION_AGENTS`: JSON array for inline custom agents
- `TRIAGE_PROMPT`: Custom triage instructions

**CLI Flags:**
```bash
cicaddy run --env-file .env --delegation-mode auto --max-sub-agents 2
```

### Built-in Review Sub-Agents

For `github_pr` agent type:
- `security-reviewer` — Auth, crypto, secrets, injection
- `architecture-reviewer` — Design patterns, module boundaries
- `api-reviewer` — Endpoints, schemas, versioning
- `database-reviewer` — Queries, migrations, indexes
- `ui-reviewer` — Frontend components, accessibility
- `devops-reviewer` — CI/CD, Docker, deployment
- `performance-reviewer` — Algorithms, caching, concurrency
- `general-reviewer` — Catch-all

### Plugin Hooks

The `cicaddy.delegation_blocked_tools` entry point blocks write and side-effect operations in sub-agents:
- Posting PR comments and submitting reviews
- Merging PRs and managing labels
- Creating/editing/closing issues
- Branch and tag operations
- Sending Slack notifications

Sub-agents only perform analysis; they cannot modify GitHub state or send notifications.

### PR Comment Output

When delegation is active, PR comments include a collapsible metadata block:
```markdown
<details><summary>Delegation details: 3 agent(s) succeeded (12.4s)</summary>

Agents: security-reviewer, architecture-reviewer, api-reviewer

- **security-reviewer**: PR modifies authentication middleware
- **architecture-reviewer**: Significant module boundary changes
- **api-reviewer**: REST endpoint modifications detected

</details>
```

### Custom Sub-Agents

Define custom agents in `.agents/delegation/review/`:

```yaml
# .agents/delegation/review/compliance-reviewer.yaml
name: compliance-reviewer
agent_type: review
persona: compliance engineer
description: Reviews regulatory compliance impact
categories: [security, configuration]
constraints:
  - Focus on SOC2, GDPR, HIPAA compliance
  - Flag PII handling changes
priority: 15
```

Or inline via `DELEGATION_AGENTS` JSON env var.

### GitHub Actions Example

```yaml
- uses: redhat-community-ai-tools/cicaddy-action@main
  with:
    ai_provider: gemini
    ai_model: gemini-3.5-flash
    ai_api_key: ${{ secrets.AI_API_KEY }}
    task_file: tasks/pr_review.yml
    post_pr_comment: 'true'
    delegation_mode: 'auto'
    max_sub_agents: '3'
```

### Local Development Example

```bash
# .env.my-review
AI_PROVIDER=gemini
AI_MODEL=gemini-3.5-flash
GEMINI_API_KEY=<key>
GITHUB_TOKEN=<token>
GITHUB_REPOSITORY=owner/repo
GITHUB_PR_NUMBER=42
POST_PR_COMMENT=true
DELEGATION_MODE=auto
MAX_SUB_AGENTS=3

# Run:
uv run cicaddy run --env-file .env.my-review
```

See [docs/delegation.md](../../../docs/delegation.md) for the full specification.

## Code Style

- Python 3.11+ with type hints
- Ruff for linting and formatting (line-length 100)
- Google-style docstrings
- Async methods for I/O operations
- `@tool` decorator for local tool definitions
- pytest with pytest-asyncio for testing
