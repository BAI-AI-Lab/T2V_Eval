"""The planner's output format, as a regular expression for constrained decoding (see guided.py).

Only the tag structure is constrained: `<think>...</think>` then `<tool>...</tool>` or `<summary>...</summary>`.
The text inside <tool> is left free and mapped to a VBench tool by upstream's normalize_vbench_tool, with a retry
when it names none. Restricting <tool> to the 15 exact names was tried and rejected: on "How well does the model
handle spatial relationships between objects?" (30 samples each, temperature 0.5, 2026-10-22) EA-3B chose
Spatial Relationship 25 / Scene 3 / unmappable 2 when free, 25 / 3 / 2 with this structure-only constraint, but
19 / 11 / 0 with the name whitelist: when the model starts a name that is not on the list (e.g. "Basic Spatial
Relationships"), masking pushes it to another allowed name instead of the one it meant.
"""

PLAN_REGEX = r"<think>[^<]+</think>\s*(<tool>[^<]+</tool>|<summary>[^<]+</summary>)"
