"""Constrained decoding for the EA-3B planner (vLLM structured outputs, xgrammar backend).

EA-3B was trained to answer with `<think>...</think><tool>Dimension Name</tool>` or
`<think>...</think><summary>...</summary>`. Unconstrained, it sometimes breaks that format and the runner has to
retry. A regular expression over the tag structure (plan_format.PLAN_REGEX) makes every response parseable while
keeping the trained format; see plan_format.py for why the tool name itself is not constrained.

XGrammar: Dong et al., "XGrammar: Flexible and Efficient Structured Generation Engine for Large Language Models",
MLSys 2025 (arXiv 2411.15100); it is vLLM's default structured-output backend.
"""
from openai import BadRequestError
from base_agent import BaseAgentSFT

from .plan_format import PLAN_REGEX


class GuidedPlanner(BaseAgentSFT):
    """BaseAgentSFT whose replies must match PLAN_REGEX.

    Uses vLLM's `structured_outputs: {"regex": ...}` request field (vLLM 0.31 on the server enforces it). The older
    field name `guided_regex` is not used: the server silently ignores it, which would look like constrained decoding
    without being it (checked 2026-10-22). If the server rejects the field, decoding falls back to unconstrained, the
    runner's retry-on-invalid still applies, and `self.guided` is False."""

    EXTRA = {"structured_outputs": {"regex": PLAN_REGEX}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.guided = None  # True / False after the first call

    def generate(self, message):
        input_messages = self.messages if self.use_history else (
            ([{"role": "system", "content": self.system}] if self.system else []) + [{"role": "user", "content": message}])
        kwargs = dict(model=self.model_name, messages=input_messages, max_tokens=self.max_tokens,
                      temperature=self.temp, top_p=self.top_p)
        response = None
        if self.guided is not False:
            try:
                response = self.client.chat.completions.create(**kwargs, extra_body=self.EXTRA)
                self.guided = True
            except BadRequestError:
                self.guided = False
        if response is None:
            response = self.client.chat.completions.create(**kwargs)
        if response.usage is not None:
            self.input_tokens_count += response.usage.prompt_tokens or 0
            self.output_tokens_count += response.usage.completion_tokens or 0
        return response.choices[0].message.content
