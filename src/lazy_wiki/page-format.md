# Wiki page format

Write the answer first, then include only evidence that changes what the reader takes away. Move useful extras into follow-up questions. Don't repeat the answer or end with a summary.

1. `# <title>`
2. `## Answer`: at most five lines, in plain words. No file names, config keys, or confidence tags. Give the change, flow, or reason the question asks for.
3. Optional Mermaid diagram for branching flow, multi-component sequences, states, or dependencies. Use real names and about 12 nodes at most. Use a table for numeric comparisons, or `xychart-beta`/`pie` if the chart helps.
4. `## Details`: up to five numbered one-line evidence steps, with file and line citations (`file:line`), functions, conditions, and values as useful. Prefer exact quotes when wording is the answer. Put short quotes in fenced blocks under the citing step (`text` for prose, a language tag for code); mark omissions with `…`.
5. Optional `## Caveats`: up to four lines of inconsistencies, surprises, or unknowns, each tagged `(confirmed)` or `(inferred)`.
6. `## Dig deeper`: two to four numbered links on a new page. Write `[<question>](stub)` to let the publisher allocate a same-topic Markdown filename. Keep existing same-topic links when editing a page.

Aim for at most 15 text lines outside fenced blocks and Dig deeper. Line counts are targets, not hard limits: an over-limit page still publishes, with a warning. When text runs long, carry the flow in a diagram rather than cutting it into cryptic fragments; fenced blocks don't count. Aim for sentences of at most 20 words. Omit the commit footer in new drafts: the publisher adds it.
