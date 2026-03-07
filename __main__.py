"""
gatebot/__main__.py
Gate.io Trading Bot - Multiple UI Options
"""

import sys
import signal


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

    # Ctrl+C: schedule clean shutdown through tkinter mainloop so
    # all teardown callbacks (stop_bot, save_*, disconnect) run normally.
    def _sigint(sig, frame):
        app.root.after(0, app._on_close)

    signal.signal(signal.SIGINT, _sigint)

    app.root.mainloop()


if __name__ == "__main__":
    main()
