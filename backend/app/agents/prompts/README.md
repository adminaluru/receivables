# Agent prompts

One folder per agent, one file per prompt version: `<agent>/<version>.md` (for example
`deadline-guard/v1.md`). A prompt is never edited once an agent has run with it: a change is a new
version, so every run in the run log (`agent_runs.prompt_version`) names the exact text it used.
Loaded with `app.agents.core.agents.prompt(agent, version)`. The first agent comes in Phase 6 Step 7.
