"""
gatebot/ui/terminal_app.py
Thin launcher — starts the retro tkinter trading app.
"""

import logging

logger = logging.getLogger("gatebot.terminal")


def main() -> None:
    """Entry point: launch the retro terminal GUI."""
    try:
        from gatebot.ui.app import TradingApp
        app = TradingApp()
        app.root.mainloop()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        raise


if __name__ == "__main__":
    main()
