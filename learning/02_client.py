import asyncio
import os

from fastmcp import Client


async def main():
    async with Client("http://127.0.0.1:8123/mcp") as client:
        tools = await client.list_tools()
        print([tool.name for tool in tools])
        dates_result = await client.call_tool("list_dates", {})
        print(dates_result)
        print(os.getpid())
        get_date = await client.call_tool("view_date", {"day": "2023-05-30"})
        print(get_date)


asyncio.run(main())
