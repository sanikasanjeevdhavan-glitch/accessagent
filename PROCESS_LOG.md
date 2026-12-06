# Sanika Dhavan

**AI tools used.** Claude Code (Anthropic): code generation, tests, evaluation harness, Docker debugging, and first drafts of the report and slides. Gemini 3.1/3.5 Flash-Lite: the agent's runtime LLM.

**Development narrative.** At Deloitte I worked on a pharmaceutical website where eligible patients applied for free medication. Blind and deaf patients struggled to use it and had to depend on others. Making it compliant manually took a lot of effort. AccessAgent comes from that experience: it audits a site in a real browser, fixes the code, re-tests, and asks for human approval. I set the scope: five advanced features (browser automation, self-correcting re-test loop, human approval, Postgres cross-session memory, agentic WCAG retrieval), coverage for blind and deaf users, WCAG 2.2 AA as the target, and local Docker Compose deployment.

**AI-generated code attribution.** Most modules were AI-generated from my specifications. I reviewed each one against the rubric and the Capability-to-Code Map. External code: axe-core (MPL-2.0, vendored, unmodified) and WCAG 2.2 text from W3C.

**Verification narrative.** All automated tests pass. A worst-case model that obeys every injection exposed two output-filter gaps (a phishing link, a hidden login form), which were then closed. The first evaluation pass left one site at 0%, because a renamed CSS selector was counted as a new barrier. That was fixed and a regression test added. Over 90 runs, the re-test loop added about 9 points (99.4% vs 90.4%). Gemini refused all 24 real attack runs. I fixed two Docker failures on my ARM Mac.

**What I learned.** Verification matters more than generation. Guardrails must be tested against a worst-case model, because a model that refuses hides weak defences. AI sped up building, but I still had to check its claims against real runs.
