#!/usr/bin/env python3
"""
test_positions_api.py
Test and sample API responses for current positions (DOGE5S and BTC3S).
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gatebot.exchange.wrapper import ExchangeWrapper
from gatebot.utils.credentials import load_credentials
import json

def main():
    print("\n" + "="*70)
    print(" POSITION API RESPONSE TEST")
    print("="*70)
    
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
    
    # Your positions
    positions_to_test = [
        ("DOGE5S/USDT", "DOGE5S"),
        ("BTC3S/USDT", "BTC3S"),
    ]
    
    print("="*70)
    print(" TESTING POSITIONS")
    print("="*70)
    
    for symbol, currency in positions_to_test:
        print(f"\n{'='*70}")
        print(f" {symbol}")
        print(f"{'='*70}")
        
        # 1. Get balance
        print("\n1. EXCHANGE BALANCE:")
        balance = exchange.fetch_balance()
        balance_info = balance.get(currency, {})
        total = float(balance_info.get('total', 0) or 0)
        free = float(balance_info.get('free', 0) or 0)
        used = float(balance_info.get('used', 0) or 0)
        
        print(f"   Total:  {total:.4f} {currency}")
        print(f"   Free:   {free:.4f} {currency}")
        print(f"   Used:   {used:.4f} {currency}")
        
        if total <= 0:
            print(f"   ⚠️  No balance found for {currency}")
            continue
        
        # 2. Get current price
        print("\n2. CURRENT PRICE:")
        ticker = exchange.fetch_ticker(symbol)
        if ticker:
            current_price = float(ticker.get('last', 0))
            change_pct = ticker.get('changePercentage', 0)
            change_sign = "+" if change_pct >= 0 else ""
            print(f"   Price:  ${current_price:.6f}")
            print(f"   24h:    {change_sign}{change_pct:.2f}%")
        else:
            print(f"   ⚠️  Could not fetch price")
            current_price = 0
        
        # 3. Get trade history (for average cost)
        print("\n3. TRADE HISTORY (for average cost):")
        cost_info = exchange.get_average_cost(symbol)
        
        if 'error' in cost_info:
            print(f"   ⚠️  {cost_info['error']}")
            avg_cost = 0
            total_cost = 0
        else:
            avg_cost = cost_info['average_cost']
            total_cost = cost_info['total_cost']
            trade_count = cost_info['trade_count']
            remaining_qty = cost_info['total_qty']
            
            print(f"   Avg Cost:    ${avg_cost:.6f}")
            print(f"   Total Cost:  ${total_cost:.2f}")
            print(f"   Trade Count: {trade_count}")
            print(f"   Remaining:   {remaining_qty:.4f} {currency}")
        
        # 4. Calculate current value and PnL
        print("\n4. CURRENT VALUE & PnL:")
        current_value = total * current_price if current_price > 0 else 0
        pnl_usd = current_value - total_cost if total_cost > 0 else 0
        pnl_pct = (pnl_usd / total_cost * 100) if total_cost > 0 else 0
        pnl_sign = "+" if pnl_usd >= 0 else ""
        pnl_emoji = "🟢" if pnl_usd >= 0 else "🔴"
        
        print(f"   Value:  ${current_value:.2f}")
        print(f"   Cost:   ${total_cost:.2f}")
        print(f"   {pnl_emoji} PnL:   {pnl_sign}${pnl_usd:.2f} ({pnl_sign}{pnl_pct:.2f}%)")
        
        # 5. Verify position
        print("\n5. POSITION VERIFICATION:")
        verification = exchange.verify_spot_position(symbol, total, avg_cost)
        
        if 'error' in verification:
            print(f"   ⚠️  {verification['error']}")
        elif verification.get('matches'):
            print(f"   ✅ Position verified (qty matches)")
        else:
            diff_pct = verification.get('difference_pct', 0)
            print(f"   ⚠️  Qty mismatch: {diff_pct:+.2f}%")
        
        # 6. Sample API response
        print("\n6. RAW API RESPONSE (get_average_cost):")
        print(f"   {json.dumps(cost_info, indent=6)}")
    
    print("\n" + "="*70)
    print(" SUMMARY")
    print("="*70)
    print("\nExpected Telegram Format:")
    print("-"*70)
    
    # Build sample message
    sample_lines = []
    total_value = 0
    total_cost = 0
    total_pnl = 0
    
    for symbol, currency in positions_to_test:
        balance = exchange.fetch_balance()
        total = float(balance.get(currency, {}).get('total', 0) or 0)
        
        if total <= 0:
            continue
        
        ticker = exchange.fetch_ticker(symbol)
        current_price = float(ticker.get('last', 0)) if ticker else 0
        
        cost_info = exchange.get_average_cost(symbol)
        if 'average_cost' in cost_info:
            avg_cost = cost_info['average_cost']
            total_cost_pos = cost_info['total_cost']
        else:
            avg_cost = 0
            total_cost_pos = 0
        
        current_value = total * current_price
        pnl_usd = current_value - total_cost_pos
        pnl_pct = (pnl_usd / total_cost_pos * 100) if total_cost_pos > 0 else 0
        
        pnl_sign = "+" if pnl_usd >= 0 else ""
        pnl_emoji = "🟢" if pnl_usd >= 0 else "🔴"
        
        sample_lines.append(
            f"{pnl_emoji} *{symbol}*\n"
            f"    Qty: {total:.4f} | Avg: ${avg_cost:.6f} | Now: ${current_price:.6f}\n"
            f"    Value: ${current_value:.2f} (Cost: ${total_cost_pos:.2f})\n"
            f"    {pnl_emoji} P&L: {pnl_sign}${pnl_usd:.2f} ({pnl_sign}{pnl_pct:.2f}%)"
        )
        
        total_value += current_value
        total_cost += total_cost_pos
        total_pnl += pnl_usd
    
    total_pnl_pct = (total_pnl / total_cost * 100) if total_cost > 0 else 0
    total_pnl_sign = "+" if total_pnl >= 0 else ""
    total_pnl_emoji = "🟢" if total_pnl >= 0 else "🔴"
    
    print(f"📊 *POSITION SUMMARY ({len(sample_lines)})*")
    print("─" * 40)
    print('\n\n'.join(sample_lines))
    print("─" * 40)
    print(f"💰 *Portfolio Value:* ${total_value:.2f} (Cost: ${total_cost:.2f})")
    print(f"{total_pnl_emoji} *Total P&L:* {total_pnl_sign}${total_pnl:.2f} ({total_pnl_sign}{total_pnl_pct:.2f}%)")
    print(f"⏰ Test completed")
    print("-"*70)
    
    print("\n✅ Test completed! Check data above for accuracy.")
    
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n\n❌ Cancelled.\n")
        sys.exit(0)
    except Exception as e:
        print(f"\n❌ Error: {e}\n")
        import traceback
        traceback.print_exc()
        sys.exit(1)
