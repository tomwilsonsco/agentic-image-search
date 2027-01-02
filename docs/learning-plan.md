**I'd persist with this project, but change what you're trying to achieve with it.** I'd spend another few evenings learning how the existing system works, then move on to a second project where you build the agentic components yourself.

I've reviewed the original brief, plan, both intermediate reviews, findings and the main agent implementation. I disagree slightly with the recommendation in [findings.md](https://github.com/tomwilsonsco/agentic-image-search/blob/main/docs/findings.md) to move on immediately.

## 1. Has the project actually failed?

I think there are three separate questions here.

| Objective | My assessment |
|---|---|
| Produce a reliable cloud-free imagery search | Partially successful |
| Investigate whether agentic AI improves the process | Successful |
| Learn mainstream AI engineering | Considerable unfinished business |

The evaluation results are genuinely interesting.

| Metric | Rules | Agent | Fixed pipeline v1 |
|---|---:|---:|---:|
| Correct dates | 77% | 96% | 100% |
| All criteria passed | 46% | 62% | 54% |
| Contaminated cells | 0.5% | 0.5% | 0.5% |
| Clear ground lost beyond allowance | 2.7% | 0% | 0.2% |

There's evidence that the LLM adds value, particularly in recovering incorrectly rejected ground. There's much less evidence that giving it autonomy adds value. The sample is too small to establish that conclusively.

I agree with the findings that further work on cloud detection would increasingly become a computer vision project.

However, there's one statement in the findings that I would challenge:

> As a learning project, it largely worked.

The repository demonstrates that these technologies have been successfully integrated. Your own experience suggests you haven't yet acquired the ability to integrate them independently.

That's a significant distinction.

## 2. You've actually built quite a good learning resource

Looking through the implementation, there's a substantial amount of useful AI engineering here, and it's reasonably well separated into modules.

```mermaid
flowchart TD
    A["Pydantic Evals"] --> B["Pydantic AI agent"]
    B <--> C["OpenRouter LLM"]
    B <--> D["MCP toolset"]
    D <--> E["FastMCP server"]
    E --> F["SearchSession"]
    F --> G["Satellite imagery functions"]
    B --> H["Output validation and retries"]
    H --> B
    B -.-> I["OpenTelemetry and Phoenix"]
    C -.-> J["Cost logging"]
```

You have a working example of nearly everything you originally wanted to learn.

The advantage of this particular project is that you already understand the underlying data science problem. You can concentrate entirely on understanding the AI engineering.

I would resist the temptation to start another repository and have Claude Code build another sophisticated system that you don't fully understand.

## 3. What I'd learn from this repository

I'd approach it in the following order, temporarily ignoring most of the geospatial code.

### Evening 1 — MCP and FastMCP

Start with [agents/tools.py](https://github.com/tomwilsonsco/agentic-image-search/blob/main/agents/tools.py).

This is a particularly good starting point because the implementation is relatively short.

You have seven tools exposed through MCP:

- `list_dates`
- `view_date`
- `compare_dates`
- `check_haze`
- `judge_cells`
- `suggest_mosaic`
- `try_mosaic`

I'd want to understand:

- What does `@mcp.tool` actually do?
- How are Python type hints converted into tool schemas?
- How does a client discover the available tools?
- How are images returned to the model?
- How are tool errors communicated?
- Why does the server have access to `SearchSession`?

**Practical exercise:** Write a small, independent MCP client yourself that lists the tools, inspects their schemas and calls one of them without using an LLM.

One particularly interesting aspect of your implementation is this line in `searcher.py`:

```python
toolsets=[MCPToolset(build_server(session))]
```

You're using an **in-process MCP server**. That makes integration convenient, but it conceals much of what makes MCP interesting as a protocol.

I'd subsequently experiment with running the server as a separate process, communicating over stdio, and eventually HTTP.

That's particularly relevant to your previous questions about exposing AILA through MCP to Copilot.

### Evening 2 — Pydantic AI

Read [agents/searcher.py](https://github.com/tomwilsonsco/agentic-image-search/blob/main/agents/searcher.py).

The core agent definition is remarkably small:

```python
agent = Agent(
    model,
    name="searcher",
    output_type=Answer,
    instructions=INSTRUCTIONS,
    toolsets=[MCPToolset(build_server(session))],
    retries=3,
)
```

There is a surprising amount of behaviour abstracted away here.

I'd want to be able to explain exactly what happens between calling `agent.run()` and receiving `result.output`.

In particular:

- Who decides which tool to call?
- Who actually executes the Python function?
- How does the result enter the next model request?
- Where is conversation history held?
- How does the model know when to finish?
- How is structured output enforced?
- What causes another model request?

Your output validator is a particularly useful example:

```python
@agent.output_validator
def dates_were_checked(answer: Answer) -> Answer:
    ...
    if problems := check(answer.dates, pick):
        raise ModelRetry(problems)
```

This is an important general pattern for building reliable agents. You can enforce business rules programmatically and give the model an opportunity to correct its response.

**Practical exercise:** Build a tiny Pydantic AI agent with a single ordinary Python tool, structured output and a validator. Then replace the ordinary tool with an MCP tool. Understand what you've gained by doing so.

### Evening 3 — Phoenix and observability

Read [agents/tracing.py](https://github.com/tomwilsonsco/agentic-image-search/blob/main/agents/tracing.py).

This might be the most professionally valuable part for you, given your AILA evaluation work.

Your implementation already involves:

- OpenTelemetry
- OpenInference
- Trace providers
- Span processors
- OTLP exporters
- Automatic agent instrumentation
- Custom parent spans
- Trace metadata

I'd run a single search and spend an hour investigating its trace in Phoenix.

Take the Angus bright ground example, where the agent performed well, and then Mull, where it performed poorly.

Try to reconstruct:

1. What information the model received.
2. Which tools it selected.
3. What those tools returned.
4. When it changed its mind.
5. Whether validation triggered additional requests.
6. Which individual model decision contributed to an incorrect result.

**Practical exercise:** Add your own instrumentation to one of the underlying search functions and see where it appears in Phoenix. Then try attaching an evaluation result to the corresponding trace.

There is a useful distinction to learn here between **observability** (what happened during execution) and **evaluation** (whether what happened was satisfactory).

### Evening 4 — Agent architecture

Compare these two files:

- [agents/searcher.py](https://github.com/tomwilsonsco/agentic-image-search/blob/main/agents/searcher.py)
- [agents/pipeline.py](https://github.com/tomwilsonsco/agentic-image-search/blob/main/agents/pipeline.py)

Together with [agentic-vs-rule-based.md](https://github.com/tomwilsonsco/agentic-image-search/blob/main/docs/agentic-vs-rule-based.md), these are potentially the most valuable architectural lessons in the repository.

You have implemented two genuinely different approaches.

| Decision | Agent | Fixed pipeline |
|---|---|---|
| Which images to inspect | LLM | Python |
| Which blocks to inspect | LLM | Python |
| Whether a cell is cloudy | LLM | LLM |
| How to construct a mosaic | Python | Python |
| When to stop investigating | LLM, subject to constraints | Python |

Understanding where to place autonomy is a much more transferable skill than knowing the syntax for creating an agent.

There's a direct parallel with AILA. How much freedom should a legal research assistant have to decide what legislation to investigate, which cross-references to follow and when sufficient evidence has been gathered?

### Evening 5 — Pydantic Evals

Read:

- [evals/run.py](https://github.com/tomwilsonsco/agentic-image-search/blob/main/evals/run.py)
- [evals/schema.py](https://github.com/tomwilsonsco/agentic-image-search/blob/main/evals/schema.py)
- [evals/cases.yaml](https://github.com/tomwilsonsco/agentic-image-search/blob/main/evals/cases.yaml)

You already have considerable experience designing evaluations through lexchat-eval, so I'd focus on the framework itself.

**Practical exercise:** Create an evaluation of agent behaviour rather than final answer quality.

For example:

- Did the agent call `check_haze` for every selected date?
- Did it unnecessarily request the same image twice?
- Did it inspect every selected cell at the required resolution?
- Did it make redundant tool calls?

This is especially interesting because your existing implementation checks that selected cells have been viewed, but insufficiently close inspection can still produce a warning rather than reject the final answer.

You have a concrete example of the difference between instructions, programmatically enforced constraints and evaluated behaviour.

## 4. Would I develop the project any further?

I'd consider **one additional feature**, corresponding to option 2 in your findings.

Build a conversational agent that sits above the existing search functionality.

For example:

> Find me clear imagery of the Isle of Skye from June 2023. If there's insufficient coverage, extend the search into July, but ask me before using anything from August.

This would introduce several genuinely new learning opportunities.

| Concept | Application |
|---|---|
| Multi-turn conversations | Remember the user's original requirements |
| Dependencies and state | Maintain the current search parameters |
| Human-in-the-loop | Request permission to extend dates |
| Tool selection | Choose whether to search, refine or retrieve results |
| Agent orchestration | Delegate an imagery search |
| MCP client/server separation | Expose the existing search as an independent service |
| Trajectory evaluation | Check whether the agent followed the correct process |

You could even use the existing deterministic picker underneath and remove vision models entirely from this new exercise.

I'd leave the Dash application, GeoTIFF download, further model comparisons and additional cloud detection work alone.

## 5. How I'd change your use of coding agents

I think this is probably more important than your choice of project.

You're already sufficiently experienced in Python and software development that you don't need to write every line of boilerplate yourself. But you do need to write the parts you're trying to learn.

I'd temporarily give Claude Code instructions along these lines:

> This is a learning project. Act as a technical tutor and code reviewer.
>
> - Do not implement features unless explicitly requested.
> - Explain the relevant framework concepts before suggesting implementation.
> - Direct me to the relevant official documentation.
> - Give me small implementation exercises.
> - Let me write the code.
> - Review my implementation and explain any weaknesses.
> - Ask me to predict behaviour before running experiments.
> - Prefer minimal examples over production-ready abstractions.

I'd also create a separate `learning/` directory for small, self-contained experiments, independent of the existing implementation.

## 6. What I'd do for a second project

Once you've worked through the above, I'd choose something text-based, with easily verifiable answers and a genuine requirement for tool use.

My preference for you would be a **data catalogue investigation agent**.

Give it several local datasets, a DuckDB database, some metadata and accompanying documentation. Allow it to answer questions such as:

> Which datasets could I use to investigate changes in Scottish housebuilding since 2015? Check geographical coverage, missing years, compatibility of identifiers and any relevant changes in definitions.

This could naturally incorporate MCP, SQL tools, RAG, conversational memory, human approval, provenance, tracing and evaluations. It also relates to your recent work on metadata and data discovery in Scottish Government.

Importantly, you could build it incrementally yourself.

---

**My recommendation:** Spend another 4–5 evenings on the existing repository, treating it as a worked example. Then build something small from scratch without allowing a coding agent to implement the core AI engineering.

I'd measure success by whether you could open an empty directory and independently build a Pydantic AI agent that consumes an MCP server, produces validated structured output, sends traces to Phoenix and runs against an evaluation dataset.

If you can do that, you'll have achieved much of what you originally wanted from this Christmas project, regardless of whether it can detect cloud shadows over Mull.