import asyncio

from fastmcp import Client

from agents.tools import build_server


class FakeSession:
    def list_dates(self):
        return "2023-05-30 | 100% clear"

    def view(self, days, cells, style, outlines):
        print("view was called with", days, cells, style, outlines)
        return "A fake picture", b"not really a jpeg"


async def main():
    server = build_server(FakeSession())
    async with Client(server) as client:
        tools = await client.list_tools()
        print([tool.name for tool in tools])
        # check_val = [tool for tool in tools if tool.name == "view_date"][0]
        # print(check_val)
        # # dates_result = await client.call_tool("list_dates", {})
        # # print(dates_result)
        # get_date = await client.call_tool("view_date", {"day": "2023-05-30"})
        # print(get_date)
        get_date = await client.call_tool(
            "view_date", {"day": "banana"}, raise_on_error=False
        )
        print(get_date)


asyncio.run(main())
