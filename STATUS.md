**Status:** active
**Phase:** Phase 0 complete, Phase 1a-1c in progress
**Last Sprint:** 2026-11-13 — compose cleanup (drop two unused bind-mounts)
**Last Updated:** 2026-12-04 (this entry; everything below "Session 2026-08-28" was last
checked against the repo on that date and had gone three-plus months stale — see
docs/next-steps/2026-12-04-greg.md for how this entry was produced and what's next)

## Current State (as of 2026-12-04, read directly from `git log` and the working tree)

Gregore (Open WebUI fork) deployed on Sentinel as Docker container.
Phase 0 complete: CORTEX pipe function, depth models, channels, brain.db recall,
ROSETTA capture, daily brief automation, cptr agents on 3 machines.

CI pipeline: build.yml (Docker + GHCR push) active. docker.yaml and backend.yaml
(upstream workflows) disabled — were firing on push despite workflow_dispatch-only
config, generating false failure notifications. `gate.yml` (work-order gate, canon
§24) added 2026-11-04 — every PR body must now cite an open `Order: wo-...` or
`Records: wo-...` line or CI refuses it.

### Session 2026-12-04 — status refresh + "Duet" intention orientation (order wo-20261128-cf095fa7)

No code shipped this session beyond this file. Read `git log`, `CLAUDE_INSTRUCTIONS.md`,
`ops-context/GREG_SELF_MODEL.md`, `backend/open_webui/greg/{cortex_pipe.py,greg_seed.py}`,
and `backend/open_webui/greg/community/README.md` to find where this repo stands on
David's live intention 71 ("Duet fully in the stack: scoped tools, the Greg plugin,
weekly review running"). Findings, each with its evidence:

- **Scoped tools — appears shipped from greg-ui's side.** `cortex_pipe.py` has had no
  commits since `fd5e66814` (2026-09-27, v6.11). Its v6.6 note (2026-09-25) describes
  wiring `ENABLE_EFFECTOR_TOOLS` (default `True`) so Greg's chat surface gets the same
  `read_file`/`write_file`/`run_command`/`git_op`/`query_db` hands Stage 6 already had —
  POSTCOG-gated per tool kind, path-sandboxed to `ALLOWED_ROOTS`, destructive-keyword
  hard-blocked. The actual gating/sandbox logic lives in `effector-tools.ts` /
  `ai-complete.ts` in `Gregore-private/cortex`, not in this repo — this repo only carries
  the one-line valve pass-through (`cortex_pipe.py` line ~1056). Nothing outstanding is
  visible from greg-ui; if this order is still open, the remaining work is in the cortex
  repo, not here.
- **The Greg plugin — appears shipped from greg-ui's side.** Commit `1db400e0c`
  (2026-11-04, "greg: vendor vetted Open WebUI community plugins and seed tools") vendored
  18 community plugins into `backend/open_webui/greg/community/`, each read in full for
  secret access/outbound hosts/shell or eval use/DB writes before vendoring (order
  wo-20261105-46fd276f), tracked with upstream commit + licence + review note per file in
  `community/README.md`. `greg_seed.py` registers them idempotently at container start.
  Nothing outstanding visible here either.
- **Weekly review — no trace found anywhere in this repo.** Grepped for `weekly`,
  `review`-as-cadence, and any `#weekly-*` channel name: nothing. The one close analogue,
  "daily brief automation," is listed as shipped in Phase 0 but its code lives outside
  greg-ui (this repo only has the `#daily-brief` channel name in
  `CLAUDE_INSTRUCTIONS.md`, no posting logic). The one blocker this file ever recorded for
  a similar cross-service channel-post job — SS-02, Railway (Home) unable to reach
  Sentinel/Gregore over Tailscale, recorded 2026-08-28 — is still unresolved as far as
  this repo's own config shows: `.env.example` and `docker-compose.greg.yaml` still don't
  define `GREGORE_BOT_TOKEN`, `GREGORE_URL`, or `SPRINT_CHANNEL_ID`. Whether that's still
  the real blocker on a live Sentinel three months later isn't something this repo's
  source can confirm one way or the other.

**NEEDS DAVID** (see docs/next-steps/2026-12-04-greg.md): is "weekly review" meant to be
built in greg-ui (a channel + UI surface), or does it only need a cron job elsewhere
posting into a channel that already exists? And is the SS-02 Railway→Sentinel network
gap from 2026-08-28 still open on the live Sentinel box, or was it resolved by the
Funnel `CLAUDE_INSTRUCTIONS.md` already documents at `:8443`?

### Session 2026-08-28 — Chat Quality Fixes

**cortex_pipe.py v3.1 committed (b7b0f30):**

Two bugs found and fixed that explain why Greg chat quality was unacceptable:

1. **Crash bug:** `_claude_draft()` referenced `depth` from caller's scope — NameError
   on execution. `--max-turns 1` for /quick NEVER fired. Fixed: `depth_label` passed
   as explicit parameter.

2. **Quality bug:** Claude Code subprocess only received last user message as flat string.
   No conversation history passed. Greg could not maintain context across turns — every
   message was a cold start. Fixed: builds full David/Greg transcript from message history.

Also: subprocess timeout raised to 120s (was 90s) for deeper depths.

**Verified still correct from v3.0:**
- Truncation fix committed: Stage 3 only calls affect() for metadata, doesn't rewrite draft
- Valve env vars persist via docker-compose.greg.yaml env section
- Node.js 22 + @anthropic-ai/claude-code installed in Dockerfile

**CI workflows cleaned up:**
- docker.yaml: disabled (upstream, was spamming failure notifications)
- backend.yaml: disabled (upstream, same issue)
- build.yml: active, triggered by commit, building GHCR image now

### Blocker: Sprint Channel Posting (SS-02)

Railway (Home) cannot reach Sentinel (Gregore) — Tailscale URL not resolvable from
Railway's network. The 3 env vars (GREGORE_BOT_TOKEN, GREGORE_URL, SPRINT_CHANNEL_ID)
cannot be set until a network path exists. Options:
- Tailscale Funnel on Sentinel (exposes port 3000 publicly)
- Cloudflare tunnel
- Supabase intermediary (SS-04 — write events to Supabase, Gregore polls/subscribes)

Webhook secrets exist in Supabase (owui-webhook-sprint-service) but same connectivity issue.

### Pending David Action (Sentinel)

- `docker pull ghcr.io/duke-of-beans/greg-ui:latest`
- `docker compose -f docker-compose.greg.yaml up -d`
- Test Greg /auto and /deep to verify conversation continuity works

### Phase 1 Progress (2026-08-26)

Sprint channel infrastructure (SS-02) built in Home (duke-of-beans/home):
- Phase persistence, channel posting helper, wiring — all deployed
- sprint_tool.py fixed (fa55fb0): schema, columns, key type corrected
- Blocked on Railway→Sentinel network path for activation

### Branding (2026-08-23)
- Favicon: canonical Schauberger vortex g from design-system/assets/logo/
- Two custom themes: Gregore Dark (Walnut) + Gregore Light (Linen)
- WEBUI_NAME=Gregore, title=Gregore, Greg purple accents

## Recent Commits
- b7b0f30 fix(pipe): v3.1 — depth scope crash + conversation history for Claude Code
- fa55fb0 fix(sprint_tool): correct schema access, column names, key type
- 8142ffc4 theme: Gregore Dark + Gregore Light in theme selector
- 74acb993 brand: canonical design system assets
