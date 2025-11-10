import os
import json
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import httpx
from dotenv import load_dotenv

# Load client-specific environment variables
load_dotenv(".env.client")

# Configuration
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2")
MCP_SERVER_URL = os.getenv("MCP_SERVER_URL", "http://localhost:8000")
CLIENT_PORT = int(os.getenv("CLIENT_PORT", "8001"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

# Setup logging
logging.basicConfig(level=getattr(logging, LOG_LEVEL))
logger = logging.getLogger(__name__)

# Pydantic Models
class ChatRequest(BaseModel):
    message: str = Field(..., description="User's message/question")
    session_id: str = Field(default="default", description="Session identifier")

class ChatResponse(BaseModel):
    response: str = Field(..., description="AI response")
    tools_used: List[str] = Field(default=[], description="List of tools used")
    session_id: str = Field(..., description="Session identifier")
    timestamp: str = Field(..., description="Response timestamp")

class ToolInfo(BaseModel):
    name: str
    description: str
    parameters: Dict[str, Any]

# FastAPI App
app = FastAPI(
    title="MCP Client - Ollama Integration",
    version="1.0.0",
    description="A client that integrates Ollama LLM with MCP server tools"
)

# Add CORS middleware to allow requests from the UI
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],  # Vite dev server
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class MCPClient:
    """Client for interacting with the MCP server."""
    
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip('/')
        
    async def get_available_tools(self) -> List[ToolInfo]:
        """Fetch available tools from MCP server."""
        async with httpx.AsyncClient() as client:
            try:
                response = await client.get(f"{self.base_url}/v1/tools/list")
                response.raise_for_status()
                tools_data = response.json()
                return [ToolInfo(**tool) for tool in tools_data]
            except Exception as e:
                logger.error(f"Failed to fetch tools: {e}")
                return []
    
    async def call_tool(self, tool_name: str, arguments: Dict[str, Any], session_id: str) -> Dict[str, Any]:
        """Execute a tool on the MCP server."""
        async with httpx.AsyncClient() as client:
            try:
                payload = {
                    "tool_name": tool_name,
                    "arguments": arguments,
                    "session_id": session_id
                }
                response = await client.post(f"{self.base_url}/v1/tools/call", json=payload)
                response.raise_for_status()
                return response.json()
            except Exception as e:
                logger.error(f"Failed to call tool {tool_name}: {e}")
                return {"status": "error", "result_data": {"error": str(e)}}

class OllamaClient:
    """Client for interacting with Ollama."""
    
    def __init__(self, base_url: str, model: str):
        self.base_url = base_url.rstrip('/')
        self.model = model
        
    async def generate(self, prompt: str, tools_context: str = "") -> str:
        """Generate response using Ollama."""
        async with httpx.AsyncClient(timeout=60.0) as client:
            try:
                # Construct the full prompt with tools context
                full_prompt = self._build_prompt(prompt, tools_context)
                
                payload = {
                    "model": self.model,
                    "prompt": full_prompt,
                    "stream": False
                }
                
                response = await client.post(f"{self.base_url}/api/generate", json=payload)
                response.raise_for_status()
                result = response.json()
                return result.get("response", "No response generated")
                
            except httpx.TimeoutException:
                return "Request timed out. Please try again."
            except Exception as e:
                logger.error(f"Ollama generation failed: {e}")
                return f"Error generating response: {str(e)}"
    
    def _build_prompt(self, user_message: str, tools_context: str = "") -> str:
        """Build the complete prompt for Ollama."""
        if tools_context:
            # Second call - we have tool results, provide a complete answer
            return f"""Based on the NTP time server results below, provide a helpful answer to the user's question about the current time.

Tool Results:
{tools_context}

User Question: {user_message}

Provide a clear, helpful response using the accurate time from the NTP server."""
        else:
            # First call - determine if we need tools
            return f"""You are an AI assistant with access to network tools. Analyze the user's request and respond appropriately.

User request: "{user_message}"

Instructions:
- If the user asks about the current time, date, or mentions time/NTP, respond with exactly: USE_TOOL:get_network_time:{{}}
- If the user asks to ping a host or test connectivity, respond with exactly: USE_TOOL:ping_host:{{"hostname": "HOSTNAME"}} (replace HOSTNAME)
- Otherwise, provide a helpful response about your capabilities

Your response:"""

class ChatService:
    """Main service that orchestrates LLM and tool interactions."""
    
    def __init__(self):
        self.mcp_client = MCPClient(MCP_SERVER_URL)
        self.ollama_client = OllamaClient(OLLAMA_URL, OLLAMA_MODEL)
        self.available_tools = []
    
    async def initialize(self):
        """Initialize the service by fetching available tools."""
        self.available_tools = await self.mcp_client.get_available_tools()
        logger.info(f"Loaded {len(self.available_tools)} tools from MCP server")
    
    async def process_message(self, message: str, session_id: str) -> ChatResponse:
        """Process a user message and return a response."""
        tools_used = []
        
        # Check for direct tool usage patterns first
        tool_response = await self._check_direct_tool_usage(message, session_id)
        if tool_response:
            return ChatResponse(
                response=tool_response["response"],
                tools_used=tool_response["tools_used"],
                session_id=session_id,
                timestamp=datetime.now().isoformat()
            )
        
        # Otherwise, get response from Ollama
        initial_response = await self.ollama_client.generate(message)
        logger.info(f"Initial LLM response: {initial_response}")
        
        # Check if Ollama wants to use a tool
        if "USE_TOOL:" in initial_response:
            tool_response = await self._handle_tool_usage(initial_response, session_id)
            if tool_response:
                tools_used = tool_response["tools_used"]
                # Generate final response with tool results
                tools_context = f"Tool Results: {json.dumps(tool_response['results'], indent=2)}"
                final_response = await self.ollama_client.generate(message, tools_context)
                return ChatResponse(
                    response=final_response,
                    tools_used=tools_used,
                    session_id=session_id,
                    timestamp=datetime.now().isoformat()
                )
        
        return ChatResponse(
            response=initial_response,
            tools_used=tools_used,
            session_id=session_id,
            timestamp=datetime.now().isoformat()
        )
    
    async def _check_direct_tool_usage(self, message: str, session_id: str) -> Optional[Dict[str, Any]]:
        """Check if the message should directly trigger a tool without LLM processing."""
        logger.info(f"Checking direct tool usage for message: '{message}'")
        
        # Check for time-related questions
        time_keywords = ["time", "date", "current time", "what time", "when is it", "ntp"]
        message_lower = message.lower()
        logger.info(f"Message lowercase: '{message_lower}'")
        
        for keyword in time_keywords:
            if keyword in message_lower:
                logger.info(f"Found time keyword: '{keyword}' - triggering get_network_time tool")
                result = await self.mcp_client.call_tool("get_network_time", {}, session_id)
                if result["status"] == "success":
                    time_data = result["result_data"]
                    response_text = f"The current time according to NTP server ({time_data.get('source', 'unknown source')}) is: {time_data.get('readable_time', 'unknown time')}"
                    return {
                        "response": response_text, 
                        "tools_used": ["get_network_time"]
                    }
        
        # Check for ping/connectivity questions
        ping_keywords = ["ping", "connectivity", "connect", "reach", "test"]
        if any(keyword in message.lower() for keyword in ping_keywords):
            # Try to extract hostname from the message
            words = message.split()
            hostname = "google.com"  # default
            for word in words:
                if "." in word and not word.startswith("http") and len(word) > 3:
                    hostname = word.strip(".,!?")
                    break
            
            result = await self.mcp_client.call_tool("ping_host", {"hostname": hostname}, session_id)
            if result["status"] == "success":
                ping_data = result["result_data"]
                response_text = f"Ping test to {hostname}: {ping_data.get('status', 'unknown status')}. "
                if ping_data.get('packet_loss_percent', 0) == 0:
                    response_text += f"Connection successful with {ping_data.get('average_latency_ms', 'unknown')} ms average latency."
                else:
                    response_text += f"{ping_data.get('packet_loss_percent', 'unknown')}% packet loss detected."
                return {
                    "response": response_text,
                    "tools_used": ["ping_host"]
                }
        
        return None
    
    async def _handle_tool_usage(self, llm_response: str, session_id: str) -> Optional[Dict[str, Any]]:
        """Parse and execute tool usage from LLM response."""
        try:
            # Parse tool usage from response
            # Format: USE_TOOL:tool_name:{"arg1": "value1"}
            if "USE_TOOL:" not in llm_response:
                return None
            
            # Extract the tool call line
            lines = llm_response.split("\n")
            tool_line = None
            for line in lines:
                if "USE_TOOL:" in line:
                    tool_line = line.strip()
                    break
            
            if not tool_line:
                return None
            
            # Parse the tool call
            tool_part = tool_line.split("USE_TOOL:")[1]
            
            # Handle different formats the LLM might use
            if ":" in tool_part:
                parts = tool_part.split(":", 1)
                tool_name = parts[0].strip()
                arguments_str = parts[1].strip()
                
                # Try to parse JSON arguments
                try:
                    arguments = json.loads(arguments_str)
                except json.JSONDecodeError:
                    # If JSON parsing fails, assume empty arguments for tools like get_network_time
                    if arguments_str in ["{}", "{timestamp}"] or not arguments_str:
                        arguments = {}
                    else:
                        # Try to extract hostname from simple format
                        if "hostname" in arguments_str:
                            hostname_match = arguments_str.split('"')
                            if len(hostname_match) >= 2:
                                arguments = {"hostname": hostname_match[1]}
                            else:
                                arguments = {}
                        else:
                            arguments = {}
            else:
                tool_name = tool_part.strip()
                arguments = {}
            
            logger.info(f"Executing tool: {tool_name} with arguments: {arguments}")
            
            # Execute the tool
            result = await self.mcp_client.call_tool(tool_name, arguments, session_id)
            
            return {
                "tools_used": [tool_name],
                "results": {tool_name: result}
            }
            
        except Exception as e:
            logger.error(f"Failed to handle tool usage: {e}")
            return None

# Initialize the chat service
chat_service = ChatService()

@app.on_event("startup")
async def startup_event():
    """Initialize the chat service on startup."""
    await chat_service.initialize()
    logger.info(f"MCP Client started on port {CLIENT_PORT}")

# API Endpoints
@app.get("/health")
async def health_check():
    """Health check endpoint."""
    # Check if we can reach both Ollama and MCP server
    ollama_status = "unknown"
    mcp_status = "unknown"
    
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            # Check Ollama
            try:
                ollama_response = await client.get(f"{OLLAMA_URL}/api/tags")
                ollama_status = "connected" if ollama_response.status_code == 200 else "error"
            except:
                ollama_status = "disconnected"
            
            # Check MCP server
            try:
                mcp_response = await client.get(f"{MCP_SERVER_URL}/health")
                mcp_status = "connected" if mcp_response.status_code == 200 else "error"
            except:
                mcp_status = "disconnected"
    except:
        pass
    
    return {
        "status": "ok",
        "service": "mcp-client",
        "ollama": ollama_status,
        "mcp_server": mcp_status,
        "model": OLLAMA_MODEL
    }

@app.get("/tools")
async def list_tools():
    """List available MCP tools."""
    return [tool.dict() for tool in chat_service.available_tools]

@app.post("/chat", response_model=ChatResponse)
async def chat_endpoint(request: ChatRequest):
    """Main chat endpoint."""
    try:
        response = await chat_service.process_message(request.message, request.session_id)
        return response
    except Exception as e:
        logger.error(f"Chat processing failed: {e}")
        raise HTTPException(status_code=500, detail=f"Chat processing failed: {str(e)}")

class TestToolRequest(BaseModel):
    tool_name: str = Field(..., description="Name of the tool to test")
    arguments: Dict[str, Any] = Field(default={}, description="Tool arguments")

@app.post("/test-tool")
async def test_tool_endpoint(request: TestToolRequest):
    """Direct tool testing endpoint."""
    result = await chat_service.mcp_client.call_tool(request.tool_name, request.arguments, "test-session")
    return result

@app.get("/")
async def root():
    """Root endpoint with basic info."""
    return {
        "service": "MCP Client - Ollama Integration", 
        "version": "1.0.0",
        "ollama_model": OLLAMA_MODEL,
        "mcp_server": MCP_SERVER_URL,
        "endpoints": {
            "chat": "POST /chat",
            "health": "GET /health", 
            "tools": "GET /tools",
            "test-tool": "POST /test-tool"
        }
    }