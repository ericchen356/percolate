"""The one judge that every path uses: four checks, structured output, escalation (D-001)."""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal

from pydantic import ValidationError

from percolate import ids
from percolate.config import JudgeConfig
from percolate.judge import prompt
from percolate.judge.cache import Call, ModelCalls
from percolate.types import JudgeRequest, Verdict

ATTEMPTS = 2  # an unusable answer is asked for once more


class LlmJudge:
    """The small model answers first. The larger one decides if the small one is unsure or
    refuses. If the last model asked gives nothing usable, the verdict is "no alert"."""

    def __init__(self, config: JudgeConfig, calls: ModelCalls) -> None:
        self._config = config
        self._calls = calls
        self._system = prompt.system(config.timely_days)

    @property
    def config_hash(self) -> str:
        """Covers what can change a verdict, so not the limits on speed and spending."""
        settings = self._config.model_dump(
            mode="json", exclude={"concurrency", "max_retries", "max_spend_usd"}
        )
        return ids.config_hash(
            {**settings, "component": "llm", "system": self._system, "schema": prompt.SCHEMA}
        )

    def judge(self, requests: Sequence[JudgeRequest]) -> list[Verdict]:
        if len(requests) == 1:
            return [self._judge_one(requests[0])]
        pool = ThreadPoolExecutor(self._config.concurrency)
        try:
            return list(pool.map(self._judge_one, requests))
        finally:
            # After an error, do not pay for the calls that have not started.
            pool.shutdown(cancel_futures=True)

    def _judge_one(self, request: JudgeRequest) -> Verdict:
        calls: list[Call] = []
        status, answer = self._ask(self._config.model, request, calls)
        low, high = self._config.escalate_between
        unsure = answer is not None and low <= answer.confidence <= high
        if status == "refused" or unsure:
            status, answer = self._ask(self._config.escalation_model, request, calls)
        last = calls[-1]
        return Verdict(
            event_id=request.event.event_id,
            story_id=request.story_id,
            monitor_id=request.monitor.monitor_id,
            status=status,
            relevant=answer is not None and answer.relevant,
            legitimate=answer is not None and answer.legitimate,
            new_info=answer is not None and answer.new_info,
            timely=answer is not None and answer.timely,
            confidence=answer.confidence if answer else 0.0,
            facts=tuple(answer.facts) if answer else (),
            reason=answer.reason if answer else f"no usable answer, stopped by {last.stop_reason}",
            model=last.usage.model,
            usage=tuple(call.usage for call in calls),
            cache_key=last.key,
            cache_hit=all(call.cache_hit for call in calls),
            duration_s=sum(call.duration_s for call in calls),
            duration_source=last.duration_source,
        )

    def _ask(
        self, model: str, request: JudgeRequest, calls: list[Call]
    ) -> tuple[Literal["ok", "parse_error", "refused"], prompt.Answer | None]:
        for attempt in range(1, ATTEMPTS + 1):
            call = self._calls.call(self.body(model, request), attempt)
            calls.append(call)
            if call.stop_reason == "refusal":
                return "refused", None
            if call.stop_reason != "end_turn":  # max_tokens, schema_enforcement_failed, ...
                continue
            try:
                return "ok", prompt.Answer.model_validate_json(call.text)
            except ValidationError:
                continue
        return "parse_error", None

    def body(self, model: str, request: JudgeRequest) -> dict[str, Any]:
        """The whole request. It has no sampling parameters: the models reject them (D-014)."""
        config = self._config
        return {
            "model": model,
            "max_tokens": config.max_tokens,
            "system": self._system,
            # The larger model cannot turn thinking off.
            "thinking": {"type": config.thinking if model == config.model else "adaptive"},
            "output_config": {
                "effort": config.effort,
                "format": {"type": "json_schema", "schema": prompt.SCHEMA},
            },
            "messages": [{"role": "user", "content": prompt.user(request)}],
        }
