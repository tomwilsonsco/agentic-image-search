import asyncio

from fastmcp import Client


async def main():
    async with Client("http://127.0.0.1:8124/mcp") as client:
        tools = await client.list_tools()
        print([tool.name for tool in tools])
        add_result = await client.call_tool("add", {"a": 1, "b": 2})
        print(add_result.data)


asyncio.run(main())
