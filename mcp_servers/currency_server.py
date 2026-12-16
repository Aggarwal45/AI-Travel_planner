# MCP server that offers three tools: get_rate, convert and get_daily_cost.
# Mock mode reads fixed rates from currency.json. Real mode uses Frankfurter,
# which needs no key. We use its v2 API because v1 does not have the Dubai dirham.
# Daily costs are our own rough estimates in both modes: we have no real source.

from mcp.server.fastmcp import FastMCP

from app import config
from mcp_servers.common import fetch_json, find_by_name, load_mock, run_server
from mcp_servers.tool_cache import ask_once

mcp = FastMCP("currency", log_level="WARNING")


def find_rate(from_currency, to_currency):
    """Return (rate, date of the rate)."""
    if config.MOCK_MODE:
        data = load_mock("currency.json")
        # The file stores the value of each currency in rupees.
        # Dividing two of them gives the rate between any pair.
        from_value = find_by_name(data["value_in_inr"], from_currency)
        to_value = find_by_name(data["value_in_inr"], to_currency)
        return from_value / to_value, data["date"]

    url = f"https://api.frankfurter.dev/v2/rate/{from_currency}/{to_currency}"
    data = ask_once("rates", url, lambda: fetch_json("GET", url))
    return data["rate"], data["date"]


@mcp.tool()
def get_rate(from_currency: str, to_currency: str) -> dict:
    """Exchange rate between two currencies, as 3-letter codes such as INR or AED."""
    from_currency = from_currency.strip().upper()
    to_currency = to_currency.strip().upper()
    rate, date = find_rate(from_currency, to_currency)
    return {"from": from_currency, "to": to_currency, "rate": round(rate, 6), "date": date}


@mcp.tool()
def convert(amount: float, from_currency: str, to_currency: str) -> dict:
    """Convert an amount of money from one currency to another."""
    from_currency = from_currency.strip().upper()
    to_currency = to_currency.strip().upper()
    rate, date = find_rate(from_currency, to_currency)
    return {
        "amount": amount,
        "from": from_currency,
        "to": to_currency,
        "converted": round(amount * rate, 2),
        "date": date,
    }


@mcp.tool()
def get_daily_cost(city: str) -> dict:
    """Rough cost of food, local transport and tickets for one adult for one day.
    "source" says where the number comes from."""
    data = load_mock("daily_costs.json")
    for name, cost in data["cities"].items():
        if name.lower() == city.strip().lower():
            return cost
    return data["other"]


if __name__ == "__main__":
    run_server(mcp)
