"""fitprint in the OpenAI Agents SDK: pip install fitprint openai-agents"""

from agents import Agent, function_tool

from fitprint import Results

results = Results(budget=300)


@function_tool
@results.tool
def list_orders(city: str) -> list[dict]:
    """List the orders of a city.

    Args:
        city: The name of the city.
    """
    return [{"id": i, "city": city, "total": i * 1.5} for i in range(5000)]


agent = Agent(name="Shop", tools=[list_orders, function_tool(results.look)])
