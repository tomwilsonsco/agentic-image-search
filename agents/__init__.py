"""The LLM side: tools, agent, spending log and traces."""

import os

# Keep the library from printing a banner and from calling home for updates.
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")
