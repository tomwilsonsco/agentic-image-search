Questions to test whether you've acquired **transferable AI engineering knowledge**.

I'd use the following ten questions as your learning objectives for this project.

## MCP

### 1. What problem does MCP solve, and when would I choose it over exposing Python functions directly to an agent?

You should be able to explain:

- The relationship between an MCP host, client and server.
- Tool discovery and schemas.
- In-process, stdio and HTTP transports.
- The benefits and overheads of MCP.
- Whether your existing server could be consumed by another application.

A: The MCP server can be running separately from the client and the agent can discover and run tools over http
The MCP server allows an LLM to discover what tools are available and their input arguments in a standard way.
For testing/development locally can use in-process tests and stdio, in production would communicate over http.
In the case of this repo image-search could not be consumed by another application as it needs access to `build_server(session)` in this code.

**Model answer (Claude):**

MCP is a standard way for applications to offer tools to AI applications. Without it, each
application needs its own code to connect to each set of tools. With it, a server is
written once and any MCP client can use it.

- **Host, client, server:** the host is the AI application, such as Claude Code or
  `agents/searcher.py`. It runs the agent and calls the LLM. Inside it, a client holds the
  connection to one server. The server offers the tools and runs them. The LLM never talks
  to the server: the host passes tool descriptions, requests and results between them.
- **Discovery:** the client asks the server for its tools, and gets each one's name,
  description and input schema. FastMCP makes these from the function name, docstring and
  type hints. The host then includes them in its requests to the LLM.
- **Transports:** in-process suits tests, or tools used by one program. stdio suits tools
  on the user's own machine, where the host starts the server. HTTP suits a server that is
  shared or on another machine. The tools are used the same way in each.
- **Benefits:** tools can be reused by several applications, written in any language, and
  run, updated and secured separately from the agent.
- **Overheads:** more code and processes to run, everything must be converted to JSON
  (images become base64), and calls are slower. A shared server also needs authentication
  and a way to keep users' state apart.
- **When to choose it:** when more than one application needs the tools, or they must run
  separately from the agent. For one agent in one Python program, plain functions are
  simpler.
- **This repo:** not as it stands. The tools could be served over stdio or HTTP, but
  `build_server(session)` needs a search that Python has already set up, and no tool starts
  one. It would need a tool such as `start_search(area, start, end)` that returns a search
  ID, which the other tools then take, so that each user has their own `SearchSession`.


### 2. What actually happens when an LLM calls one of my MCP tools?

Trace a call to `view_date()` from beginning to end.

- How does the model know the tool exists?
The agent is given toolsets when it is defined, in this case `searcher.py` has `toolsets=[MCPToolset(build_server(session))]`. The LLM can then see the name, description, input arguments of each tool. 
- Who generates and validates the arguments?
The LLM generates the arguments, the MCP server validates them
- Who executes the Python function?
The server application
- How is the image returned to the model?
The agent receives base64 encoded image from the server, adds it to the conversations, and sends the conversation to the LLM in a new request.
- What happens if execution fails?
The error message on running the tool is returned to the agent, for example if invalid argument datatype provided, the agent then returns this response to the LLM so it can revise it

**Model answer (Claude):**

1. **Pydantic AI** asks the server for its tools, through the MCP client in `MCPToolset`.
   **FastMCP** replies with each tool's name, description and input schema.
2. **Pydantic AI** sends the LLM the instructions, the question and those tool descriptions,
   and sends the descriptions again with every request.
3. **The LLM** generates the arguments. It replies with a request to call `view_date` with
   `{"day": "2023-05-30"}`. This is only text: the LLM runs nothing.
4. **Pydantic AI** reads the reply, sees a tool call and passes it to the MCP client, which
   sends it to the server.
5. **FastMCP** validates the arguments against the type hints, using Pydantic, and turns the
   string into a `date`.
6. **FastMCP** runs `view_date`, which calls `picture`, then `session.view`. The session
   makes the picture and returns a caption and JPEG bytes.
7. **FastMCP** sends back a text block and an image block, with the bytes as base64.
8. **Pydantic AI** adds the result to the conversation and sends all of it to the LLM in a new
   request. With OpenRouter, the picture goes in a user message, as a base64 data URL.
9. **The LLM** sees the picture, and either asks for another tool or gives its answer.

If it fails:

- **`day="banana"`:** stops at step 5. FastMCP rejects it, so `view_date` and `session.view`
  never run.
- **A date with no image:** a valid date, so it passes step 5 and fails in step 6.
  `session.view` raises `ValueError`, which `checked` turns into a `ToolError`.
- **In both cases** the server returns a result marked as an error. Pydantic AI sends the
  message to the LLM, which can correct the call. After too many failures, the run stops
  with an exception.

## Pydantic AI and agent orchestration

### 3. What exactly is an agent, and could I implement a basic agent loop without an agent framework?

You should understand:

- Model requests and responses.
- Tool calls and tool results.
- Conversation history.
- Iteration and termination conditions.
- What Pydantic AI abstracts away for you.

**This is probably the single most important question.**

### 4. How can I constrain the behaviour of a probabilistic agent using deterministic code?

Consider:

- System instructions.
- Pydantic output schemas.
- Input and output validators.
- `ModelRetry`.
- Usage limits.
- Programmatically enforced business rules.

You should be able to explain which constraints provide guarantees and which merely influence behaviour.

### 5. Where does state live in an agentic application, and how is it managed?

Consider your `SearchSession` implementation.

- What does the LLM know at any particular point?
- What information exists only in Python?
- What is sent back to the model on subsequent requests?
- How do concurrent tool calls affect shared state?
- How would you support multiple simultaneous users or searches?

## Observability and evaluation

### 6. How does an individual model request become part of a trace in Phoenix?

You should understand:

- The relationship between traces, spans and attributes.
- OpenTelemetry and OpenInference.
- Automatic versus manual instrumentation.
- How traces are exported and stored.
- What information Phoenix can and cannot tell you.

### 7. Given an incorrect agent response, how would I establish why it failed?

Take an actual failed search from your evaluation dataset and distinguish between:

- Inadequate source data.
- Incorrect tool selection.
- Incorrect tool arguments.
- Tool implementation errors.
- Insufficient information reaching the model.
- Incorrect model interpretation.
- Premature termination.
- Inadequate validation.

You should be able to support your diagnosis with evidence from traces and intermediate outputs.

### 8. How would I design an evaluation that establishes whether an agentic system is actually better?

Consider:

- Deterministic baselines.
- Component-level versus end-to-end evaluation.
- Outcome versus trajectory evaluation.
- Repeated runs and non-determinism.
- Development versus held-out test cases.
- Accuracy, cost, latency and reliability.
- Whether an observed improvement is meaningful.

Given your AILA experience, I suspect this is already your strongest area.

## Architecture and technical judgement

### 9. How do I decide which parts of an AI application should be agentic?

You should be able to justify when to use each of the following:

- Deterministic Python.
- A conventional ML model.
- A specialist computer vision model.
- A decision model such as Clef.
- A generative LLM call.
- An autonomous agent.
- Multiple collaborating agents.

Use your image search application as a worked example, including what you've learned from comparing the agent and fixed pipeline.

### 10. Could I build a small, observable, testable agentic application from scratch?

Given an empty Python repository and access to official documentation, could you:

- Create an MCP server with two tools.
- Connect a Pydantic AI agent to it.
- Define structured output.
- Implement validation and retries.
- Maintain application state.
- Trace execution in Phoenix.
- Create a small evaluation dataset.
- Compare performance against a baseline.

You can use a coding assistant for explanations, debugging and reviewing your implementation.

The important thing is that **you make and understand the implementation decisions yourself.**

---

## Suggested learning schedule

| Evening | Topic | Questions |
|---|---|---|
| 1 | MCP and tool execution | 1, 2 |
| 2 | Agent loops and validation | 3, 4 |
| 3 | State management and tracing | 5, 6 |
| 4 | Debugging and evaluation | 7, 8 |
| 5 | Architecture and model selection | 9 |
| 6–7 | Independent implementation | 10 |

## How I'd assess yourself

Score each question from 0 to 4.

| Score | Level |
|---|---|
| 0 | I don't understand this yet. |
| 1 | I recognise the terminology. |
| 2 | I can explain how it works conceptually. |
| 3 | I can demonstrate it using my existing repository. |
| 4 | I can implement, modify and troubleshoot it independently. |

I'd aim for **at least 30/40, with no individual score below 2.**

I wouldn't expect you to memorise framework syntax or reproduce complex implementations unaided. Looking things up is entirely reasonable.

The test I'd ultimately apply is whether you could sit down with another data scientist, explain how the application works, defend your architectural choices, diagnose its shortcomings and help them build something similar for a completely different problem.