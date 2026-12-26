"""fitprint in LangChain: pip install fitprint langchain"""

from langchain_core.tools import tool

from fitprint import Results

results = Results(budget=300)


@tool
@results.tool
def list_orders(city: str) -> list[dict]:
    """List the orders of a city."""
    return [{"id": i, "city": city, "total": i * 1.5} for i in range(5000)]


tools = [list_orders, tool(results.look)]  # For create_agent(model, tools).
