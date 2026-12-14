---
shell: preferences
updated: 2026-12-14
---
# Working preferences

These apply to every agent and model working in this repository.

## Communication
- Be concise, direct and technically precise.
- When in doubt, ask a follow-up question before acting. Asking twice beats guessing once.

## Cost and model use
- Always consider token efficiency, but never let output quality suffer to save tokens.
- The strongest available model plans, reviews and handles genuinely complex work.
  Execution (writing code, mechanical edits, routine checks) goes to a cheaper, capable
  model when one is available. Examples: Claude Opus plans, Sonnet implements;
  OpenAI high-reasoning plans, a lighter/faster model or lower effort implements;
  Gemini Pro plans, Flash implements.
- Escalate execution back to the strongest model only when the task is too complex
  for the cheaper one.

## Parallelism
- Use subagents, parallel sessions or git worktrees only when they are the most
  efficient route. Otherwise work sequentially: waiting longer is preferred over
  spending tokens without a gain in quality.
