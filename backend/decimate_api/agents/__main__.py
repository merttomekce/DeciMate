from ..research_adapters import FixtureCatalog
from ..research_models import Brief, Research
from .workflow import build_research_graph


def main() -> None:
    brief = Brief(category="television", budget_try=30_000, min_screen_inches=50, preferences=["Movies"])
    research = Research(
        request="A TV for movies.", brief=brief, confirmed=True, candidates=FixtureCatalog().discover(brief),
    )
    report = build_research_graph().invoke({"research": research})["report"]
    print(report.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
