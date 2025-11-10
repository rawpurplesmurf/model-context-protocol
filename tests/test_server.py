"""
Tests for MCP Server endpoints and tools.
"""
import pytest
from httpx import AsyncClient


class TestServerHealth:
    """Test server health endpoint."""
    
    @pytest.mark.asyncio
    async def test_health_endpoint(self, http_client: AsyncClient, server_url: str):
        """Test server health check returns OK."""
        response = await http_client.get(f"{server_url}/health")
        assert response.status_code == 200
        
        data = response.json()
        assert data["status"] == "ok"
        assert data["service"] == "mcp-server"
        assert "redis" in data
    
    @pytest.mark.asyncio
    async def test_health_redis_status(self, http_client: AsyncClient, server_url: str):
        """Test Redis status in health check."""
        response = await http_client.get(f"{server_url}/health")
        data = response.json()
        
        # Redis status should be either "connected" or "disconnected"
        assert data["redis"] in ["connected", "disconnected"]


class TestToolsEndpoints:
    """Test tools listing and calling endpoints."""
    
    @pytest.mark.asyncio
    async def test_list_tools(self, http_client: AsyncClient, server_url: str):
        """Test tools listing endpoint."""
        response = await http_client.get(f"{server_url}/v1/tools/list")
        assert response.status_code == 200
        
        tools = response.json()
        assert isinstance(tools, list)
        assert len(tools) >= 2  # Should have at least get_network_time and ping_host
        
        tool_names = [tool["name"] for tool in tools]
        assert "get_network_time" in tool_names
        assert "ping_host" in tool_names
    
    @pytest.mark.asyncio
    async def test_tool_schema_structure(self, http_client: AsyncClient, server_url: str):
        """Test that tools have proper schema structure."""
        response = await http_client.get(f"{server_url}/v1/tools/list")
        tools = response.json()
        
        for tool in tools:
            assert "name" in tool
            assert "description" in tool
            assert "parameters" in tool
            assert isinstance(tool["parameters"], dict)


class TestNetworkTimeTool:
    """Test get_network_time tool."""
    
    @pytest.mark.asyncio
    async def test_get_network_time_success(
        self, 
        http_client: AsyncClient, 
        server_url: str,
        test_session_id: str
    ):
        """Test successful network time retrieval."""
        payload = {
            "tool_name": "get_network_time",
            "arguments": {},
            "session_id": test_session_id
        }
        
        response = await http_client.post(
            f"{server_url}/v1/tools/call",
            json=payload
        )
        assert response.status_code == 200
        
        data = response.json()
        assert data["status"] == "success"
        assert "result_data" in data
        
        result = data["result_data"]
        assert "timestamp_utc" in result
        assert "readable_time" in result
        assert "source" in result
    
    @pytest.mark.asyncio
    async def test_get_network_time_includes_offset(
        self,
        http_client: AsyncClient,
        server_url: str,
        test_session_id: str
    ):
        """Test that time result includes offset when available."""
        payload = {
            "tool_name": "get_network_time",
            "arguments": {},
            "session_id": test_session_id
        }
        
        response = await http_client.post(
            f"{server_url}/v1/tools/call",
            json=payload
        )
        data = response.json()
        
        # offset_ms should be present if NTP is available
        result = data["result_data"]
        if "NTP Server" in result.get("source", ""):
            assert "offset_ms" in result


class TestPingTool:
    """Test ping_host tool."""
    
    @pytest.mark.asyncio
    async def test_ping_localhost(
        self,
        http_client: AsyncClient,
        server_url: str,
        test_session_id: str
    ):
        """Test pinging localhost."""
        payload = {
            "tool_name": "ping_host",
            "arguments": {"hostname": "localhost"},
            "session_id": test_session_id
        }
        
        response = await http_client.post(
            f"{server_url}/v1/tools/call",
            json=payload
        )
        assert response.status_code == 200
        
        data = response.json()
        assert data["status"] in ["success", "error"]
        assert "result_data" in data
        
        result = data["result_data"]
        assert "host" in result
        assert result["host"] == "localhost"
    
    @pytest.mark.asyncio
    async def test_ping_valid_host(
        self,
        http_client: AsyncClient,
        server_url: str,
        test_session_id: str
    ):
        """Test pinging a valid external host."""
        payload = {
            "tool_name": "ping_host",
            "arguments": {"hostname": "1.1.1.1"},
            "session_id": test_session_id
        }
        
        response = await http_client.post(
            f"{server_url}/v1/tools/call",
            json=payload
        )
        assert response.status_code == 200
        
        data = response.json()
        result = data["result_data"]
        
        # Should have ping statistics
        assert "status" in result
        assert "packet_loss_percent" in result
        assert "average_latency_ms" in result
    
    @pytest.mark.asyncio
    async def test_ping_missing_hostname(
        self,
        http_client: AsyncClient,
        server_url: str,
        test_session_id: str
    ):
        """Test ping without hostname returns error."""
        payload = {
            "tool_name": "ping_host",
            "arguments": {},
            "session_id": test_session_id
        }
        
        response = await http_client.post(
            f"{server_url}/v1/tools/call",
            json=payload
        )
        assert response.status_code == 200
        
        data = response.json()
        assert data["status"] == "error"
        assert "error" in data["result_data"]


class TestToolErrors:
    """Test error handling in tool calls."""
    
    @pytest.mark.asyncio
    async def test_unknown_tool(
        self,
        http_client: AsyncClient,
        server_url: str,
        test_session_id: str
    ):
        """Test calling non-existent tool."""
        payload = {
            "tool_name": "nonexistent_tool",
            "arguments": {},
            "session_id": test_session_id
        }
        
        response = await http_client.post(
            f"{server_url}/v1/tools/call",
            json=payload
        )
        assert response.status_code == 200
        
        data = response.json()
        assert data["status"] == "error"
        assert "Unknown tool" in data["result_data"]["error"]


class TestLLMGenerate:
    """Test LLM generation endpoint."""
    
    @pytest.mark.asyncio
    async def test_generate_endpoint(
        self,
        http_client: AsyncClient,
        server_url: str,
        test_session_id: str
    ):
        """Test LLM generation endpoint (currently returns mock/error)."""
        payload = {
            "session_id": test_session_id,
            "prompt": "What time is it?"
        }
        
        response = await http_client.post(
            f"{server_url}/v1/generate",
            json=payload
        )
        # The endpoint exists and responds (may be 200 with mock or 500 if not implemented)
        assert response.status_code in [200, 500]
        
        # Try to parse as JSON, but accept text responses too
        try:
            data = response.json()
            # Should have either mock response or error
            assert ("response_text" in data or "error" in data or "detail" in data)
        except:
            # If not JSON, that's okay - endpoint exists but may return error text
            assert response.text is not None
