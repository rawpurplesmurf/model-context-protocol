# GitHub Copilot Instructions - MCP Network Tools Project

## Project Architecture

This is a **dual-server Model Context Protocol (MCP) implementation** with three main components:

1. **MCP Server** (`server.py`, port 8000) - FastAPI server providing network tools (NTP time, ping)
2. **MCP Client** (`client.py`, port 8001) - Ollama LLM integration with intelligent tool routing  
3. **Web UI** (`ui/`, port 5173) - React+Vite chat interface with real-time MCP workflow visualization

### Data Flow Architecture
- **User → Web UI → MCP Client → MCP Server → Tools → Response Chain**
- Client performs intelligent routing: direct tool calls for keywords ("time", "ping") vs LLM reasoning
- Optional Redis caching layer in server with graceful fallback when unavailable

### Key Architectural Patterns

- **Service Layer Pattern**: `ToolService` and `LLMService` classes separate concerns in `server.py`
- **Async-First**: All I/O operations use `async`/`await` with `asyncio.to_thread()` for blocking calls
- **Direct Tool Routing**: Client bypasses LLM for predictable queries (time/ping keywords)
- **Tool Result Integration**: Two-pass LLM calls - first to detect tool usage, second with results

## Development Workflow

### Essential Commands (via npm scripts)
```bash
npm run setup          # Automated environment setup
npm start              # Start all three services with logging
npm test               # Run pytest + Playwright tests  
npm run install:all    # Install Python + Node.js + Playwright deps
```

### Individual Service Development
```bash
npm run dev:server     # Server only with auto-reload (port 8000)
npm run dev:client     # Client only with auto-reload (port 8001)  
npm run dev:ui         # UI only with Vite hot-reload (port 5173)
```

## Critical Implementation Details

### Environment Configuration
- **Server config**: `.env` (Redis, NTP servers, server port) - copy from `.env.example`
- **Client config**: `.env.client` (Ollama URL/model, MCP server URL) - copy from `.env.client.example`  
- **Required model**: `qwen2.5:7b-instruct` (install: `ollama pull qwen2.5:7b-instruct`)
- **Dual environment pattern**: Server loads `.env`, client loads `.env.client` using `load_dotenv()` calls

### Testing Architecture
- **Backend**: `tests/` directory using pytest with async fixtures from `conftest.py`
- **Frontend**: `ui/tests/` using Playwright for end-to-end UI testing
- **Prerequisites**: All services must be running for tests to pass (ports 8000, 8001, 5173)
- **Coverage**: Use `--cov=. --cov-report=html` for coverage reports
- **Async patterns**: All test fixtures use `@pytest_asyncio.fixture` and `AsyncGenerator` patterns

### Tool Implementation Pattern (server.py)
```python
async def _execute_tool(self, args) -> ToolCallResponse:
    # Use asyncio.to_thread() for blocking operations
    result = await asyncio.to_thread(blocking_operation, args)
    return ToolCallResponse(status="success", result_data=result)
```

### Client LLM Integration Pattern (client.py)
```python
# Two-phase tool detection and execution
initial_response = await ollama_client.generate(message)
if "USE_TOOL:" in initial_response:
    tool_result = await mcp_client.call_tool(...)
    final_response = await ollama_client.generate(message, tool_context)
```

### MCP Workflow Patterns
- **Direct routing**: Client detects "time" or "ping" keywords and bypasses LLM
- **Session management**: All requests use `session_id` for context tracking
- **Tool definitions**: Stored as `ToolDefinition` Pydantic models with JSON schema parameters

## Project-Specific Conventions

### Error Handling
- Always return `ToolCallResponse` objects with `status: "success"|"error"`
- Use structured `result_data` dictionaries, never bare strings
- Log errors but don't crash services - tools should fail gracefully

### Redis Integration  
- Optional dependency - server works without Redis (graceful fallback)
- Use async Redis client: `redis.asyncio as redis`
- Check connection with `await redis_client.ping()` in health endpoints

### CORS Configuration
- Client has CORS middleware for UI ports 5173 and 127.0.0.1:5173
- Add origins to `CORSMiddleware` when adding new frontend ports

### MCP Workflow Visualization
- **Real-time Steps**: UI shows live MCP workflow (User → Client → Tools → LLM → Response)
- **Educational Demo**: Visual architecture explanation with component flow diagrams
- **Interactive Examples**: Clickable examples that populate input and show different MCP paths
- **Workflow Toggle**: Users can show/hide MCP visualization with toggle button

### File Organization
- **Scripts**: `scripts/` contains all bash automation (setup, start, test)
- **Logs**: Auto-generated in `logs/` directory with timestamps  
- **Docs**: Comprehensive guides in `docs/` (architecture, platform setup, testing)
- **Tests**: Separate `tests/` (backend) and `ui/tests/` (frontend) directories

## Enhancement Areas (Marked "COPILOT TASK")

The codebase has four marked enhancement areas in `server.py`:

1. **Enhanced ping parsing** (`_execute_ping()`) - Robust latency extraction across platforms
2. **Advanced Redis caching** (`generate()`) - Session-based context management  
3. **Full LLM integration** (`generate()`) - Complete tool-use reasoning loop
4. **Redis resilience** (startup event) - Connection pooling and retry logic

When working on these, maintain the existing async patterns and error handling conventions.