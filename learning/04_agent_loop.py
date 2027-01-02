import json
import os

import httpx
from dotenv import load_dotenv
from pydantic import validate_call

load_dotenv()


def add(a: int, b: int):
    """add two numbers together"""
    return a + b


add_tool = {
    "type": "function",
    "function": {
        "name": "add",
        "description": "Add two numbers.",
        "parameters": {
            "type": "object",
            "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
            "required": ["a", "b"],
        },
    },
}


def fake_llm(messages):
    if messages[-1]["role"] == "tool":
        result = messages[-1]["content"]
        if "Error:" in result:
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_2",
                        "type": "function",
                        "function": {
                            "name": "add",
                            "arguments": '{"a": 1, "b": 2}',
                        },
                    }
                ],
            }

        return {"role": "assistant", "content": f"The answer is {result}."}
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "add", "arguments": '{"a": "one", "b": 2}'},
            }
        ],
    }


def second_fake_llm(messages):
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "add", "arguments": '{"a": 1, "b": 2}'},
            }
        ],
    }


def real_llm(messages):
    response = httpx.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"},
        json={
            "model": "openai/gpt-6-luna",
            "messages": messages,
            "tools": [add_tool],
            "max_tokens": 1000,
        },
        timeout=60,
    )
    response.raise_for_status()
    data = response.json()
    print(data["usage"])
    return data["choices"][0]["message"]


tools = {"add": validate_call(add)}

messages = [{"role": "user", "content": "what is 1 + 2"}]

MAX_REQUESTS = 5
for _ in range(MAX_REQUESTS):
    print(messages)
    reply = real_llm(messages)
    messages.append(reply)
    if not reply.get("tool_calls"):
        print(reply["content"])
        break
    for tool_call in reply.get("tool_calls"):
        tool_props = tool_call["function"]
        name = tool_props["name"]
        if name not in tools:
            tool_result = (
                f"Error: there is no tool called {name}. Available: {list(tools)}"
            )
        else:
            try:
                tool_arguments = json.loads(tool_props["arguments"])
                tool_result = tools[name](**tool_arguments)
            except Exception as e:
                tool_result = f"Error: {e}"
        messages.append(
            {
                "role": "tool",
                "tool_call_id": tool_call["id"],
                "content": str(tool_result),
            }
        )
else:
    print(len(messages))
    print(f"Max requests limit ({MAX_REQUESTS}) reached")
