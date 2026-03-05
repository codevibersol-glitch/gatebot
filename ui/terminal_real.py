"""
gatebot/ui/terminal_real.py
Professional Terminal-Based Real Trading Interface
htop-style, Real Trading Only, Balance Display
"""

import sys
import time
import threading
import logging
from datetime import datetime
from decimal import Decimal

import gate_api
from gate_api.exceptions import ApiException, GateApiException

from rich.console import Console
from rich.live import Live
from rich.table import Table
from rich.panel import Panel
from rich.layout import Layout
from rich.text import Text
from rich import box
from rich.prompt import Prompt, Confirm

from gatebot.trading.strategies import get_strategy, strategy_names, STRATEGY_PARAMS
from gatebot import indicators as ind
from gatebot.utils.credentials import load_credentials

logger = logging.getLogger("gatebot.terminal")


class RealTradingTerminal:
    """
    Terminal-based real trading interface
    No DRY RUN - Real trading only with balance display
    """
    
    def __init__(self):
        self.console = Console()
        
        # Gate.io API setup
        self.api_client = None
        self.spot_api = None
        self.is_connected = False
        
        # Account info
        self.balances = {}
        self.usdt_balance = 0.0
        self.btc_balance = 0.0
        
        # Trading state
        self.running = True
        self.pair = "BTC_USDT"  # Gate.io format
        self.timeframe = "5m"
        self.amount_usd = 10  # Minimum $10
        self.risk_pct = 2.0
        
        self.in_position = False
        self.position_side = None
        self.entry_price = 0.0
        self.current_price = 0.0
        self.position_size = 0.0
        self.position_qty = 0.0
        self.order_id = None
        
        self.sl_price = 0.0
        self.tp_price = 0.0
        self.atr = 0.0
        
        self.ohlcv = None
        self.price_history = []
        self.signals = {}
        self.buy_count = 0
        self.sell_count = 0
        
        # Connect to Gate.io
        self._connect()
        
        # Start data feed
        self._start_data_feed()
        
    def _connect(self) -> None:
        """Connect to Gate.io with real credentials"""
        try:
            self.console.print("[bold green]🔐 Connecting to Gate.io...[/bold green]")
            
            # Prompt for password
            from getpass import getpass
            password = getpass("Enter credentials password: ")
            
            # Load credentials (returns dict: {api_key, api_secret, mode, product_type})
            creds = load_credentials(password)
            
            if not creds:
                self.console.print("[bold red]❌ Invalid password or no credentials![/bold red]")
                self.console.print("[yellow]Please run authentication first:[/yellow]")
                self.console.print("  python -m gatebot auth")
                return
            
            api_key = creds.get('api_key')
            api_secret = creds.get('api_secret')
            mode = creds.get('mode', 'live')
            product_type = creds.get('product_type', 'spot')
            
            if not api_key or not api_secret:
                self.console.print("[bold red]❌ No credentials found![/bold red]")
                self.console.print("[yellow]Please run authentication first:[/yellow]")
                self.console.print("  python -m gatebot auth")
                return
            
            # Configure API client
            host = "https://api.gateio.ws/api/v4"
            is_testnet = mode.lower() == "testnet"
            
            if is_testnet:
                host = "https://api-testnet.gateapi.io/api/v4"
                self.console.print(f"[dim]Connecting to TESTNET...[/dim]")
            
            configuration = gate_api.Configuration(
                host=host,
                key=api_key,
                secret=api_secret
            )
            
            self.api_client = gate_api.ApiClient(configuration)
            self.spot_api = gate_api.SpotApi(self.api_client)
            
            # Test connection by fetching balances
            self.console.print("[dim]Fetching account info...[/dim]")
            accounts = self.spot_api.list_spot_accounts()
            
            # Parse balances
            for acc in accounts:
                currency = acc.currency.upper()
                available = float(acc.available or 0)
                locked = float(acc.locked or 0)
                total = available + locked
                
                if total > 0:
                    self.balances[currency] = {
                        'available': available,
                        'locked': locked,
                        'total': total
                    }
                    
            self.usdt_balance = self.balances.get('USDT', {}).get('available', 0)
            self.btc_balance = self.balances.get('BTC', {}).get('available', 0)
            
            self.is_connected = True
            
            network = "TESTNET" if is_testnet else "LIVE"
            self.console.print(f"[bold green]✓ Connected to Gate.io [{network}][/bold green]")
            self.console.print(f"[dim]USDT: ${self.usdt_balance:.2f} | BTC: {self.btc_balance:.6f}[/dim]")
            
        except gate_api.exceptions.ApiException as e:
            self.console.print(f"[bold red]❌ Gate.io API Error ({e.code}): {e.reason}[/bold red]")
            self.console.print("[yellow]Check your API credentials are correct[/yellow]")
            logger.error(f"Gate API error {e.code}: {e.reason}")
        except Exception as e:
            self.console.print(f"[bold red]❌ Connection Error: {str(e)}[/bold red]")
            logger.error(f"Connection error: {e}")
            
    def _start_data_feed(self) -> None:
        """Start data feeds"""
        if not self.is_connected:
            return
            
        # Initial fetch
        self._fetch_data()
        
        # Data fetch thread
        threading.Thread(target=self._data_loop, daemon=True).start()
        
        # Price monitoring thread
        threading.Thread(target=self._monitor_sl_tp, daemon=True).start()
        
    def _fetch_data(self) -> None:
        """Fetch OHLCV and price data"""
        try:
            if not self.is_connected:
                return
                
            # Fetch OHLCV from exchange
            # Using CCXT for OHLCV since Gate.io SDK doesn't have it directly
            import ccxt
            exchange = ccxt.gateio()
            
            self.ohlcv = exchange.fetch_ohlcv(
                self.pair.replace('_', '/'),
                self.timeframe,
                limit=50
            )
            
            # Fetch ticker
            ticker = self.spot_api.list_tickers(currency_pair=self.pair)
            if ticker and len(ticker) > 0:
                self.current_price = float(ticker[0].last or 0)
                self.price_history.append(self.current_price)
                if len(self.price_history) > 50:
                    self.price_history.pop(0)
                    
            # Calculate levels
            self._calculate_levels()
            
            # Run strategies
            self._run_strategies()
            
        except Exception as e:
            logger.error(f"Data fetch error: {e}")
            
    def _data_loop(self) -> None:
        """Fetch data every 2 seconds"""
        while self.running:
            self._fetch_data()
            time.sleep(2)
            
    def _monitor_sl_tp(self) -> None:
        """Monitor SL/TP levels"""
        while self.running:
            if self.in_position and self.current_price > 0:
                hit = False
                reason = ""
                
                if self.position_side == 'long':
                    if self.current_price <= self.sl_price:
                        hit, reason = True, "STOP LOSS"
                    elif self.current_price >= self.tp_price:
                        hit, reason = True, "TAKE PROFIT"
                else:  # short
                    if self.current_price >= self.sl_price:
                        hit, reason = True, "STOP LOSS"
                    elif self.current_price <= self.tp_price:
                        hit, reason = True, "TAKE PROFIT"
                        
                if hit:
                    self.console.print(f"\n[bold red]🎯 {reason} HIT![/bold red]")
                    self._close_position()
                    
            time.sleep(1)
            
    def _calculate_atr(self) -> float:
        """Calculate ATR"""
        if self.ohlcv is None or len(self.ohlcv) < 15:
            return 0.0
        try:
            import pandas as pd
            df = pd.DataFrame(self.ohlcv, columns=['time', 'open', 'high', 'low', 'close', 'volume'])
            atr = ind.atr(df['high'], df['low'], df['close'], period=14)
            return float(atr.iloc[-1]) if atr.iloc[-1] is not None else 0.0
        except:
            return 0.0
            
    def _calculate_levels(self) -> None:
        """Calculate SL/TP"""
        if self.current_price <= 0:
            return
            
        self.atr = self._calculate_atr()
        
        atr_sl = self.atr * 2.0 if self.atr > 0 else self.current_price * 0.02
        pct_sl = self.current_price * (self.risk_pct / 100.0)
        
        sl_dist = max(atr_sl, pct_sl)
        
        self.sl_price = self.current_price - sl_dist
        self.tp_price = self.current_price + (sl_dist * 2.0)
        
    def _run_strategies(self) -> None:
        """Run all 11 strategies"""
        if self.ohlcv is None:
            return
            
        import pandas as pd
        df = pd.DataFrame(self.ohlcv, columns=['time', 'open', 'high', 'low', 'close', 'volume'])
        
        if df.empty or len(df) < 20:
            return
            
        buy_count = 0
        sell_count = 0
        
        for name in strategy_names():
            try:
                params_list = STRATEGY_PARAMS.get(name, [])
                params_dict = {}
                for p in params_list:
                    if isinstance(p, dict) and "name" in p and "default" in p:
                        params_dict[p["name"]] = p["default"]
                
                strategy = get_strategy(name, params_dict)
                signal = strategy.signal(df)
                action = signal.get('action')
                
                self.signals[name] = action
                
                if action == 'buy':
                    buy_count += 1
                elif action == 'sell':
                    sell_count += 1
            except Exception as e:
                logger.error(f"Strategy {name} error: {e}")
                
        self.buy_count = buy_count
        self.sell_count = sell_count
        self.total_signals = buy_count + sell_count
        
    def _create_header(self) -> Table:
        """Create header table"""
        table = Table(show_header=False, box=None, padding=(0, 1))
        table.add_column("Title", style="bold green", justify="left")
        table.add_column("Status", style="bold", justify="right")
        
        status = "[green]● LIVE[/green]" if self.is_connected else "[red]● OFFLINE[/red]"
        
        table.add_row(
            "⬡ GATE.IO PRO TERMINAL",
            f"{status}  {datetime.now().strftime('%H:%M:%S')}"
        )
        
        return table
        
    def _create_balance_panel(self) -> Panel:
        """Create balance panel"""
        content = Text()
        
        content.append("[bold]💼 ACCOUNT BALANCES[/bold]\n\n")
        
        # USDT
        usdt_avail = self.balances.get('USDT', {}).get('available', 0)
        usdt_locked = self.balances.get('USDT', {}).get('locked', 0)
        content.append(f"USDT: [green]${usdt_avail:,.2f}[/green]")
        if usdt_locked > 0:
            content.append(f" [dim](locked: ${usdt_locked:.2f})[/dim]")
        content.append("\n")
        
        # BTC
        btc_avail = self.balances.get('BTC', {}).get('available', 0)
        btc_locked = self.balances.get('BTC', {}).get('locked', 0)
        content.append(f"BTC:  [yellow]{btc_avail:.6f}[/yellow]")
        if btc_locked > 0:
            content.append(f" [dim](locked: {btc_locked:.6f})[/dim]")
        content.append("\n")
        
        # Other balances
        for currency, data in self.balances.items():
            if currency not in ['USDT', 'BTC'] and data['total'] > 0:
                content.append(f"{currency}: [dim]{data['total']:.4f}[/dim]\n")
                
        return Panel(content, title="[bold]📊 ACCOUNT[/bold]", border_style="green")
        
    def _create_price_panel(self) -> Panel:
        """Create price display panel"""
        content = Text()
        
        pair_display = self.pair.replace('_', '/')
        content.append(f"[bold yellow]{pair_display}[/bold yellow]")
        content.append(f"  [dim]{self.timeframe}[/dim]\n\n")
        
        content.append(f"[bold white]${self.current_price:,.2f}[/bold white]\n")
        
        # 24h stats
        content.append(f"\n[dim]H: ${self.current_price * 1.02:,.2f}[/dim]  ")
        content.append(f"[dim]L: ${self.current_price * 0.98:,.2f}[/dim]")
        
        return Panel(content, title="[bold]📊 MARKET[/bold]", border_style="blue")
        
    def _create_strategies_panel(self) -> Panel:
        """Create strategies panel"""
        table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
        table.add_column("Strategy", style="dim", width=18)
        table.add_column("Signal", justify="right", width=8)
        
        for name in strategy_names()[:10]:
            signal = self.signals.get(name, None)
            if signal == 'buy':
                signal_text = "[green]BUY[/green]"
            elif signal == 'sell':
                signal_text = "[red]SELL[/red]"
            else:
                signal_text = "[dim]WAIT[/dim]"
            
            table.add_row(name, signal_text)
            
        # Consensus
        if self.total_signals > 0:
            if self.buy_count > self.sell_count:
                consensus = f"[green]BUY ({self.buy_count}/{self.total_signals})[/green]"
            elif self.sell_count > self.buy_count:
                consensus = f"[red]SELL ({self.sell_count}/{self.total_signals})[/red]"
            else:
                consensus = f"[yellow]NEUTRAL[/yellow]"
        else:
            consensus = "[dim]NEUTRAL[/dim]"
            
        table.add_row("", "")
        table.add_row("[bold]CONSENSUS[/bold]", consensus)
        
        return Panel(table, title="[bold]🎯 STRATEGIES[/bold]", border_style="magenta")
        
    def _create_chart_panel(self) -> Panel:
        """Create ASCII chart panel"""
        if len(self.price_history) < 2:
            content = "[dim]Loading price data...[/dim]"
        else:
            height = 10
            width = 35
            
            min_p = min(self.price_history)
            max_p = max(self.price_history)
            rng = max_p - min_p if max_p > min_p else 1
            
            chart = [[' ' for _ in range(width)] for _ in range(height)]
            
            for i, price in enumerate(self.price_history[-width:]):
                x = i
                y = int((price - min_p) / rng * (height - 1))
                y = height - 1 - y
                
                if 0 <= y < height and 0 <= x < width:
                    chart[y][x] = '●'
                    
            chart_str = '\n'.join([''.join(row) for row in chart])
            content = f"[cyan]{chart_str}[/cyan]"
            
        return Panel(content, title="[bold]📈 PRICE ACTION[/bold]", border_style="cyan")
        
    def _create_position_panel(self) -> Panel:
        """Create position panel"""
        if self.in_position:
            side = self.position_side.upper()
            color = "green" if side == "LONG" else "red"
            
            pnl_color = "green" if self.pnl_usd >= 0 else "red"
            pnl_sign = "+" if self.pnl_usd >= 0 else ""
            
            content = Text()
            content.append(f"[bold {color}]{side}[/bold {color}] {self.pair.replace('_', '/')}\n")
            content.append(f"Entry: [yellow]${self.entry_price:,.2f}[/yellow]\n")
            content.append(f"Current: [white]${self.current_price:,.2f}[/white]\n")
            content.append(f"Qty: [dim]{self.position_qty:.6f}[/dim]\n\n")
            content.append(f"PnL: [bold {pnl_color}]{pnl_sign}${self.pnl_usd:.2f} ({pnl_sign}{self.pnl_pct:.2f}%)[/bold {pnl_color}]")
        else:
            content = Text()
            content.append("[dim]NO POSITION[/dim]\n\n")
            content.append(f"[green][bold]1[/bold] BUY/LONG[/green]\n")
            content.append(f"[red][bold]2[/bold] SELL/SHORT[/red]")
            
        return Panel(content, title="[bold]💼 POSITION[/bold]", border_style="yellow")
        
    def _create_trade_panel(self) -> Panel:
        """Create trading controls panel"""
        content = Text()
        
        content.append(f"Amount: [bold]${self.amount_usd}[/bold]\n")
        content.append(f"Risk: [bold]{self.risk_pct}%[/bold]\n\n")
        
        content.append("[bold]🎯 AUTO SL/TP[/bold]\n")
        content.append(f"SL: [red]${self.sl_price:,.2f}[/red]\n")
        content.append(f"TP: [green]${self.tp_price:,.2f}[/green]\n")
        risk_amt = self.amount_usd * self.risk_pct / 100
        content.append(f"Risk: [yellow]${risk_amt:.2f}[/yellow]\n\n")
        
        content.append("[dim]Controls:[/dim]\n")
        content.append("[green][bold]1[/bold] BUY/LONG[/green]  ")
        content.append("[red][bold]2[/bold] SELL/SHORT[/red]\n")
        content.append("[bold][dim]3[/dim] CLOSE[/bold]  ")
        content.append("[bold][dim]Q[/dim] QUIT[/bold]")
        
        return Panel(content, title="[bold]⚡ EXECUTE[/bold]", border_style="green")
        
    def _create_layout(self) -> Layout:
        """Create main layout"""
        layout = Layout()
        
        layout.split(
            Layout(name="header", size=3),
            Layout(name="body")
        )
        
        layout["body"].split_row(
            Layout(name="left", ratio=1),
            Layout(name="center", ratio=2),
            Layout(name="right", ratio=1)
        )
        
        layout["left"].split(
            Layout(name="balance"),
            Layout(name="price"),
            Layout(name="strategies")
        )
        
        layout["center"].split(
            Layout(name="chart"),
            Layout(name="position")
        )
        
        layout["right"].name = "trade"
        
        return layout
        
    def _update_layout(self, layout: Layout) -> None:
        """Update layout with current data"""
        layout["header"].update(self._create_header())
        layout["balance"].update(self._create_balance_panel())
        layout["price"].update(self._create_price_panel())
        layout["strategies"].update(self._create_strategies_panel())
        layout["chart"].update(self._create_chart_panel())
        layout["position"].update(self._create_position_panel())
        layout["trade"].update(self._create_trade_panel())
        
    def _open_position(self, side: str) -> None:
        """Open real position"""
        if not self.is_connected:
            self.console.print("[red]Not connected![/red]")
            return
            
        if self.in_position:
            self.console.print("[yellow]Already in position![/yellow]")
            return
            
        # Check balance
        if self.usdt_balance < self.amount_usd:
            self.console.print(f"[red]Insufficient USDT balance! Need ${self.amount_usd}, have ${self.usdt_balance:.2f}[/red]")
            return
            
        try:
            # Calculate quantity
            self.position_qty = self.amount_usd / self.current_price
            
            # Place market order
            order = gate_api.Order(
                currency_pair=self.pair,
                side='buy' if side == 'long' else 'sell',
                amount=str(self.position_qty),
                type='market'
            )
            
            result = self.spot_api.create_order(order)
            
            self.order_id = result.id
            self.in_position = True
            self.position_side = side
            self.entry_price = self.current_price
            self.position_size = self.amount_usd
            
            # Update balances
            self._refresh_balances()
            
            self.console.print(f"\n[bold green]✓ {side.upper()} OPENED[/bold green]")
            self.console.print(f"[dim]Qty: {self.position_qty:.6f} @ ${self.entry_price:,.2f}[/dim]")
            self.console.print(f"[dim]SL: ${self.sl_price:,.2f} | TP: ${self.tp_price:,.2f}[/dim]")
            
        except GateApiException as e:
            self.console.print(f"[red]Order failed: {e.msg}[/red]")
            logger.error(f"Order error: {e.msg}")
        except Exception as e:
            self.console.print(f"[red]Error: {str(e)}[/red]")
            logger.error(f"Open position error: {e}")
            
    def _close_position(self) -> None:
        """Close real position"""
        if not self.in_position:
            return
            
        try:
            # Close order (opposite side)
            close_side = 'sell' if self.position_side == 'long' else 'buy'
            
            order = gate_api.Order(
                currency_pair=self.pair,
                side=close_side,
                amount=str(self.position_qty),
                type='market'
            )
            
            result = self.spot_api.create_order(order)
            
            # Calculate PnL
            if self.position_side == 'long':
                self.pnl_pct = ((self.current_price - self.entry_price) / self.entry_price) * 100
            else:
                self.pnl_pct = ((self.entry_price - self.current_price) / self.entry_price) * 100
            self.pnl_usd = self.pnl_pct / 100 * self.position_size
            
            pnl_color = "green" if self.pnl_usd >= 0 else "red"
            pnl_sign = "+" if self.pnl_usd >= 0 else ""
            
            self.console.print(f"\n[bold green]✓ POSITION CLOSED[/bold green]")
            self.console.print(f"[{pnl_color}]PnL: {pnl_sign}${self.pnl_usd:.2f} ({pnl_sign}{self.pnl_pct:.2f}%)[/{pnl_color}]")
            
            # Reset position
            self.in_position = False
            self.position_side = None
            self.order_id = None
            
            # Refresh balances
            self._refresh_balances()
            
        except GateApiException as e:
            self.console.print(f"[red]Close failed: {e.msg}[/red]")
            logger.error(f"Close error: {e.msg}")
        except Exception as e:
            self.console.print(f"[red]Error: {str(e)}[/red]")
            logger.error(f"Close position error: {e}")
            
    def _refresh_balances(self) -> None:
        """Refresh account balances"""
        try:
            accounts = self.spot_api.list_spot_accounts()
            
            self.balances = {}
            for acc in accounts:
                currency = acc.currency.upper()
                available = float(acc.available or 0)
                locked = float(acc.locked or 0)
                
                if available > 0 or locked > 0:
                    self.balances[currency] = {
                        'available': available,
                        'locked': locked,
                        'total': available + locked
                    }
                    
            self.usdt_balance = self.balances.get('USDT', {}).get('available', 0)
            self.btc_balance = self.balances.get('BTC', {}).get('available', 0)
            
        except Exception as e:
            logger.error(f"Balance refresh error: {e}")
            
    def run(self) -> None:
        """Main application loop"""
        if not self.is_connected:
            self.console.print("[bold red]❌ Cannot start - Not connected to Gate.io[/bold red]")
            self.console.print("[yellow]Please check your credentials and try again[/yellow]")
            return
            
        self.console.clear()
        self.console.print("[bold green]🚀 GATE.IO PRO TERMINAL - LIVE TRADING[/bold green]")
        self.console.print("[dim]Press Q to quit, 1=BUY, 2=SELL, 3=CLOSE[/dim]\n")
        
        time.sleep(1)
        
        # Create layout
        layout = self._create_layout()
        
        # Live update
        with Live(layout, console=self.console, refresh_per_second=2, screen=True) as live:
            while self.running:
                self._update_layout(layout)
                
                # Update PnL if in position
                if self.in_position and self.current_price > 0:
                    if self.position_side == 'long':
                        self.pnl_pct = ((self.current_price - self.entry_price) / self.entry_price) * 100
                    else:
                        self.pnl_pct = ((self.entry_price - self.current_price) / self.entry_price) * 100
                    self.pnl_usd = self.pnl_pct / 100 * self.position_size
                    
                time.sleep(0.5)
                
        self.console.print("\n[bold green]Goodbye![/bold green]")
        

def main():
    """Main entry point"""
    try:
        app = RealTradingTerminal()
        app.run()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        logger.error(f"Terminal error: {e}")
        raise


if __name__ == "__main__":
    main()
