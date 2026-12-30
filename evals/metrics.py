"""DeepEval metrics graded by code. A case's facts are in its test case's `metadata`."""

from collections.abc import Callable
from typing import Any

from deepeval.metrics import BaseMetric, ToolCorrectnessMetric
from deepeval.models import DeepEvalBaseLLM
from deepeval.test_case import LLMTestCase

Facts = dict[str, Any]


class CheckMetric(BaseMetric):
    """Passes when `check(facts)` returns None. Otherwise the text it returns is the reason."""

    def __init__(self, name: str, check: Callable[[Facts], str | None]) -> None:
        self.name = name
        self.check = check
        self.threshold = 1.0
        self.async_mode = False

    def measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        problem = self.check(test_case.metadata or {})
        self.reason = problem or "ok"
        self.success = problem is None
        self.score = float(self.success)
        return self.score

    async def a_measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        return self.measure(test_case)

    def is_successful(self) -> bool:
        return bool(self.success)

    @property
    def __name__(self) -> str:
        return self.name


class _NoModel(DeepEvalBaseLLM):
    """ToolCorrectnessMetric asks for a model, but comparing tool names never calls it."""

    def load_model(self, *args: Any, **kwargs: Any) -> "_NoModel":
        return self

    def generate(self, *args: Any, **kwargs: Any) -> str:
        raise RuntimeError("The tool check must not call a model.")

    async def a_generate(self, *args: Any, **kwargs: Any) -> str:
        return self.generate()

    def get_model_name(self, *args: Any, **kwargs: Any) -> str:
        return "none"


class ExpectedToolsMetric(ToolCorrectnessMetric):
    """Every expected tool was called, by name. Passes when the case expects none in particular."""

    def __init__(self) -> None:
        super().__init__(threshold=1.0, model=_NoModel(), async_mode=False)

    def measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        if test_case.expected_tools is None:
            self.score, self.success, self.reason = 1.0, True, "not checked"
            return 1.0
        kwargs["_show_indicator"] = False
        return float(super().measure(test_case, *args, **kwargs))
