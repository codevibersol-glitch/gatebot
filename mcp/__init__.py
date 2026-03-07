"""
gatebot/mcp/__init__.py
Gate MCP Module - Direct integration with Gate.io MCP server.

This module provides native MCP client functionality as an alternative
to CCXT for fetching market data from Gate.io.

Usage:
    from gatebot.mcp import initialize_mcp, is_mcp_available, get_mcp_stats
    
    # Initialize
    if initialize_mcp():
        print("MCP connected!")
    
    # Use adapter
    from gatebot.mcp import get_adapter
    adapter = get_adapter()
    df = adapter.fetch_ohlcv("BTC/USDT", timeframe="1h", limit=100)
"""

from gatebot.mcp.client import (
    GateMCPClient,
    MCPResponse,
    get_client,
    initialize_client,
    is_mcp_available,
    get_mcp_stats,
)

from gatebot.mcp.adapter import (
    MCPAdapter,
    get_adapter,
    initialize_adapter,
)


def initialize_mcp() -> bool:
    """Initialize MCP client and adapter."""
    # Reset client state first (in case of previous failures)
    client = get_client()
    client.reset()
    
    client_ok = initialize_client().success
    adapter_ok = initialize_adapter()
    return client_ok and adapter_ok


__all__ = [
    # Client
    "GateMCPClient",
    "MCPResponse",
    "get_client",
    "initialize_client",
    "is_mcp_available",
    "get_mcp_stats",
    # Adapter
    "MCPAdapter",
    "get_adapter",
    "initialize_adapter",
    # Convenience
    "initialize_mcp",
]
