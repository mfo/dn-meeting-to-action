"""The decision graph that reads a meeting chunk by chunk, live or replayed."""
import os

# LangGraph pulls in LangSmith, which only traces when asked to: make sure nothing asks.
for variable in ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
    os.environ[variable] = "false"
