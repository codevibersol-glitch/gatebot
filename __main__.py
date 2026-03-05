"""
gatebot/__main__.py
Gate.io Trading Bot - Multiple UI Options
"""

import sys

def main():
    if len(sys.argv) > 1:
        if sys.argv[1] == "auth":
            from gatebot.auth import main as auth_main
            auth_main()
            return
        elif sys.argv[1] == "terminal":
            # Terminal mode (htop-style)
            from gatebot.ui.terminal_real import main as terminal_main
            terminal_main()
            return
    
    # Default: Matrix-style GUI terminal
    from gatebot.ui.app import TradingApp
    
    app = TradingApp()
    app.root.mainloop()

if __name__ == "__main__":
    main()
