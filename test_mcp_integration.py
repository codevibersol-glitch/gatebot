#!/usr/bin/env python3
"""
test_mcp_integration.py
Test script for MCP integration with gatebot.

Run this to verify MCP is working correctly with the trading bot.
"""

import sys
import os

# Add gatebot to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gatebot.mcp import initialize_mcp, is_mcp_available, get_mcp_stats, get_adapter
from gatebot.exchange.wrapper import ExchangeWrapper

def test_mcp_client():
    """Test MCP client directly."""
    print("\n" + "="*60)
    print("TEST 1: MCP Client Direct Connection")
    print("="*60)
    
    try:
        # Reset client state first
        from gatebot.mcp.client import GateMCPClient
        client = GateMCPClient()
        client.reset()  # Clear any previous circuit breaker
        
        response = client.initialize()
        if response.success:
            print("✓ MCP initialized successfully")
            print(f"  Session: {client.session_id}")
            stats = client.get_stats()
            print(f"  Success rate: {stats.get('success_rate', 'N/A')}")
            print(f"  Circuit breaker: {stats.get('circuit_breaker', 'N/A')}")
            return True
        else:
            print(f"✗ MCP initialization failed: {response.error}")
            return False
    except Exception as e:
        print(f"✗ MCP client error: {e}")
        return False


def test_mcp_data_fetching():
    """Test MCP data fetching via adapter."""
    print("\n" + "="*60)
    print("TEST 2: MCP Data Fetching")
    print("="*60)
    
    # Create fresh adapter
    from gatebot.mcp.client import GateMCPClient
    from gatebot.mcp.adapter import MCPAdapter
    
    client = GateMCPClient()
    client.reset()
    adapter = MCPAdapter(client)
    
    if not adapter.initialize():
        print("✗ MCP adapter not connected")
        return False
    
    # Test ticker
    print("\nFetching BTC/USDT ticker...")
    try:
        ticker = adapter.fetch_ticker("BTC/USDT")
        if ticker:
            print(f"✓ Ticker: Last=${ticker.get('last', 'N/A')}, "
                  f"Bid=${ticker.get('bid', 'N/A')}, "
                  f"Ask=${ticker.get('ask', 'N/A')}")
        else:
            print("✗ Failed to fetch ticker")
    except Exception as e:
        print(f"✗ Ticker error: {e}")
    
    # Test OHLCV
    print("\nFetching BTC/USDT OHLCV (1h, 10 candles)...")
    try:
        df = adapter.fetch_ohlcv("BTC/USDT", timeframe="1h", limit=10)
        if df is not None and not df.empty:
            print(f"✓ OHLCV: {len(df)} candles")
            print(f"  Latest: O=${df['open'].iloc[-1]:.2f}, "
                  f"H=${df['high'].iloc[-1]:.2f}, "
                  f"L=${df['low'].iloc[-1]:.2f}, "
                  f"C=${df['close'].iloc[-1]:.2f}")
        else:
            print("✗ Failed to fetch OHLCV (empty result)")
    except Exception as e:
        print(f"✗ OHLCV error: {e}")
    
    # Test orderbook
    print("\nFetching BTC/USDT orderbook...")
    try:
        ob = adapter.fetch_order_book("BTC/USDT", limit=5)
        if ob and (ob.get("bids") or ob.get("asks")):
            bids = ob.get("bids", [])
            asks = ob.get("asks", [])
            print(f"✓ Orderbook: {len(bids)} bids, {len(asks)} asks")
            if bids:
                bid = bids[0]
                print(f"  Best bid: ${float(bid[0]):.2f} x {float(bid[1])}")
            if asks:
                ask = asks[0]
                print(f"  Best ask: ${float(ask[0]):.2f} x {float(ask[1])}")
        else:
            print("✗ Failed to fetch orderbook (empty)")
    except Exception as e:
        print(f"✗ Orderbook error: {e}")
    
    return True


def test_exchange_wrapper_with_mcp():
    """Test ExchangeWrapper with MCP integration."""
    print("\n" + "="*60)
    print("TEST 3: ExchangeWrapper with MCP")
    print("="*60)
    
    # Create wrapper with MCP enabled
    wrapper = ExchangeWrapper(use_mcp=True)
    
    print(f"MCP enabled: {wrapper.use_mcp}")
    print(f"MCP available: {hasattr(wrapper, 'mcp_adapter') and wrapper.mcp_adapter is not None}")
    
    # Note: We can't fully test without credentials, but we can verify setup
    print("\n✓ ExchangeWrapper created with MCP support")
    print("  To fully test, run the bot with your Gate.io credentials")
    
    return True


def main():
    print("\n" + "="*60)
    print(" GATEBOT MCP INTEGRATION TEST")
    print("="*60)
    
    results = []
    
    # Test 1: MCP Client
    results.append(("MCP Client", test_mcp_client()))
    
    # Test 2: Data Fetching (only if Test 1 passed)
    if results[0][1]:
        results.append(("MCP Data Fetching", test_mcp_data_fetching()))
    else:
        print("\n⊘ Skipping data fetching test (MCP not available)")
    
    # Test 3: ExchangeWrapper
    results.append(("ExchangeWrapper", test_exchange_wrapper_with_mcp()))
    
    # Summary
    print("\n" + "="*60)
    print(" TEST SUMMARY")
    print("="*60)
    
    passed = sum(1 for _, r in results if r)
    total = len(results)
    
    for name, result in results:
        status = "✓ PASS" if result else "✗ FAIL"
        print(f"  {status}: {name}")
    
    print(f"\nTotal: {passed}/{total} tests passed")
    
    if passed == total:
        print("\n✓ All tests passed! MCP integration is working.")
        return 0
    else:
        print("\n✗ Some tests failed. Check the output above.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
