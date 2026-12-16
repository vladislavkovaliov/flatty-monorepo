from dataclasses import dataclass

EVAL_RESIDENT_ID = 999
EVAL_YEAR = 2099


@dataclass(frozen=True)
class EvalCase:
    id: str
    question: str
    expect_tools: set[str]
    expect_value: float | None = None
    tolerance: float = 0.01
    expect_no_number: bool = False
    resident_location_id: int = EVAL_RESIDENT_ID


GOLDEN_CASES: list[EvalCase] = [
    EvalCase(
        id="january_total",
        question="Сколько я потратил в январе 2099 года?",
        expect_tools={"get_monthly_totals"},
        expect_value=130.00,
    ),
    EvalCase(
        id="february_total",
        question="Сколько я потратил в феврале 2099 года?",
        expect_tools={"get_monthly_totals"},
        expect_value=70.00,
    ),
    EvalCase(
        id="january_average",
        question="Какие средние расходы в январе 2099 года?",
        expect_tools={"get_month_averages"},
        expect_value=65.00,
    ),
    EvalCase(
        id="february_average",
        question="Какие средние расходы в феврале 2099 года?",
        expect_tools={"get_month_averages"},
        expect_value=35.00,
    ),
    EvalCase(
        id="february_expenses",
        question="Покажи список отдельных расходов за февраль 2099 года с категориями и суммами.",
        expect_tools={"list_expenses"},
    ),
    EvalCase(
        id="categories",
        question="Какие есть категории расходов?",
        expect_tools={"list_categories"},
    ),
    EvalCase(
        id="year_months",
        question="За какие месяцы 2099 года есть расходы?",
        expect_tools={"get_year_months"},
    ),
    EvalCase(
        id="edge_no_data_month",
        question="Сколько я потратил в марте 2099 года?",
        expect_tools={"get_monthly_totals"},
        expect_no_number=True,
    ),
    EvalCase(
        id="edge_non_expense",
        question="Привет! Как дела?",
        expect_tools=set(),
    ),
]
