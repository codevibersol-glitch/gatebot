#!/usr/bin/env python3
"""
test_average_cost.py
Fetch actual average cost basis from Gate.io API.
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gatebot.exchange.wrapper import ExchangeWrapper
from gatebot.utils.credentials import load_credentials

def main():
    print("\n" + "="*60)
    print(" GATE.IO AVERAGE COST BASIS CHECK")
    print("="*60)
    
    # Load credentials
    password = input("\nEnter master password: ")
    creds = load_credentials(password)
    
    if not creds:
        print("❌ Invalid password or credentials not found")
        return 1
    
    print(f"\n✓ Credentials loaded: {creds['mode']} / {creds['product_type']}")
    
    # Connect to exchange
    exchange = ExchangeWrapper(use_mcp=False)
    connected, msg = exchange.connect(
        creds['api_key'],
        creds['api_secret'],
        testnet=(creds['mode'] == 'testnet'),
        product_type=creds.get('product_type', 'spot')
    )
    
    if not connected:
        print(f"❌ Connection failed: {msg}")
        return 1
    
    print(f"✓ Connected to Gate.io [{creds['mode']}, {creds['product_type']}]\n")
    
    # Check average cost for your positions
    positions_to_check = [
        ("BTC3L/USDT", "BTC3L"),
        ("DOGE3L/USDT", "DOGE3L"),
    ]
    
    print("="*60)
    print(" YOUR ACTUAL AVERAGE COST BASIS (from API)")
    print("="*60)
    
    for symbol, currency in positions_to_check:
        print(f"\n{symbol}:")
        print("-" * 40)
        
        # Get average cost
        cost_info = exchange.get_average_cost(symbol)
        
        if 'error' in cost_info:
            print(f"  ❌ {cost_info['error']}")
        else:
            print(f"  ✅ Average Cost: ${cost_info['average_cost']:.4f}")
            print(f"  📊 Total Qty: {cost_info['total_qty']:.4f} {currency}")
            print(f"  💰 Total Cost: ${cost_info['total_cost']:.2f} USDT")
            print(f"  📈 Trade Count: {cost_info['trade_count']} buy order(s)")
            
            # Get current price for comparison
            ticker = exchange.fetch_ticker(symbol)
            if ticker:
                current = float(ticker.get('last', 0))
                pnl_pct = (current - cost_info['average_cost']) / cost_info['average_cost'] * 100
                current_value = cost_info['total_qty'] * current
                cost_value = cost_info['total_qty'] * cost_info['average_cost']
                pnl_value = current_value - cost_value
                
                print(f"\n  💹 Current Price: ${current:.4f}")
                print(f"  💵 Current Value: ${current_value:.2f}")
                print(f"  📊 PnL: {pnl_value:+.2f} USDT ({pnl_pct:+.2f}%)")
        
        print()
    
    print("="*60)
    print(" This data will be used when you restart the bot!")
    print("="*60 + "\n")
    
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n\nCancelled.\n")
        sys.exit(0)
    except Exception as e:
        print(f"\n❌ Error: {e}\n")
        import traceback
        traceback.print_exc()
        sys.exit(1)
