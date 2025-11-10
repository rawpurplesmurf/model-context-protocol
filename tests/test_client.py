"""
Tests for MCP Client endpoints and functionality.
"""
import pytest
from httpx import AsyncClient


class TestClientHealth:
    """Test client health endpoint."""
    
    @pytest.mark.asyncio
    async def test_health_endpoint(self, http_client: AsyncClient, client_url: str):
        """Test client health check returns OK."""
        response = await http_client.get(f"{client_url}/health")
        assert response.status_code == 200
        
        data = response.json()
        assert data["status"] == "ok"
        assert data["service"] == "mcp-client"
        assert "ollama" in data
        assert "mcp_server" in data
        assert "model" in data
    
    @pytest.mark.asyncio
    async def test_health_includes_model_info(
        self, 
        http_client: AsyncClient, 
        client_url: str
    ):
        """Test health check includes Ollama model information."""
        response = await http_client.get(f"{client_url}/health")
        data = response.json()
        
        assert isinstance(data["model"], str)
        assert len(data["model"]) > 0


class TestClientTools:
    """Test client tools endpoint."""
    
    @pytest.mark.asyncio
    async def test_tools_endpoint(self, http_client: AsyncClient, client_url: str):
        """Test tools listing from client."""
        response = await http_client.get(f"{client_url}/tools")
        assert response.status_code == 200
        
        tools = response.json()
        assert isinstance(tools, list)
        assert len(tools) >= 2
    
    @pytest.mark.asyncio
    async def test_tools_have_required_fields(
        self,
        http_client: AsyncClient,
        client_url: str
    ):
        """Test that tools have all required fields."""
        response = await http_client.get(f"{client_url}/tools")
        tools = response.json()
        
        for tool in tools:
            assert "name" in tool
            assert "description" in tool
            assert "parameters" in tool


class TestDirectToolTesting:
    """Test direct tool testing endpoint."""
    
    @pytest.mark.asyncio
    async def test_test_tool_get_network_time(
        self,
        http_client: AsyncClient,
        client_url: str
    ):
        """Test direct tool call for network time."""
        payload = {
            "tool_name": "get_network_time",
            "arguments": {}
        }
        
        response = await http_client.post(
            f"{client_url}/test-tool",
            json=payload
        )
        assert response.status_code == 200
        
        data = response.json()
        assert "status" in data
        assert "result_data" in data
    
    @pytest.mark.asyncio
    async def test_test_tool_ping(
        self,
        http_client: AsyncClient,
        client_url: str
    ):
        """Test direct tool call for ping."""
        payload = {
            "tool_name": "ping_host",
            "arguments": {"hostname": "localhost"}
        }
        
        response = await http_client.post(
            f"{client_url}/test-tool",
            json=payload
        )
        assert response.status_code == 200
        
        data = response.json()
        assert "status" in data
        assert "result_data" in data


class TestChatEndpoint:
    """Test chat endpoint functionality."""
    
    @pytest.mark.asyncio
    async def test_chat_time_query(
        self,
        http_client: AsyncClient,
        client_url: str,
        test_session_id: str
    ):
        """Test chat with time-related query."""
        payload = {
            "message": "What time is it?",
            "session_id": test_session_id
        }
        
        response = await http_client.post(
            f"{client_url}/chat",
            json=payload,
            timeout=60.0  # Ollama can be slow
        )
        assert response.status_code == 200
        
        data = response.json()
        assert "response" in data
        assert "tools_used" in data
        assert "session_id" in data
        assert "timestamp" in data
        
        # Time query should use get_network_time tool
        assert "get_network_time" in data["tools_used"]
    
    @pytest.mark.asyncio
    async def test_chat_ping_query(
        self,
        http_client: AsyncClient,
        client_url: str,
        test_session_id: str
    ):
        """Test chat with ping-related query."""
        payload = {
            "message": "Can you ping localhost?",
            "session_id": test_session_id
        }
        
        response = await http_client.post(
            f"{client_url}/chat",
            json=payload,
            timeout=60.0
        )
        assert response.status_code == 200
        
        data = response.json()
        assert "response" in data
        assert "tools_used" in data
        
        # Ping query should use ping_host tool
        assert "ping_host" in data["tools_used"]
    
    @pytest.mark.asyncio
    async def test_chat_general_query(
        self,
        http_client: AsyncClient,
        client_url: str,
        test_session_id: str
    ):
        """Test chat with general conversational query."""
        payload = {
            "message": "Hello, how are you?",
            "session_id": test_session_id
        }
        
        response = await http_client.post(
            f"{client_url}/chat",
            json=payload,
            timeout=60.0
        )
        assert response.status_code == 200
        
        data = response.json()
        assert "response" in data
        assert isinstance(data["response"], str)
        assert len(data["response"]) > 0
    
    @pytest.mark.asyncio
    async def test_chat_session_id_returned(
        self,
        http_client: AsyncClient,
        client_url: str,
        test_session_id: str
    ):
        """Test that chat returns the same session ID."""
        payload = {
            "message": "test message",
            "session_id": test_session_id
        }
        
        response = await http_client.post(
            f"{client_url}/chat",
            json=payload,
            timeout=60.0
        )
        data = response.json()
        
        assert data["session_id"] == test_session_id


class TestChatInputValidation:
    """Test chat endpoint input validation."""
    
    @pytest.mark.asyncio
    async def test_chat_empty_message(
        self,
        http_client: AsyncClient,
        client_url: str
    ):
        """Test chat with empty message."""
        payload = {
            "message": "",
            "session_id": "test"
        }
        
        response = await http_client.post(
            f"{client_url}/chat",
            json=payload,
            timeout=60.0
        )
        
        # Should either reject or handle gracefully
        assert response.status_code in [200, 422]


class TestRootEndpoint:
    """Test root endpoint."""
    
    @pytest.mark.asyncio
    async def test_root_endpoint(self, http_client: AsyncClient, client_url: str):
        """Test root endpoint returns service information."""
        response = await http_client.get(f"{client_url}/")
        assert response.status_code == 200
        
        data = response.json()
        assert "service" in data
        assert "version" in data
        assert "endpoints" in data
        
        # Check that main endpoints are listed
        endpoints = data["endpoints"]
        assert "chat" in endpoints
        assert "health" in endpoints
        assert "tools" in endpoints
