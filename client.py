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

# Debug storage for educational purposes (brown bag demo)
debug_interactions = {
    "last_chat_flow": [],
    "tool_calls": [],
    "ollama_calls": []
}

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
        start_time = datetime.now()
        async with httpx.AsyncClient() as client:
            try:
                payload = {
                    "tool_name": tool_name,
                    "arguments": arguments,
                    "session_id": session_id
                }
                
                # Log the actual request being made
                logger.info(f"MCP Server Call: POST {self.base_url}/v1/tools/call - Tool: {tool_name}")
                
                # Capture debug info for educational demo
                debug_call = {
                    "timestamp": start_time.isoformat(),
                    "direction": "CLIENT_TO_SERVER",
                    "method": "POST",
                    "url": f"{self.base_url}/v1/tools/call",
                    "request_payload": payload,
                    "tool_name": tool_name
                }
                
                response = await client.post(f"{self.base_url}/v1/tools/call", json=payload)
                response.raise_for_status()
                result = response.json()
                
                end_time = datetime.now()
                duration = (end_time - start_time).total_seconds()
                
                # Complete debug info
                debug_call.update({
                    "response_payload": result,
                    "status_code": response.status_code,
                    "duration_ms": round(duration * 1000, 2),
                    "response_headers": dict(response.headers)
                })
                
                # Store for debug endpoint
                debug_interactions["tool_calls"].append(debug_call)
                # Keep only last 10 calls
                debug_interactions["tool_calls"] = debug_interactions["tool_calls"][-10:]
                
                # Log the successful result
                logger.info(f"MCP Tool Success: {tool_name} completed in {duration:.3f}s")
                
                return result
            except Exception as e:
                end_time = datetime.now()
                duration = (end_time - start_time).total_seconds()
                logger.error(f"MCP Tool Error: {tool_name} failed after {duration:.3f}s - {e}")
                return {"status": "error", "result_data": {"error": str(e)}}

class OllamaClient:
    """Client for interacting with Ollama."""
    
    def __init__(self, base_url: str, model: str):
        self.base_url = base_url.rstrip('/')
        self.model = model
        
    async def generate(self, prompt: str) -> str:
        """Generate response using Ollama."""
        start_time = datetime.now()
        async with httpx.AsyncClient(timeout=60.0) as client:
            try:
                # Use the prompt directly (no more prompt building here)
                full_prompt = prompt
                
                payload = {
                    "model": self.model,
                    "prompt": full_prompt,
                    "stream": False
                }
                
                # Capture debug info for educational demo - ACTUAL PAYLOADS
                debug_call = {
                    "timestamp": start_time.isoformat(),
                    "direction": "CLIENT_TO_LLM",
                    "method": "POST",
                    "url": f"{self.base_url}/api/generate",
                    "request_payload": payload,  # The ACTUAL payload sent to Ollama
                    "full_prompt": full_prompt  # For educational purposes
                }
                
                response = await client.post(f"{self.base_url}/api/generate", json=payload)
                response.raise_for_status()
                result = response.json()
                
                end_time = datetime.now()
                duration = (end_time - start_time).total_seconds()
                
                # Complete debug info
                debug_call.update({
                    "response_payload": result,
                    "generated_text": result.get("response", ""),
                    "status_code": response.status_code,
                    "duration_ms": round(duration * 1000, 2)
                })
                
                # Store for debug endpoint
                debug_interactions["ollama_calls"].append(debug_call)
                # Keep only last 5 calls
                debug_interactions["ollama_calls"] = debug_interactions["ollama_calls"][-5:]
                
                return result.get("response", "No response generated")
                
            except httpx.TimeoutException:
                return "Request timed out. Please try again."
            except Exception as e:
                logger.error(f"Ollama generation failed: {e}")
                return f"Error generating response: {str(e)}"

class ChatService:
    """Main service that orchestrates LLM and tool interactions."""
    
    def __init__(self):
        self.mcp_client = MCPClient(MCP_SERVER_URL)
        self.ollama_client = OllamaClient(OLLAMA_URL, OLLAMA_MODEL)
        self.available_tools = []
        self.last_tool_calls = []  # Track recent tool calls for debugging
    
    async def initialize(self):
        """Initialize the service by fetching available tools."""
        self.available_tools = await self.mcp_client.get_available_tools()
        logger.info(f"Loaded {len(self.available_tools)} tools from MCP server")

    def _build_tool_schema_prompt(self, user_message: str) -> str:
        """Build prompt with tool schemas for LLM tool selection."""
        tools_schema = json.dumps([
            {
                "name": "get_network_time",
                "description": "Get current time from NTP servers",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": []
                }
            },
            {
                "name": "ping_host", 
                "description": "Test network connectivity to a hostname",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "hostname": {
                            "type": "string",
                            "description": "The hostname or IP address to ping"
                        }
                    },
                    "required": ["hostname"]
                }
            }
        ], indent=2)
        
        return f"""You are an AI assistant with access to network tools. You must analyze the user's request and decide which tools to use.

Available tools:
{tools_schema}

User request: "{user_message}"

Instructions:
1. If you need to use tools, respond with JSON in this exact format:
   {{"action": "use_tools", "tools": [{{"name": "tool_name", "parameters": {{...}}}}]}}

2. If no tools are needed, respond with JSON in this exact format:
   {{"action": "respond", "message": "your response here"}}

Examples:
- For "what time is it?": {{"action": "use_tools", "tools": [{{"name": "get_network_time", "parameters": {{}}}}]}}
- For "ping google.com": {{"action": "use_tools", "tools": [{{"name": "ping_host", "parameters": {{"hostname": "google.com"}}}}]}}
- For "hello": {{"action": "respond", "message": "Hello! I can help with time queries and network diagnostics."}}

Respond with JSON only:"""

    def _build_integration_prompt(self, user_message: str, tool_results: Dict) -> str:
        """Build prompt to integrate tool results into natural response."""
        return f"""Generate a helpful, natural language response based on the tool results below.

User request: "{user_message}"

Tool results: {json.dumps(tool_results, indent=2)}

Provide a clear, conversational response using this data. Do not mention JSON or technical details - just give a helpful answer."""
    
    async def process_message(self, message: str, session_id: str) -> ChatResponse:
        """Process a user message using proper MCP flow."""
        tools_used = []
        
        # Step 1: Send user message + tool schemas to LLM for decision
        tool_schema_prompt = self._build_tool_schema_prompt(message)
        llm_decision = await self.ollama_client.generate(tool_schema_prompt)
        logger.info(f"LLM decision: {llm_decision}")
        
        try:
            # Parse LLM's JSON decision
            decision_data = json.loads(llm_decision.strip())
            
            if decision_data.get("action") == "use_tools":
                # Step 2: Execute tools that LLM requested
                tool_results = {}
                requested_tools = decision_data.get("tools", [])
                
                for tool_request in requested_tools:
                    tool_name = tool_request.get("name")
                    tool_params = tool_request.get("parameters", {})
                    
                    logger.info(f"LLM requested tool: {tool_name} with params: {tool_params}")
                    
                    # Execute the tool via MCP server
                    result = await self.mcp_client.call_tool(tool_name, tool_params, session_id)
                    tool_results[tool_name] = result
                    tools_used.append(tool_name)
                
                # Step 3: Send tool results back to LLM for integration
                integration_prompt = self._build_integration_prompt(message, tool_results)
                final_response = await self.ollama_client.generate(integration_prompt)
                
                return ChatResponse(
                    response=final_response,
                    tools_used=tools_used,
                    session_id=session_id,
                    timestamp=datetime.now().isoformat()
                )
            
            elif decision_data.get("action") == "respond":
                # No tools needed, return direct response
                return ChatResponse(
                    response=decision_data.get("message", "I can help with time queries and network diagnostics."),
                    tools_used=[],
                    session_id=session_id,
                    timestamp=datetime.now().isoformat()
                )
                
        except json.JSONDecodeError:
            logger.warning(f"LLM returned invalid JSON: {llm_decision}")
            # Fallback to treating as direct response
            return ChatResponse(
                response=llm_decision,
                tools_used=[],
                session_id=session_id,
                timestamp=datetime.now().isoformat()
            )
        
        # Fallback response
        return ChatResponse(
            response="I'm here to help with time queries and network diagnostics. What can I do for you?",
            tools_used=[],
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
                
                # Track the tool call
                tool_call_record = {
                    "timestamp": datetime.now().isoformat(),
                    "tool_name": "get_network_time",
                    "arguments": {},
                    "session_id": session_id,
                    "trigger": "direct_keyword_match",
                    "keyword": keyword
                }
                
                result = await self.mcp_client.call_tool("get_network_time", {}, session_id)
                
                # Complete the tool call record
                tool_call_record.update({
                    "result": result,
                    "duration": "<1s",  # Approximate
                    "success": result["status"] == "success"
                })
                
                self.last_tool_calls.append(tool_call_record)
                # Keep only last 10 calls
                self.last_tool_calls = self.last_tool_calls[-10:]
                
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
    """Main chat endpoint with comprehensive debug tracking."""
    chat_flow = {
        "session_id": request.session_id,
        "timestamp": datetime.now().isoformat(),
        "user_message": request.message,
        "steps": []
    }
    
    try:
        response = await chat_service.process_message(request.message, request.session_id)
        
        # Store complete flow for debug endpoint
        chat_flow["response"] = response.dict()
        chat_flow["status"] = "completed"
        debug_interactions["last_chat_flow"] = [chat_flow]
        
        return response
    except Exception as e:
        logger.error(f"Chat processing failed: {e}")
        chat_flow["error"] = str(e)
        chat_flow["status"] = "error"
        debug_interactions["last_chat_flow"] = [chat_flow]
        raise HTTPException(status_code=500, detail=f"Chat processing failed: {str(e)}")

class TestToolRequest(BaseModel):
    tool_name: str = Field(..., description="Name of the tool to test")
    arguments: Dict[str, Any] = Field(default={}, description="Tool arguments")

@app.post("/test-tool")
async def test_tool_endpoint(request: TestToolRequest):
    """Direct tool testing endpoint."""
    result = await chat_service.mcp_client.call_tool(request.tool_name, request.arguments, "test-session")
    return result

@app.get("/debug/last-tool-calls")
async def get_last_tool_calls():
    """Debug endpoint to get recent tool calls with actual data."""
    return {
        "calls": debug_interactions.get("tool_calls", []),
        "count": len(debug_interactions.get("tool_calls", [])),
        "timestamp": datetime.now().isoformat()
    }

@app.get("/debug/mcp-flow")
async def get_mcp_flow():
    """Debug endpoint to get complete MCP interaction flow for educational demos."""
    return {
        "chat_flow": debug_interactions.get("last_chat_flow", []),
        "tool_calls": debug_interactions.get("tool_calls", []),
        "ollama_calls": debug_interactions.get("ollama_calls", []),
        "timestamp": datetime.now().isoformat(),
        "components": {
            "ui": "React UI :5173",
            "client": "MCP Client :8001", 
            "server": "MCP Server :8000",
            "llm": f"Ollama ({OLLAMA_MODEL})",
            "tools": ["get_network_time", "ping_host"]
        }
    }

@app.get("/debug/interactions")
async def get_all_interactions():
    """Comprehensive debug endpoint showing all component interactions."""
    return debug_interactions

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