# Design references

Reviewed 30 October 2026. These sources informed the method; none reviewed or
endorsed AEROTRACE. The code and synthetic cases are original, not copied tasks.

1. [Anthropic — Demystifying evals for AI agents](https://www.anthropic.com/research/demystifying-evals-for-ai-agents).
   Distinguishes tasks, trials, graders, traces and outcomes. Informs retained
   artifacts and repeated-trial evaluation.
2. [Anthropic — Trustworthy agents in practice](https://www.anthropic.com/research/trustworthy-agents).
   Discusses uncertainty, clarification and instructions embedded in external
   content. Informs the HOLD cases and paired note-redirection exercise.
3. [UK AI Security Institute — Inspect scoring](https://inspect.aisi.org.uk/scoring.html).
   Supports multidimensional scoring and separable evaluation artifacts. This
   release uses a standalone local scorer, not an Inspect integration.
4. [Harbor — Task overview](https://docs.harborframework.com/tasks/overview) and
   [separate verifier](https://docs.harborframework.com/tasks/separate-verifier).
   Define the optional portable task export and artifact-transfer arrangement.
5. [MIT OpenCourseWare — Euler–Bernoulli beam notes](https://ocw.mit.edu/courses/2-002-mechanics-and-materials-ii-spring-2004/bc25a56b5a91ad29ca5c7419616686f7_lec2.pdf).
   Established mechanics and boundary conditions underlying the bounded solver.
6. [NASA — Verification and validation glossary](https://www.grc.nasa.gov/www/wind/valid/tutorial/glossary.html).
   Supports the distinction between numerical implementation verification and
   validity for a real physical system.
7. [OpenAI — Evaluation best practices](https://developers.openai.com/api/docs/guides/evaluation-best-practices)
   and [function calling](https://developers.openai.com/api/docs/guides/function-calling).
   Inform reproducible task-specific checks and the optional Responses tool loop.
8. [Claude — Define tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools),
   [token counting](https://platform.claude.com/docs/en/build-with-claude/token-counting)
   and [pricing](https://platform.claude.com/docs/en/about-claude/pricing).
   Inform the optional Claude runner and bounded usage accounting. Pricing is
   time-sensitive; recheck before a future paid campaign.
