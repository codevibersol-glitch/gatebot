"""
gatebot/trading/scanner.py
AutoScanner — multi-strategy consensus with:
  • 1h trend confirmation (higher-TF filter)
  • ADX trend-strength scoring
  • Volume surge detection
  • Spot AND futures pair support
"""

import time
import math
import queue
import logging
from dataclasses import dataclass, field
from typing import Optional

from gatebot.trading.strategies import get_strategy
from gatebot import config, indicators as ind

logger = logging.getLogger("gatebot.scanner")


@dataclass
class PairScore:
    """Score for a single tradeable pair."""
    symbol: str
    action: str                       # "buy" or "wait"
    buy_votes: int
    total_strategies: int
    avg_confidence: float
    atr_stop: Optional[float]
    volume_24h: float
    price_change_pct: float
    composite_score: float
    adx: float = 0.0                  # trend strength at entry
    vol_surge: float = 0.0            # current vol / 20-bar avg
    htf_confirmed: bool = False       # 1h trend agrees with signal
    scanned_at: float = field(default_factory=time.time)
    vote_details: list = field(default_factory=list)  # ["Supertrend=✓BUY(60%)[bullish]", ...]
    skip_reason: Optional[str] = None  # Why this pair was rejected


@dataclass
class ScanResult:
    """Result of a full pair scan."""
    timestamp: float
    total_scanned: int
    candidates: list
    selected: list
    scan_duration_sec: float


class AutoScanner:
    """
    Scans USDT pairs (spot or futures), runs multi-strategy analysis,
    applies 1h trend filter + ADX + volume surge, and returns top N to trade.
    """

    def __init__(
        self,
        exchange,
        gui_queue: queue.Queue,
        strategies: list = None,
        timeframe: str = None,
        min_volume: float = None,
        min_votes: int = None,
        min_confidence: float = None,
        max_picks: int = None,
        market_type: str = "spot",    # "spot" or "futures"
        confirm_tf: str = None,       # "" to disable HTF filter, "1h" to enable
    ) -> None:
        self.exchange       = exchange
        self.gui_queue      = gui_queue
        self.strategies     = strategies or config.SCANNER_STRATEGIES
        self.timeframe      = timeframe or config.SCANNER_TIMEFRAME
        self.confirm_tf     = confirm_tf if confirm_tf is not None else getattr(config, "SCANNER_CONFIRM_TIMEFRAME", "")
        self.min_volume     = min_volume if min_volume is not None else config.SCANNER_MIN_VOLUME_USD
        self.min_votes      = min_votes  if min_votes  is not None else config.SCANNER_MIN_VOTES
        self.min_confidence = min_confidence if min_confidence is not None else config.SCANNER_MIN_CONFIDENCE
        self.max_picks      = max_picks  if max_picks  is not None else config.SCANNER_MAX_PICKS
        self.market_type    = market_type
        self.adx_min        = getattr(config, "SCANNER_ADX_MIN", 20.0)
        self.vol_surge_min  = getattr(config, "SCANNER_VOL_SURGE_MIN", 1.3)

    # ------------------------------------------------------------------ #
    # PUBLIC
    # ------------------------------------------------------------------ #

    def scan(self, exclude_symbols: set = None) -> ScanResult:
        start_time = time.time()
        exclude_symbols = exclude_symbols or set()
        prescan_limit = getattr(config, "SCANNER_PRESCAN_LIMIT", 40)

        mode_label = "FUTURES" if self.market_type == "futures" else "SPOT"
        self._emit_log(f"[SCAN] Starting {mode_label} scan (top {prescan_limit} pairs)...")
        self._emit_scan_update("starting", 0.0, 0, 0)

        # 1. Get all pairs for the selected market type
        try:
            logger.debug(f"[SCAN] market_type={self.market_type}, exclude_symbols={len(exclude_symbols)}")
            if self.market_type == "futures":
                all_pairs = self.exchange.get_futures_pairs()
                logger.debug(f"[SCAN] get_futures_pairs() returned {len(all_pairs)} pairs")
            else:
                all_pairs = self.exchange.get_usdt_pairs()
                logger.debug(f"[SCAN] get_usdt_pairs() returned {len(all_pairs)} pairs")
            
            logger.debug(f"[SCAN] Exchange has {len(self.exchange._markets)} total markets")
            logger.debug(f"[SCAN] Sample markets: {self.exchange._markets[:10]}")
            
            if not all_pairs:
                logger.warning(f"[SCAN] No {mode_label} pairs found from exchange!")
                self._emit_log(f"[SCAN] No {mode_label} pairs found from exchange")
                return self._empty_result(start_time)
        except Exception as e:
            logger.error(f"[SCAN] Failed to get pairs: {e}")
            self._emit_log(f"[SCAN] Failed to get pairs: {e}")
            return self._empty_result(start_time)

        if len(all_pairs) > config.SCANNER_MAX_PAIRS:
            all_pairs = all_pairs[:config.SCANNER_MAX_PAIRS]

        self._emit_log(f"[SCAN] {len(all_pairs)} {mode_label} pairs found — filtering by volume...")

        # 2. Batch fetch tickers → volume filter
        volume_map = {}
        try:
            logger.debug(f"[SCAN] Fetching tickers for {len(all_pairs)} pairs...")
            tickers = self.exchange.fetch_tickers(all_pairs)
            logger.debug(f"[SCAN] fetch_tickers returned {len(tickers) if tickers else 0} tickers")
            
            for sym, tick in tickers.items():
                if tick is None:
                    continue
                quote_vol = float(tick.get("quoteVolume") or 0)
                base_vol  = float(tick.get("baseVolume") or 0)
                last_price = float(tick.get("last") or tick.get("close") or 0)
                # quoteVolume is USD for spot; for futures baseVolume is in contracts
                # → multiply by price to get USD equivalent
                if quote_vol > 0:
                    vol = quote_vol
                elif base_vol > 0 and last_price > 0:
                    vol = base_vol * last_price
                else:
                    vol = 0.0
                change = float(tick.get("percentage") or tick.get("changePercentage") or 0)
                if vol >= self.min_volume:
                    volume_map[sym] = {"volume_24h": vol, "price_change_pct": change}
            
            logger.debug(f"[SCAN] {len(volume_map)} pairs pass ${self.min_volume:,.0f} volume filter")
            
        except Exception as e:
            logger.error(f"[SCAN] Ticker fetch failed: {e}")
            self._emit_log(f"[SCAN] Ticker fetch failed: {e}")
            for sym in all_pairs:
                volume_map[sym] = {"volume_24h": self.min_volume, "price_change_pct": 0.0}

        for sym in list(volume_map.keys()):
            if sym in exclude_symbols:
                del volume_map[sym]

        # Sort by volume × momentum activity — best candidates first
        sorted_pairs = sorted(
            volume_map.keys(),
            key=lambda s: volume_map[s]["volume_24h"] * (1 + abs(volume_map[s]["price_change_pct"]) / 100),
            reverse=True,
        )
        candidates_to_scan = sorted_pairs[:prescan_limit]
        total = len(candidates_to_scan)

        self._emit_log(
            f"[SCAN] {len(volume_map)} pairs pass volume filter — "
            f"scanning top {total} by activity..."
        )

        # 3. Score each pair
        scores: list[PairScore] = []
        for i, symbol in enumerate(candidates_to_scan):
            progress = (i + 1) / max(total, 1)
            self._emit_scan_update("scanning", progress, i + 1, total, current_symbol=symbol)

            try:
                ps = self._score_pair(
                    symbol,
                    volume_map[symbol]["volume_24h"],
                    volume_map[symbol]["price_change_pct"],
                )
                if ps is not None:
                    scores.append(ps)
                    # Emit ALL pairs (not just passing ones) for UI display
                    self._emit_scan_update("pair_scored", progress, i + 1, total,
                                          current_symbol=symbol, scored_pair=ps)
            except Exception as e:
                self._emit_log(f"[SCAN] {symbol} error: {e}")

            time.sleep(0.05)

            if len(scores) >= self.max_picks * 4:
                self._emit_log(f"[SCAN] Early exit at {i+1}/{total} — enough candidates")
                break

        # 4. Sort by composite score
        scores.sort(key=lambda x: x.composite_score, reverse=True)
        selected = scores[:self.max_picks]

        duration = time.time() - start_time
        result = ScanResult(
            timestamp=time.time(),
            total_scanned=total,
            candidates=scores,
            selected=selected,
            scan_duration_sec=duration,
        )

        sel_str = ", ".join(
            f"{ps.symbol}({ps.composite_score:.2f} adx={ps.adx:.0f} votes={ps.buy_votes}/{ps.total_strategies})"
            for ps in selected
        )
        self._emit_log(
            f"[SCAN] Done in {duration:.1f}s — {len(scores)} valid signals — "
            f"Top picks: {sel_str or 'none'}"
        )
        self._emit_scan_update("complete", 1.0, total, total, result=result)
        return result

    # ------------------------------------------------------------------ #
    # PAIR SCORING
    # ------------------------------------------------------------------ #

    def _score_pair(self, symbol: str, volume_24h: float, price_change_pct: float) -> Optional[PairScore]:
        """
        Full analysis for one pair:
          1. Fetch 5m OHLCV → run all strategies → tally BUY votes
          2. ADX trend strength check
          3. Volume surge check
          4. 1h trend confirmation (optional)
          5. Composite score
        """
        df = self.exchange.fetch_ohlcv(symbol, self.timeframe, limit=config.SCANNER_OHLCV_LIMIT)
        if df is None or df.empty or len(df) < 50:
            return None

        # ── Strategy consensus ──────────────────────────────────────────
        buy_votes   = 0
        total_strats = 0
        confidences = []
        atr_stops   = []
        vote_details = []
        skip_reason = None

        for strat_name in self.strategies:
            try:
                result = get_strategy(strat_name, {}).signal(df)
                action     = result.get("action")
                confidence = float(result.get("confidence") or 0.0)
                atr_stop   = result.get("atr_stop")
                reason     = result.get("reason", "")  # Get the reason for the signal
                total_strats += 1
                short_name = strat_name.split(" ")[0]

                # Build detailed vote info
                if action == "buy":
                    buy_votes += 1
                    confidences.append(confidence)
                    if atr_stop:
                        atr_stops.append(float(atr_stop))
                    vote_details.append(f"{short_name}=✓BUY({confidence:.0%})[{reason}]")
                elif action == "sell":
                    vote_details.append(f"{short_name}=✗SELL[{reason}]")
                else:
                    vote_details.append(f"{short_name}=—WAIT[{reason or 'no_setup'}]")
            except Exception as e:
                self._emit_log(f"[SCAN] {symbol}/{strat_name}: {e}")
                vote_details.append(f"{strat_name.split()[0]}=ERR")

        # Verbose vote breakdown
        self._emit_log(f"[SCAN] {symbol}: [{' | '.join(vote_details)}]")
        avg_conf = sum(confidences) / len(confidences) if confidences else 0.0
        self._emit_log(f"[SCAN] {symbol} summary: {buy_votes}/{total_strats} BUY votes, avg_conf={avg_conf:.0%}")

        # ── ADX trend strength ──────────────────────────────────────────
        adx_val = 0.0
        try:
            adx_series, _, _ = ind.adx(df["high"], df["low"], df["close"], 14)
            raw = adx_series.iloc[-1]
            adx_val = float(raw) if raw is not None and not (raw != raw) else 0.0
        except Exception:
            pass

        # ── Volume surge ────────────────────────────────────────────────
        vol_surge = 1.0
        try:
            vol_series = df["volume"]
            avg_vol    = float(vol_series.iloc[-21:-1].mean())
            curr_vol   = float(vol_series.iloc[-1])
            if avg_vol > 0:
                vol_surge = curr_vol / avg_vol
        except Exception:
            pass

        # ── 1h trend confirmation ────────────────────────────────────────
        htf_confirmed = True   # default: pass if no HTF timeframe configured
        if self.confirm_tf:
            htf_confirmed = self._check_htf_trend(symbol)

        # ── Check filters and set skip reason ───────────────────────────
        if total_strats == 0 or buy_votes < self.min_votes:
            skip_reason = f"votes {buy_votes}/{total_strats} < {self.min_votes}"
        elif avg_conf < self.min_confidence:
            skip_reason = f"conf {avg_conf:.2f} < {self.min_confidence:.2f}"
        elif self.adx_min > 0 and adx_val < self.adx_min:
            skip_reason = f"ADX {adx_val:.1f} < {self.adx_min}"
        elif self.vol_surge_min > 1.0 and vol_surge < self.vol_surge_min:
            skip_reason = f"vol_surge {vol_surge:.2f} < {self.vol_surge_min}"
        elif not htf_confirmed:
            skip_reason = "1h HTF not confirmed"

        # ── ATR stop (median of agreeing strategies) ─────────────────────
        atr_stop_val = None
        if atr_stops:
            atr_stops.sort()
            atr_stop_val = atr_stops[len(atr_stops) // 2]

        composite = self._composite_score(
            buy_votes, total_strats, avg_conf, adx_val, vol_surge, volume_24h, price_change_pct
        )

        return PairScore(
            symbol=symbol,
            action="buy" if buy_votes >= self.min_votes and not skip_reason else "wait",
            buy_votes=buy_votes,
            total_strategies=total_strats,
            avg_confidence=avg_conf,
            atr_stop=atr_stop_val,
            volume_24h=volume_24h,
            price_change_pct=price_change_pct,
            composite_score=composite,
            adx=adx_val,
            vol_surge=vol_surge,
            htf_confirmed=htf_confirmed,
            vote_details=vote_details,
            skip_reason=skip_reason,
        )

    def _check_htf_trend(self, symbol: str) -> bool:
        """
        Fetch 1h candles and verify:
          - Price is above EMA-21 (uptrend)
          - At least one of: Supertrend bullish OR MACD bullish OR EMA ribbon bullish
        Returns True if the higher timeframe agrees with a BUY.
        """
        try:
            df1h = self.exchange.fetch_ohlcv(symbol, self.confirm_tf, limit=60)
            if df1h is None or len(df1h) < 30:
                return True  # can't confirm — don't block

            close = df1h["close"]

            # EMA-21 trend filter
            ema21 = ind.ema(close, 21)
            if float(close.iloc[-1]) < float(ema21.iloc[-1]):
                return False   # price below 1h EMA-21 — not uptrend

            # Need at least one confirming strategy on 1h
            confirmations = 0
            for strat_name in ("Supertrend", "MACD", "EMA Ribbon"):
                try:
                    result = get_strategy(strat_name, {}).signal(df1h)
                    if result.get("action") == "buy":
                        confirmations += 1
                except Exception:
                    pass

            return confirmations >= 1

        except Exception as e:
            self._emit_log(f"[SCAN] HTF check error for {symbol}: {e}")
            return True  # fail-open: don't block on HTF error

    def _composite_score(
        self,
        buy_votes: int,
        total_strats: int,
        avg_conf: float,
        adx: float,
        vol_surge: float,
        volume_24h: float,
        price_change_pct: float,
    ) -> float:
        """0.0–1.0 composite ranking score."""
        # Strategy consensus ratio
        consensus = buy_votes / max(total_strats, 1)

        # ADX score: 0 at ADX=0, 1 at ADX≥40
        adx_score = min(adx / 40.0, 1.0)

        # Momentum: 1–10% 24h move scores 0→1; flat = 0; > 10% capped at 1
        momentum = min(max((abs(price_change_pct) - 1.0) / 9.0, 0.0), 1.0)

        # Volume log-score vs minimum threshold
        try:
            vol_score = min(math.log10(volume_24h / max(self.min_volume, 1)) / 3.0, 1.0)
            vol_score = max(vol_score, 0.0)
        except (ValueError, ZeroDivisionError):
            vol_score = 0.0

        w_consensus  = getattr(config, "SCANNER_W_CONSENSUS",  0.35)
        w_confidence = getattr(config, "SCANNER_W_CONFIDENCE", 0.30)
        w_adx        = getattr(config, "SCANNER_W_ADX",        0.15)
        w_momentum   = getattr(config, "SCANNER_W_MOMENTUM",   0.12)
        w_volume     = getattr(config, "SCANNER_W_VOLUME",     0.08)

        return (
            w_consensus  * consensus  +
            w_confidence * avg_conf   +
            w_adx        * adx_score  +
            w_momentum   * momentum   +
            w_volume     * vol_score
        )

    # ------------------------------------------------------------------ #
    # HELPERS
    # ------------------------------------------------------------------ #

    def _empty_result(self, start_time: float) -> ScanResult:
        return ScanResult(
            timestamp=time.time(),
            total_scanned=0,
            candidates=[],
            selected=[],
            scan_duration_sec=time.time() - start_time,
        )

    def _emit_log(self, msg: str) -> None:
        try:
            self.gui_queue.put_nowait({"type": "log", "data": msg})
        except queue.Full:
            pass

    def _emit_scan_update(
        self,
        phase: str,
        progress: float,
        scanned: int,
        total: int,
        result: ScanResult = None,
        error: str = None,
        current_symbol: str = None,
        scored_pair=None,
    ) -> None:
        try:
            self.gui_queue.put_nowait({
                "type": "scanner_update",
                "data": {
                    "phase":          phase,
                    "progress":       progress,
                    "scanned":        scanned,
                    "total":          total,
                    "result":         result,
                    "error":          error,
                    "current_symbol": current_symbol,
                    "scored_pair":    scored_pair,
                }
            })
        except queue.Full:
            pass
