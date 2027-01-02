# Learning tasks

Exercises for the [learning plan](learning-plan.md), towards answering the
[learning questions](learning-questions.md).

## Evening 1: MCP and FastMCP (questions 1 and 2)

### Read

- [x] `agents/tools.py:43-57`: `view_date`. Notice how much is written for the LLM to read.
- [x] `agents/tools.py:23-32`: how errors and images are returned.
- [x] `agents/searcher.py:90`: the one line connecting the agent to the server.
- [x] `agents/session.py:152` and `:313`: skim `view` and `judge`. Ignore the geospatial code.
- [x] [FastMCP docs](https://gofastmcp.com) on tools, the client and transports. The version
      here is 4.2.5, so older tutorials may differ.

### Write a client, with no LLM

In `learning/01_mcp_client.py`. Run it from `/app` with `python -m learning.01_mcp_client`.

- [x] Write a `FakeSession` with `list_dates` and `view` methods.
- [x] Connect with `async with Client(server) as client:` and print `await client.list_tools()`.
- [x] Loop over the tools and print only each `tool.name`. There should be seven.
- [x] Print `tool.input_schema` for `view_date` and compare it with the Python function.
      Where did each part come from? Is `session` in there?
- [x] Call `list_dates` with `await client.call_tool("list_dates", {})` and print the result.
- [x] Call `view_date` with `day` set to `"2023-05-30"`.
  - What type is the date when it reaches `view`?
    A: datetime.date
  - What happened to the image bytes in the result, and why?

### Predict, then test

Write down each prediction before running anything.

- [x] What happens if you call `view_date` with `day="banana"`? Does `view` run?
      (`call_tool` raises an exception on errors. Pass `raise_on_error=False` to see the
      result itself.)
- [x] What changes in the schema without the docstring, or without the `Literal` on `style`?
      A: no docstring: description is None. pt2: json does not show 'enum': ['colour', 'snow']
      (Try this on a small server of your own, or undo the change to `agents/tools.py` after.)
- [x] What is the difference between raising `ToolError` and any other exception in a tool?
      A: ToolError tells the model how to correct the call?

### Afterwards

- [x] Run a server as a separate process over stdio, then over HTTP. What changes in the
      client, and what stays the same?
      A: what changes - how call Client()
         what stays the same - how use the tools.
- [x] Answer questions 1 and 2 in your own words, and score yourself from 0 to 4.

## Evening 2: Agent loops, control and state (questions 3, 4 and 5)

*Answer question 2 before reading on, as some of these tasks give parts of it away.*

Run everything from `/app`, such as `python -m learning.04_agent_loop`. Use a fake LLM
first, so mistakes cost nothing. Write predictions down before running.

### An agent loop with no framework (question 3)

In `learning/04_agent_loop.py`, without Pydantic AI or MCP.

- [x] Write an `add` function and its tool definition in JSON, by hand.
- [x] Write a fake LLM: a function that takes the messages and returns a tool call the first
      time, and a final answer the second.
- [x] Write the loop: send the messages, run any tool asked for, add the result, repeat.
      Print the messages before each request.
- [x] What ends your loop? Add a limit on the number of requests, and make the fake LLM ask
      for tools forever to test it.
- [x] Make the fake LLM ask for a tool that doesn't exist, then send `"one"` for `a`. Return
      the error as the tool's result, so the loop carries on.
- [ ] Swap in a real call to `openai/gpt-6-luna` through OpenRouter, using `httpx`. Keep the
      request limit. These calls aren't in the project's spending log. Never print the API key.
- [ ] Ask it something that doesn't need the tool. What does it do?

### The same with Pydantic AI (questions 3 and 4)

In `learning/05_pydantic_agent.py`. For the model, use
`openrouter("openai/gpt-6-luna", "learning")` from `agents.searcher`, which logs the cost.
`FunctionModel` is Pydantic AI's fake LLM: see `scripted` in `tests/test_agents.py:58`.

- [ ] Make an agent with `add` as a plain tool (`@agent.tool_plain`), and run it.
- [ ] Print `result.all_messages()` and match each message to a step in your own loop.
- [ ] List what Pydantic AI did that you had to write yourself in `04`.
- [ ] Replace the plain tool with your `03` MCP server, using `MCPToolset`. What changed in
      the messages? What did you gain?

### Controlling the agent (question 4)

- [ ] Give your agent an `output_type`: a Pydantic model with a number and an explanation.
- [ ] Add a rule in the instructions only, such as "the explanation must be under 10 words".
      Run it a few times. Is it always followed?
- [ ] Enforce the same rule with `@agent.output_validator` and `ModelRetry`. Find the retry
      in the messages.
- [ ] Predict: what happens if the rule can never be met? Test it with a fake LLM.
- [ ] Add `UsageLimits` with a low `request_limit`. What does your code get when it's reached?
- [ ] Read `agents/searcher.py:16-58` and `:94-103`, then sort these into "guaranteed by
      code" and "only influences the LLM":
  - thin haze is not acceptable
  - at most 60 tool calls
  - cells must be viewed closely before they are cleared
  - don't repeat a picture
  - every date in the answer has an image
  - the report is two to five plain sentences

### State (question 5)

In `learning/06_state.py`.

- [ ] Write a `Counter` class holding a total, and a tool that adds to it. Pass it to the
      agent with `deps_type` and `RunContext`. Is the counter in the tool's schema?
- [ ] Run the agent twice, with a new `Counter` each time, then with the same one. What
      carries over? Does the LLM remember the first run?
- [ ] Run it again with `message_history=result.all_messages()`. What does the LLM know now?
- [ ] Read `SearchSession.__init__` (`agents/session.py:49`). For each attribute, does the
      LLM ever see it? If so, through which tool?
- [ ] Make a tool that reads the total, sleeps briefly, then writes it back. Have a fake LLM
      call it several times in one reply. Is the total right? Fix it with a lock.
- [ ] Find where `SearchSession` does the same (`self.lock`). What could go wrong without it?
- [ ] On paper: how would you change `agents/tools.py` so that two users could search at once?

### Afterwards

- [ ] Answer questions 3, 4 and 5 in your own words, and score yourself from 0 to 4.
