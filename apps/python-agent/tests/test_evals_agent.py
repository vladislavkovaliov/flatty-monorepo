import asyncio
from dataclasses import dataclass

import pytest
from mcp import Client

from app.agent.loop import AgentResult, run_agent
from app.agent.mcp_client import build_server_params
from app.agent.ollama_client import build_ollama_client
from app.config import Config
from app.db.connection import Pool
from app.eval_utils import extract_number
from tests.golden import GOLDEN_CASES, EvalCase


@dataclass
class CaseResult:
    case: EvalCase
    result: AgentResult
    tool_ok: bool
    numeric_ok: bool

    @property
    def ok(self) -> bool:
        return self.tool_ok and self.numeric_ok


def _tool_matches(case: EvalCase, used_tools: list[str]) -> bool:
    used = set(used_tools)
    if case.expect_tools and not case.expect_tools.issubset(used):
        return False
    return bool(case.expect_tools) or not used


def _numeric_matches(case: EvalCase, answer: str) -> bool:
    value = extract_number(answer)

    if case.expect_value is not None:
        return value is not None and abs(value - case.expect_value) <= case.tolerance
    if case.expect_no_number:
        return value is None or value == 0.0
    return True


def test_golden_dataset_metrics(
    seeded_pool: Pool,
    eval_database_url: str,
    eval_ollama_config: Config,
) -> None:
    ollama = build_ollama_client(eval_ollama_config)

    async def run_all() -> list[CaseResult]:
        results: list[CaseResult] = []
        async with Client(build_server_params(eval_database_url)) as mcp:
            for case in GOLDEN_CASES:
                result = await run_agent(
                    ollama,
                    mcp,
                    case.question,
                    eval_ollama_config.ollama,
                    case.resident_location_id,
                )
                results.append(
                    CaseResult(
                        case=case,
                        result=result,
                        tool_ok=_tool_matches(case, result.used_tools),
                        numeric_ok=_numeric_matches(case, result.answer),
                    )
                )
        return results

    results = asyncio.run(run_all())

    print("\nEval report:")
    for row in results:
        status = "PASS" if row.ok else "FAIL"
        print(
            f"  [{status}] {row.case.id}: tools={row.result.used_tools} "
            f"answer={row.result.answer!r}"
        )

    tool_accuracy = sum(r.tool_ok for r in results) / len(results)
    numeric_rows = [
        r for r in results if r.case.expect_value is not None
    ]
    numeric_accuracy = (
        sum(r.numeric_ok for r in numeric_rows) / len(numeric_rows)
        if numeric_rows
        else 1.0
    )
    print(f"Tool accuracy: {tool_accuracy:.2%}")
    print(f"Numeric accuracy: {numeric_accuracy:.2%}")

    failures = [
        (
            f"{row.case.id}: question={row.case.question!r} "
            f"expected_tools={row.case.expect_tools} got_tools={row.result.used_tools} "
            f"expected_value={row.case.expect_value} got_answer={row.result.answer!r}"
        )
        for row in results
        if not row.ok
    ]
    assert not failures, "Eval failures:\n" + "\n".join(failures)


def test_dialogue_continuation_eval(
    seeded_pool: Pool,
    eval_database_url: str,
    eval_ollama_config: Config,
) -> None:
    async def run_dialogue() -> tuple[AgentResult, AgentResult]:
        async with Client(build_server_params(eval_database_url)) as mcp:
            ollama = build_ollama_client(eval_ollama_config)
            first = await run_agent(
                ollama,
                mcp,
                "Сколько я потратил в январе 2099 года?",
                eval_ollama_config.ollama,
                999,
            )
            history = [
                {"role": "user", "content": "Сколько я потратил в январе 2099 года?"},
                {"role": "assistant", "content": first.answer},
            ]
            second = await run_agent(
                ollama,
                mcp,
                "А в феврале?",
                eval_ollama_config.ollama,
                999,
                history=history,
            )
            return first, second

    first, second = asyncio.run(run_dialogue())

    assert first.used_tools == ["get_monthly_totals"]
    assert extract_number(first.answer) == pytest.approx(130.0, abs=0.01)
    assert "get_monthly_totals" in second.used_tools
    assert extract_number(second.answer) == pytest.approx(70.0, abs=0.01)
