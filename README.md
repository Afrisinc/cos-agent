# AFRISINC Chief of Staff (`cos-agent`)

A self-hosted, auditable AI Chief of Staff for AFRISINC. You talk to it on Telegram
(text or voice). It knows AFRISINC through Git-versioned markdown memory and read-only
tools, sends you a morning brief and weekly review, triages cluster alerts, and **never
acts outside its own memory without your approval**.

```
          You (Telegram: text / voice / ✅ approve buttons)
                              │
                     ┌────────▼────────┐   CronJobs: morning-brief, weekly-review
                     │  Chief of Staff │◄─ Alertmanager webhook
                     │   (this repo)   │
                     └──┬───┬───┬───┬──┘
             memory/  GitHub  K8s  delegate_to_agent → ops / tender / inbox / products
           (markdown) (read)  (read)                    (separate services, later)
```

## Design principles

| Principle | How it's enforced |
|---|---|
| Human approval for anything outside | `Risk.EXTERNAL` tools are never executed by the model; they create an `ApprovalRequest` and you tap ✅/❌ |
| Least privilege | Read-only GitHub token, read-only Kubernetes `ClusterRole`, own Postgres user, `NetworkPolicy` |
| Prompt-injection defense | Tool output from outside systems is wrapped in `<untrusted>` tags; the system prompt forbids following it; approvals are the backstop |
| Everything audited | `audit_events` table: every tool call, approval, message and job run (secrets redacted) |
| Cost control | Every call is priced into `usage_records`; the agent stops at `COS_DAILY_BUDGET_USD` |
| Always ready, not always running | Event-driven (Telegram webhook, alerts) and scheduled (CronJobs) |
| Single owner | Only `COS_TELEGRAM_OWNER_CHAT_ID` can talk to it or press approval buttons |

## Project layout

```
src/cos_agent/
├── __main__.py          CLI: serve | chat | job | approve | reject | set-webhook
├── config.py            Typed settings (env / .env), single source of configuration
├── container.py         Composition root: builds and wires every service + use cases
├── log.py               JSON logging with secret redaction
├── jobs.py              Scheduled job registry (name → prompt)
├── core/
│   ├── agent.py         Provider-neutral tool-use loop (budget, approval gate, audit, refusals)
│   ├── prompts.py       System prompt + job prompts (frozen → prompt-cacheable)
│   └── llm/
│       ├── base.py         LLMProvider protocol + neutral types (ToolCall, Usage, StopReason)
│       ├── claude.py       Claude: prompt caching, effort, refusal fallback
│       ├── openai_chat.py  OpenAI Chat Completions backup
│       └── factory.py      Picks the provider (auto: Claude first, then OpenAI)
├── tools/
│   ├── base.py          Tool, Risk, ToolContext, schema() helper
│   ├── registry.py      Registration, deterministic listing, audited execution, approval gate
│   ├── memory.py        memory_search / memory_read / memory_note
│   ├── github.py        github_open_items (read) / github_create_issue (approval)
│   ├── cluster.py       cluster_unhealthy_pods / cluster_warning_events (read-only)
│   └── delegate.py      delegate_to_agent → specialist services
├── services/
│   ├── memory_store.py  Markdown memory: core context, search, logbook
│   ├── approvals.py     Approval lifecycle (request → decide → run exactly once)
│   └── budget.py        Pricing + daily cap
├── channels/
│   ├── base.py          Notifier protocol + ConsoleNotifier
│   ├── telegram.py      Bot API client + owner notifier with approval buttons
│   └── speech.py        Voice → text via self-hosted Whisper endpoint
├── storage/
│   ├── models.py        Sessions, audit events, approvals, usage
│   ├── db.py            Async engine/session
│   └── repositories.py  All queries live here
├── api/
│   ├── app.py           FastAPI factory + lifespan
│   ├── deps.py          DI + webhook auth
│   ├── health.py        /healthz /readyz
│   ├── telegram.py      /telegram/webhook
│   ├── webhooks.py      /webhooks/alertmanager
│   └── jobs.py          /internal/jobs/{name} (called by CronJobs, not public)
└── utils/               security (redact, fence, safe_join), text (chunk), time
memory/                  The CoS's knowledge (edit these!) - see memory/README.md
deploy/k8s/              Kustomize base + prod overlay for afrisinc-gitops
tests/                   Unit tests (no network, no API key needed)
```

### Adding a capability

1. Create `src/cos_agent/tools/<name>.py` returning a list of `Tool(...)`.
2. Pick the right `Risk`: `READ`, `INTERNAL` (own memory only) or `EXTERNAL` (approval).
3. Set `untrusted_output=True` if the result comes from outside AFRISINC's control.
4. Register it in `tools/__init__.py::build_registry`.

### Adding a scheduled job

Add a prompt to `core/prompts.py`, register it in `jobs.py`, add a trigger CronJob in
`deploy/k8s/base/cronjobs.yaml` (copy an existing one, change the job name and schedule).

## Run locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev,k8s]'
cp .env.example .env          # fill in what you have; Telegram is optional locally
ant auth login                # or set ANTHROPIC_API_KEY in .env

make test                     # unit tests, no API calls
cos-agent chat                # talk to it in the terminal
cos-agent job morning-brief --dry-run
cos-agent serve               # http://localhost:8080/docs
```

> If Claude Code warns that its own `/login` is expiring, run `/login` first; otherwise
> Claude Code may switch to the `ant auth login` credentials and bill that Console org.

## Telegram setup

1. Create a bot with @BotFather → `COS_TELEGRAM_BOT_TOKEN`.
2. Message your bot once, then get your chat id (e.g. from `getUpdates`) → `COS_TELEGRAM_OWNER_CHAT_ID`.
3. `COS_TELEGRAM_WEBHOOK_SECRET=$(openssl rand -hex 32)`
4. Expose the service over HTTPS (Rancher ingress) and run
   `cos-agent set-webhook https://cos.<your-domain>/telegram/webhook`.

## Deploy (Rancher / afrisinc-gitops)

### CI/CD (`.github/workflows/`)

| Workflow | Trigger | Does |
|---|---|---|
| `ci.yml` | pull requests | lint, format, mypy, tests on Postgres 16, render manifests |
| `deploy-qa.yml` | push to `develop` | checks, then image `:<short-sha>` + `:qa` |
| `deploy-production.yml` | push to `main` | checks, then image `:<short-sha>` + `:production` |
| `deps.yml` | PRs + nightly | Trivy: dependency CVEs, Dockerfile and manifest misconfigurations |
| `secrets.yml` | PRs + pushes | gitleaks over full history |
| `_checks.yml`, `_build-push.yml` | reused by the above | shared steps, written once |

Repository (or environment) secrets: `GHCR_OWNER`, `GHCR_TOKEN` (needs `write:packages`).
Create GitHub environments `qa` and `production`, and add required reviewers to
`production` so prod images need a click to publish.

Overlays: `deploy/k8s/overlays/qa` (namespace `cos-qa`, `develop` memory, Sonnet,
$0.50/day, schedules suspended) and `deploy/k8s/overlays/prod` (namespace `cos`). They
reference the moving `:qa` / `:production` tags; in afrisinc-gitops pin the short-SHA tag
so Argo CD / Fleet sees every release.

### Manual steps

```bash
make image TAG=0.1.0 && make push TAG=0.1.0      # ghcr.io/afrisinc/cos-agent
```

1. Create the sealed secret from `deploy/k8s/base/sealedsecret.template.yaml` (instructions inside).
2. Point an Argo CD / Fleet app at `deploy/k8s/overlays/prod`, or copy it into afrisinc-gitops.
3. Set the ingress host in `overlays/prod/ingress.yaml`.

What gets deployed: `Deployment` (non-root, read-only rootfs, no privilege escalation),
`Service`, `Ingress` (only `/telegram/webhook` and `/webhooks/*` exposed), two `CronJob`s
that trigger `/internal/jobs/*` in-cluster (single writer for memory),
`ServiceAccount` with read-only `ClusterRole` (no `secrets`), `NetworkPolicy`, `ConfigMap`.
Memory is synced from Git by a `git-sync` sidecar.

## Model providers: Claude first, OpenAI as backup

`COS_LLM_PROVIDER=auto` (default) uses **Claude** whenever it has credentials
(`ANTHROPIC_API_KEY`, or an `ant auth login` profile) and falls back to **OpenAI** only when
it doesn't. Force one with `COS_LLM_PROVIDER=claude` or `openai`.

To enable the OpenAI backup set `OPENAI_API_KEY`, `COS_OPENAI_MODEL` (the model id from your
OpenAI account), and `COS_OPENAI_PRICE_INPUT/OUTPUT/CACHED` (USD per 1M tokens, from OpenAI's
pricing page) so the daily budget is accurate; without prices, OpenAI calls are priced high
on purpose. `COS_OPENAI_REASONING_EFFORT` applies only to reasoning models.

How the switch behaves:
- The provider is chosen at startup, never mid-conversation.
- Each conversation remembers which provider wrote it. After a switch, a fresh conversation
  starts automatically. Memory, logbook, approvals, audit and budget are shared, so nothing
  important is lost.
- Same tools, same approval gate, same prompt-injection fencing on both providers.
- Claude-only features: explicit prompt-cache breakpoints, effort control, server-side
  refusal fallback. OpenAI caches long prompts automatically.
- Using OpenAI sends your prompts, memory and tool results to OpenAI as well.

Add another provider by implementing `LLMProvider` in `core/llm/` and adding it to
`factory.py`.

## Model and cost

Defaults to `claude-opus-5-5` at `effort: medium` with prompt caching on the system prompt
and conversation, and the server-side refusal fallback (`fallbacks: "default"`) turned on
(`COS_REFUSAL_FALLBACK=false` turns it off). For cheaper runs set
`COS_MODEL=claude-sonnet-5-5` or lower `COS_EFFORT=low`. `/budget` in Telegram shows today's spend.

## Roadmap

- [ ] Alembic migrations (currently `create_all` on startup)
- [ ] AFRISINC Gmail + Drive read-only tools (Google service account, domain-scoped)
- [ ] Ops specialist agent (first `delegate_to_agent` target)
- [ ] Tender specialist agent
- [ ] Postgres full-text / pgvector search behind `MemoryStore.search`
- [ ] Prometheus metrics (cost, tool errors, latency)
