#!/usr/bin/env python3
"""
test_telegram_summary.py
Test Telegram position summary notifications.
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gatebot import config
from gatebot.utils.notifications import telegram_notify

def test_telegram():
    """Send a test Telegram message."""
    print("\n📱 Testing Telegram Notification")
    print("="*50)
    
    if not config.TELEGRAM_ENABLED:
        print("❌ Telegram is disabled in config")
        return False
    
    # Test message
    test_message = (
        "📈 <b>POSITION SUMMARY (2)</b>\n\n"
        "📊 BTC3L/USDT\n"
        "  Qty: 2.9870 | Entry: $1.9750 | Current: $1.9850\n"
        "  PnL: +$0.03 (+1.01%)\n"
        "  SL: $1.9350 | TP: $2.0500\n\n"
        "📊 DOGE3L/USDT\n"
        "  Qty: 18.8751 | Entry: $0.3573 | Current: $0.3620\n"
        "  PnL: +$0.09 (+1.32%)\n"
        "  SL: $0.3500 | TP: $0.3750\n\n"
        "⚠️ BTC3L/USDT: Qty mismatch (+2.50%)\n\n"
        "💰 <b>Total Value:</b> $12.71\n"
        "📊 <b>Total PnL:</b> +$0.12\n"
        f"⏰ {config.time.strftime('%H:%M:%S')}"
    )
    
    print(f"Sending to chat_id: {config.TELEGRAM_CHAT_ID}")
    print(f"Message preview:\n{test_message[:200]}...")
    
    try:
        success = telegram_notify(
            config.TELEGRAM_BOT_TOKEN,
            config.TELEGRAM_CHAT_ID,
            "🧪 Test Notification",
            test_message
        )
        
        if success:
            print("\n✅ Test message sent successfully!")
            return True
        else:
            print("\n❌ Failed to send message")
            return False
            
    except Exception as e:
        print(f"\n❌ Error: {e}")
        return False

def test_position_verification():
    """Test position verification with exchange."""
    print("\n🔍 Testing Position Verification")
    print("="*50)
    
    from gatebot.exchange.wrapper import ExchangeWrapper
    from gatebot.utils.credentials import load_credentials
    
    # Load credentials
    password = input("Enter master password: ")
    creds = load_credentials(password)
    
    if not creds:
        print("❌ Invalid password or credentials not found")
        return False
    
    # Connect to exchange
    exchange = ExchangeWrapper(use_mcp=False)  # MCP disabled
    connected, msg = exchange.connect(
        creds['api_key'],
        creds['api_secret'],
        testnet=(creds['mode'] == 'testnet'),
        product_type=creds.get('product_type', 'spot')
    )
    
    if not connected:
        print(f"❌ Connection failed: {msg}")
        return False
    
    print(f"✓ Connected to Gate.io [{creds['mode']}, {creds['product_type']}]")
    
    # Test verification for sample positions
    test_positions = [
        ("BTC3L/USDT", 2.987040, 1.9750),
        ("DOGE3L/USDT", 18.875090, 0.3573),
    ]
    
    for symbol, qty, entry in test_positions:
        print(f"\nVerifying {symbol}...")
        result = exchange.verify_spot_position(symbol, qty, entry)
        
        if 'error' in result:
            print(f"  ❌ Error: {result['error']}")
        elif result['matches']:
            print(f"  ✅ Verified: {result['actual_qty']:.4f} @ ${result['current_price']:.4f} = ${result['current_value']:.2f}")
        else:
            print(f"  ⚠️ MISMATCH: Expected {qty}, got {result['actual_qty']:.4f} ({result['difference_pct']:+.2f}%)")
    
    return True

def main():
    print("\n" + "="*50)
    print(" TELEGRAM NOTIFICATION TEST")
    print("="*50)
    
    # Test 1: Basic notification
    test1 = test_telegram()
    
    # Test 2: Position verification (requires password)
    print("\n")
    response = input("Test position verification? (y/n): ")
    test2 = False
    if response.lower() == 'y':
        test2 = test_position_verification()
    
    # Summary
    print("\n" + "="*50)
    print(" TEST SUMMARY")
    print("="*50)
    print(f"Telegram notification: {'✅ PASS' if test1 else '❌ FAIL'}")
    if test2 is not None:
        print(f"Position verification: {'✅ PASS' if test2 else '❌ FAIL'}")
    
    return 0 if test1 else 1

if __name__ == "__main__":
    # Add time module to config for the test
    import time
    config.time = time
    sys.exit(main())
