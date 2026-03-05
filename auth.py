#!/usr/bin/env python3
"""
gatebot/auth.py
Standalone authentication script - saves Gate.io credentials
"""

import sys
import getpass
from gatebot.utils.credentials import save_credentials, credentials_exist

def main():
    print("🔐 GATE.IO CREDENTIALS SETUP")
    print("=" * 50)
    
    if credentials_exist():
        response = input("Credentials already exist. Overwrite? (y/n): ")
        if response.lower() != 'y':
            print("Cancelled.")
            sys.exit(0)
    
    print("\n📝 Enter your Gate.io API credentials:")
    print("   Get these from: https://www.gate.io/settings/api_keys\n")
    
    api_key = input("API Key: ").strip()
    api_secret = getpass.getpass("API Secret: ").strip()
    
    if not api_key or not api_secret:
        print("\n❌ Error: API key and secret are required!")
        sys.exit(1)
    
    # Ask for mode
    print("\n📊 Select trading mode:")
    print("   1) LIVE (real money)")
    print("   2) TESTNET (paper trading)")
    
    mode_choice = input("Choice [1/2]: ").strip()
    mode = "testnet" if mode_choice == "2" else "live"
    
    # Ask for product type
    print("\n📈 Select product type:")
    print("   1) SPOT")
    print("   2) FUTURES (USDT)")
    
    product_choice = input("Choice [1/2]: ").strip()
    product_type = "futures_usdt" if product_choice == "2" else "spot"
    
    # Get master password
    print("\n🔒 Set a master password to encrypt credentials:")
    password = getpass.getpass("Master Password: ")
    password_confirm = getpass.getpass("Confirm Password: ")
    
    if password != password_confirm:
        print("\n❌ Error: Passwords don't match!")
        sys.exit(1)
    
    if len(password) < 4:
        print("\n❌ Error: Password must be at least 4 characters!")
        sys.exit(1)
    
    # Save credentials
    try:
        save_credentials(api_key, api_secret, mode, product_type, password)
        print("\n✅ Credentials saved successfully!")
        print(f"   Mode: {mode.upper()}")
        print(f"   Product: {product_type.upper()}")
        print(f"   Location: ~/.gatebot/credentials.enc")
        print("\n🚀 Run './run.sh' to start trading!")
    except Exception as e:
        print(f"\n❌ Error saving credentials: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
