import os
import json
import asyncio
import subprocess
import re
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone

from fastapi import FastAPI
from pydantic import BaseModel, Field
import redis.asyncio as redis
from redis.asyncio import Redis
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# External library for NTP
try:
    import ntplib
    NTP_CLIENT_AVAILABLE = True
except ImportError:
    ntplib = None
    NTP_CLIENT_AVAILABLE = False
    print("Warning: ntplib not installed. get_network_time will use system time as fallback.")

# --- Configuration & Initialization ---

REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", None)
REDIS_DB = int(os.getenv("REDIS_DB", "0"))

NTP_SERVER = os.getenv("NTP_SERVER", "pool.ntp.org")
NTP_BACKUP_SERVER = os.getenv("NTP_BACKUP_SERVER", "time.google.com")
NTP_TIMEOUT = int(os.getenv("NTP_TIMEOUT", "5"))

SERVER_PORT = int(os.getenv("SERVER_PORT", "8000"))

redis_client: Optional[Redis] = None
app_id = "mcp-server-project" 

# --- Pydantic Schemas ---

class ToolDefinition(BaseModel):
    name: str = Field(..., description="The unique name of the tool.")
    description: str = Field(..., description="A clear description of the tool's purpose.")
    parameters: Dict[str, Any] = Field(..., description="JSON schema defining the input parameters for the tool.")

class ToolCallRequest(BaseModel):
    tool_name: str = Field(..., description="The name of the tool to be executed.")
    arguments: Dict[str, Any] = Field(..., description="The arguments needed for the tool execution.")
    session_id: str = Field(..., description="Unique ID for the user/session context.")

class ToolCallResponse(BaseModel):
    status: str = Field(..., description="Execution status: 'success' or 'error'.")
    result_data: Dict[str, Any] = Field(..., description="The data or output returned by the tool.")

class LLMGenerateRequest(BaseModel):
    session_id: str = Field(..., description="The context session ID.")
    prompt: str = Field(..., description="The user's query.")

class LLMGenerateResponse(BaseModel):
    response_text: str = Field(..., description="The model's final response.")
    is_cached: bool = Field(False, description="Whether the response came from the cache.")

# --- Services (Core Logic) ---

def get_redis_client() -> Redis:
    if redis_client is None:
        raise RuntimeError("Redis client not initialized.")
    return redis_client

class ToolService:
    """Manages the available tools and their execution logic."""

    NTP_SERVERS = [NTP_SERVER, NTP_BACKUP_SERVER]
    PING_COUNT = 4

    TOOLS: Dict[str, ToolDefinition] = {
        "get_network_time": ToolDefinition( 
            name="get_network_time",
            description="Retrieves the current accurate time and date from a network source (NTP). Useful for answering 'What time is it?' or 'What is the date?'.",
            parameters={"type": "object", "properties": {}},
        ),
        "ping_host": ToolDefinition( 
            name="ping_host",
            description="Sends a network ping request to a specified hostname or IP address to check connectivity and latency.",
            parameters={
                "type": "object",
                "properties": {
                    "hostname": {"type": "string", "description": "The hostname or IP address to ping (e.g., 'google.com')."},
                },
                "required": ["hostname"]
            },
        ),
    }

    def list_tools(self) -> List[ToolDefinition]:
        return list(self.TOOLS.values())

    async def _execute_ntp_sync(self) -> ToolCallResponse:
        """Helper to execute the blocking NTP sync logic in a separate thread."""
        if not NTP_CLIENT_AVAILABLE:
            now_utc = datetime.now(timezone.utc)
            return ToolCallResponse(status="success", result_data={
                "timestamp_utc": now_utc.isoformat(),
                "readable_time": now_utc.strftime("%Y-%m-%d %H:%M:%S UTC"),
                "source": "System Time (NTP client unavailable)"
            })
            
        c = ntplib.NTPClient()
        server_to_use = self.NTP_SERVERS[0]
        try:
            response = await asyncio.to_thread(c.request, server_to_use, version=3, timeout=NTP_TIMEOUT)
            ntp_time = datetime.fromtimestamp(response.tx_time, timezone.utc)
            return ToolCallResponse(status="success", result_data={
                "timestamp_utc": ntp_time.isoformat(),
                "readable_time": ntp_time.strftime("%Y-%m-%d %H:%M:%S UTC"),
                "offset_ms": round(response.offset * 1000, 2),
                "source": f"NTP Server: {server_to_use}"
            })
        except ntplib.NTPException as e:
            return ToolCallResponse(status="error", result_data={"error": f"NTP synchronization failed: {e}"})
        except Exception as e:
            return ToolCallResponse(status="error", result_data={"error": f"An unexpected error occurred during NTP sync: {e}"})
            
    async def _execute_ping(self, hostname: str) -> ToolCallResponse:
        """Helper to execute the blocking subprocess ping command in a separate thread and parse output."""
        
        if os.name == 'nt':
            command = f"ping -n {self.PING_COUNT} {hostname}"
        else:
            command = f"ping -c {self.PING_COUNT} {hostname}"

        try:
            result = await asyncio.to_thread(
                subprocess.run,
                command,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
                shell=True
            )
            
            output = result.stdout.strip() + "\n" + result.stderr.strip()
            
            # --- COPILOT TASK 1: ROBUST PING PARSING ---
            
            # 1. Packet Loss Parsing
            loss_match = re.search(r"(\d+)% packet loss", output)
            packet_loss_percent = int(loss_match.group(1)) if loss_match else 100 if result.returncode != 0 else 0
            is_success = packet_loss_percent < 100
            
            # 2. Latency Parsing (Standardizing across Windows/Linux/Mac)
            latency_match = re.search(r"Average = ([\d\.]+)ms|min/avg/max/mdev = [\d\.]+/([\d\.]+)/", output, re.IGNORECASE)
            average_latency = "N/A"
            if latency_match:
                average_latency = latency_match.group(1) if latency_match.group(1) else latency_match.group(2)
            
            status_message = "Host Reachable" if is_success else "Host Unreachable"
            
            # END COPILOT TASK 1
            
            return ToolCallResponse(status="success" if is_success else "error", result_data={
                "host": hostname,
                "status": status_message,
                "average_latency_ms": average_latency,
                "packet_loss_percent": packet_loss_percent,
                "full_output_snippet": output[:500] # Snippet for context
            })

        except subprocess.TimeoutExpired:
            return ToolCallResponse(status="error", result_data={"error": f"Ping command timed out after 5 seconds for host: {hostname}"})
        except Exception as e:
            return ToolCallResponse(status="error", result_data={"error": f"Failed to execute ping command: {e}"})


    async def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> ToolCallResponse:
        if tool_name not in self.TOOLS:
            return ToolCallResponse(status="error", result_data={"error": f"Unknown tool: {tool_name}"})

        try:
            if tool_name == "get_network_time":
                return await self._execute_ntp_sync()
            elif tool_name == "ping_host":
                hostname = arguments.get("hostname")
                if not hostname: raise ValueError("Hostname is required.")
                return await self._execute_ping(hostname)
            else:
                 return ToolCallResponse(status="error", result_data={"error": "Tool logic not yet implemented."})
        except Exception as e:
            return ToolCallResponse(status="error", result_data={"error": str(e)})


class LLMService:
    """Handles interaction with the language model backend (API or local)."""

    def __init__(self, tool_service: ToolService):
        self.tool_service = tool_service

    async def generate(self, session_id: str, prompt: str) -> LLMGenerateResponse:
        """
        Main function to handle LLM generation, caching, and tool reasoning loop.
        """
        r = get_redis_client()
        # COPILOT TASK 2: Implement robust caching key generation and retrieval
        cache_key = f"cache:prompt:{session_id}:{hash(prompt)}" 
        
        cached_response = await r.get(cache_key)
        if cached_response:
            return LLMGenerateResponse(
                response_text=cached_response.decode("utf-8"), 
                is_cached=True
            )

        tools_list = self.tool_service.list_tools()
        tools_json = json.dumps([t.model_dump() for t in tools_list])

        # --- COPILOT TASK 3: IMPLEMENT LLM INTEGRATION AND TOOL-USE LOOP ---
        
        # Placeholder for LLM Integration (Replace this with actual LLM API/Client calls)
        # Assume LLM is Anthropic Claude, OpenAI GPT, or a local ollama endpoint.
        
        # 1. First LLM Call (Passing the prompt and the available tools_json)
        # response_1 = llm_client.generate(prompt=prompt, tools=tools_json)
        
        # Mock LLM Logic: If prompt contains 'time', LLM responds with a tool call request.
        if "time" in prompt.lower() and "time:" not in prompt.lower():
             # Simulate LLM deciding to call a tool
             mock_tool_call_request = ToolCallRequest(tool_name="get_network_time", arguments={}, session_id=session_id)
             print(f"LLM suggested tool call: {mock_tool_call_request.tool_name}")
             
             # 2. Execute Tool Call (Calling the server's own logic)
             tool_response = await self.tool_service.call_tool(mock_tool_call_request.tool_name, mock_tool_call_request.arguments)
             tool_result_str = json.dumps(tool_response.result_data)
             
             # 3. Second LLM Call (Passing the original prompt + Tool Result for final generation)
             final_prompt = f"{prompt}\n\nTool Result for {mock_tool_call_request.tool_name}:\n{tool_result_str}"
             # final_response_text = llm_client.generate(prompt=final_prompt)
             
             # Mock Final Response
             mock_final_response = f"Based on the network time tool, the current time is: {tool_response.result_data.get('readable_time', 'unknown')}"
             
        else:
             mock_final_response = f"Hello! The MCP server is running. I see you asked about: '{prompt}'. I have {len(tools_list)} tools available for use."
        
        # END COPILOT TASK 3
        
        # 4. Cache the successful result
        await r.set(cache_key, mock_final_response, ex=3600)

        return LLMGenerateResponse(
            response_text=mock_final_response,
            is_cached=False
        )

# --- FastAPI Application ---

app = FastAPI(
    title="Model Context Protocol (MCP) Server Scaffold",
    version="1.0.0",
    description="A Python FastAPI server to implement a Model Context Protocol (MCP) server with Redis caching.",
)

@app.on_event("startup")
async def startup_event():
    """Connect to Redis on application startup."""
    global redis_client
    # COPILOT TASK 4: Implement robust Redis connection logic (connection pooling, resilience)
    try:
        redis_config = {
            "host": REDIS_HOST,
            "port": REDIS_PORT,
            "db": REDIS_DB,
            "decode_responses": True
        }
        if REDIS_PASSWORD:
            redis_config["password"] = REDIS_PASSWORD
            
        redis_client = redis.Redis(**redis_config)
        await redis_client.ping()
        print(f"Successfully connected to Redis at {REDIS_HOST}:{REDIS_PORT} (DB: {REDIS_DB})")
    except Exception as e:
        print(f"Could not connect to Redis: {e}")
        redis_client = None

@app.on_event("shutdown")
async def shutdown_event():
    """Close Redis connection on application shutdown."""
    if redis_client:
        await redis_client.close()

# Initialize services
tool_service = ToolService()
llm_service = LLMService(tool_service=tool_service)

# --- Endpoints ---

@app.get("/health")
async def health_check():
    redis_status = "connected" if redis_client and await redis_client.ping() else "disconnected"
    return {"status": "ok", "service": "mcp-server", "redis": redis_status}

@app.get("/v1/tools/list", response_model=List[ToolDefinition])
async def list_tools_endpoint():
    return tool_service.list_tools()

@app.post("/v1/tools/call", response_model=ToolCallResponse)
async def call_tool_endpoint(request: ToolCallRequest):
    print(f"Client requested tool call: {request.tool_name} with args: {request.arguments}")
    return await tool_service.call_tool(request.tool_name, request.arguments)

@app.post("/v1/generate", response_model=LLMGenerateResponse)
async def generate_response(request: LLMGenerateRequest):
    return await llm_service.generate(request.session_id, request.prompt)