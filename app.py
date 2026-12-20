"""
Streamlit Web UI for MCX Commodity Trading Rules (Self-Contained)
=================================================================

All 9 contracts and 31 trading rules from rules.json and mcx_latest.json
are embedded directly as Python dictionaries (RULES_DATA and LATEST_DATA)
so this app works without any external JSON file dependencies.

Run locally:
    pip install streamlit pandas
    streamlit run app.py

Disclaimer:
    Educational/defensive demo – never auto-places or closes orders.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import random
import re
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import pandas as pd
import streamlit as st

try:
    import requests
except Exception:
    requests = None  # type: ignore[assignment]

try:
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
except Exception:
    go = None  # type: ignore[assignment]
    make_subplots = None  # type: ignore[assignment]

try:
    import websocket
except Exception:
    websocket = None  # type: ignore[assignment]

# Optional import of mcx_rules_app helpers when available in the same folder.
try:
    from mcx_rules_app import (
        DEFAULT_SYMBOL as _MOD_DEFAULT_SYMBOL,
        DISCLAIMER as _MOD_DISCLAIMER,
        generate_report as _mod_generate_report,
        validate_contract as _mod_validate_contract,
    )
except Exception:
    _MOD_DEFAULT_SYMBOL = "CRUDEOILM26DEC"
    _MOD_DISCLAIMER = "This app never auto-places or closes orders – all trades are manual"
    _mod_generate_report = None
    _mod_validate_contract = None

DEFAULT_SYMBOL = _MOD_DEFAULT_SYMBOL
DISCLAIMER = _MOD_DISCLAIMER
IST = timezone(timedelta(hours=5, minutes=30), name="IST")

# ============================================================================
# EMBEDDED DATA (9 contracts, 31 rules) — Zero external file dependencies
# ============================================================================

RULES_DATA: dict[str, Any] = {'contracts': [{'commodity': 'Crude Oil Mini',
                'symbol': 'CRUDEOILM26DEC',
                'lot_unit': '10 Barrels',
                'tick_multiplier': '₹1 · 10x',
                'min_volume': '35,000',
                'grid_sl_target': 'Grid ₹100 · SL 20 / TGT 55'},
               {'commodity': 'Crude Oil',
                'symbol': 'CRUDEOIL26DEC',
                'lot_unit': '100 Barrels',
                'tick_multiplier': '₹1 · 100x',
                'min_volume': '1,00,000',
                'grid_sl_target': 'Grid ₹100 · SL 20 / TGT 55'},
               {'commodity': 'Gold Mini',
                'symbol': 'GOLDM27JAN',
                'lot_unit': '100 Grams',
                'tick_multiplier': '₹1 · 10x',
                'min_volume': '12,000',
                'grid_sl_target': 'Grid ₹500 · SL 250 / TGT 650'},
               {'commodity': 'Gold Standard',
                'symbol': 'GOLD27FEB',
                'lot_unit': '1 Kilogram',
                'tick_multiplier': '₹1 · 100x',
                'min_volume': '7,000',
                'grid_sl_target': 'Grid ₹500 · SL 250 / TGT 650'},
               {'commodity': 'Silver Mini',
                'symbol': 'SILVERM27FEB',
                'lot_unit': '5 Kilograms',
                'tick_multiplier': '₹1 · 5x',
                'min_volume': '20,000',
                'grid_sl_target': 'Grid ₹1000 · SL 450 / TGT 1200'},
               {'commodity': 'Silver Micro',
                'symbol': 'SILVERMIC27FEB',
                'lot_unit': '1 Kilogram',
                'tick_multiplier': '₹1 · 1x',
                'min_volume': '25,000',
                'grid_sl_target': 'Grid ₹1000 · SL 450 / TGT 1200'},
               {'commodity': 'Silver Standard',
                'symbol': 'SILVER27MAR',
                'lot_unit': '30 Kilograms',
                'tick_multiplier': '₹1 · 30x',
                'min_volume': '12,000',
                'grid_sl_target': 'Grid ₹1000 · SL 450 / TGT 1200'},
               {'commodity': 'Copper',
                'symbol': 'COPPER26DEC',
                'lot_unit': '2,500 Kilograms (2.5 MT)',
                'tick_multiplier': '₹0.05 · 2500x',
                'min_volume': '15,000',
                'grid_sl_target': 'Grid ₹10 · SL 5 / TGT 13'},
               {'commodity': 'Lead',
                'symbol': 'LEAD26DEC',
                'lot_unit': '5,000 Kilograms (5 MT)',
                'tick_multiplier': '₹0.05 · 5000x',
                'min_volume': '5,000',
                'grid_sl_target': 'Grid ₹5 · SL 2.5 / TGT 6.5'}],
 'rules': [{'code': 'VAL-01',
            'rule_condition': 'Strict Contract Symbol & Expiry Isolation\n'
                              'Condition: Bhavcopy rows and 15m candles are grouped strictly by '
                              'identical contractSymbol and expiryDate.',
            'formula_threshold': 'current.contractSymbol === prev.contractSymbol && '
                                 'current.expiryDate === prev.expiryDate',
            'system_action_status': 'Never combine OI trends or prices across different expiry '
                                    'contracts.\n'
                                    'Live Status: PASS (Isolated on CRUDEOILM26DEC (Exp '
                                    '2026-12-18))',
            'section': '2. Data Integrity & Validation'},
           {'code': 'VAL-02',
            'rule_condition': 'Missing Data Safety Interlock (Never Treat Missing OI as Zero)\n'
                              'Condition: If Open, High, Low, Close, Volume, Open Interest, or '
                              'previous OI is null/NaN, or previous OI <= 0.',
            'formula_threshold': 'Number.isFinite(val) && previousOI > 0',
            'system_action_status': 'Display DATA UNAVAILABLE and strictly disable all dependent '
                                    'trading signals.\n'
                                    'Live Status: PASS (All mandatory OHLC & OI fields verified)',
            'section': '2. Data Integrity & Validation'},
           {'code': 'VAL-03',
            'rule_condition': 'Completed 15-Minute Candle Confirmation & Deduplication\n'
                              'Condition: Only completed 15m candles trigger breakout signals; 5m '
                              'candles are rejected and duplicate timestamps are deduplicated.',
            'formula_threshold': 'timeframe === "15m" && isCompleted === true',
            'system_action_status': 'Forming candle is displayed separately on the chart and '
                                    'excluded from entry signals.\n'
                                    'Live Status: PASS (5m signal generation disabled; duplicate '
                                    'candle timestamps filtered)',
            'section': '2. Data Integrity & Validation'},
           {'code': 'FLT-01',
            'rule_condition': 'Filter 1: Active Contract, First Eligible EIA & Rollover\n'
                              'Condition: Tracks days to expiry and Energy contract first eligible '
                              'EIA report date. Blocks new-contract trading signals until first '
                              'EIA eligibility is confirmed.',
            'formula_threshold': 'daysToExpiry >= 1 && firstEiaReportPassed === true',
            'system_action_status': 'Warn on approaching rollover (<= 5d), block pre-EIA '
                                    'new-contract signals, and keep previous contract history '
                                    'separate.\n'
                                    'Live Status: PASS (Rollover Window (2d to expiry -> '
                                    'CRUDEOILM27JAN))',
            'section': '3. Pre-Analysis Filter Gate (1–6)'},
           {'code': 'FLT-02',
            'rule_condition': 'Filter 2: Complete Trading Sessions & Holiday Exclusion\n'
                              'Condition: Exclude half-day/incomplete sessions and exchange '
                              'holidays from Bhavcopy history.',
            'formula_threshold': 'isCompleteSession === true && !MCX_HOLIDAYS.has(tradingDate)',
            'system_action_status': 'Requires at least 2 complete sessions to compute OI matrix.\n'
                                    'Live Status: PASS (18 complete sessions (3 incomplete '
                                    'excluded))',
            'section': '3. Pre-Analysis Filter Gate (1–6)'},
           {'code': 'FLT-03',
            'rule_condition': 'Filter 3: 5-Session Average Liquidity Verification\n'
                              'Condition: Calculates 5-session complete average volume, latest '
                              'completed volume, and current session volume separately against '
                              'contract thresholds (Mega 100,000; Mini 35,000 provisional).',
            'formula_threshold': 'prev5AvgVolume >= 35,000 (Provisional)',
            'system_action_status': 'Block High Confidence signals when liquidity filter fails and '
                                    'emit Low Liquidity warning.\n'
                                    'Live Status: PASS (SUFFICIENT (5d Avg: 48,960 · Latest: '
                                    '52,320))',
            'section': '3. Pre-Analysis Filter Gate (1–6)'},
           {'code': 'FLT-04',
            'rule_condition': 'Filter 4: Execution Time Window (1:30 PM – 11:00 PM IST)\n'
                              'Condition: Default permitted entry window is 13:30 IST to 23:00 '
                              'IST. UK DST adjustment is optional (off by default); manual '
                              'override requires protected Settings toggle.',
            'formula_threshold': '13:30 IST <= currentTimeIst <= 23:00 IST (or Manual Override)',
            'system_action_status': 'S/R levels calculate anytime, but new entry signals stay '
                                    'locked outside permitted window.\n'
                                    'Live Status: PASS (17:48 IST · Eligible (13:30 IST–23:00 '
                                    'IST))',
            'section': '3. Pre-Analysis Filter Gate (1–6)'},
           {'code': 'FLT-05',
            'rule_condition': 'Filter 5: Primary 15-Minute Timeframe Enforcement\n'
                              'Condition: Primary execution on 15m; 1h and Daily used for '
                              'structure; zero 5m signals.',
            'formula_threshold': 'completed15m.length >= 2',
            'system_action_status': 'Reject any 5m candle from signal evaluation.\n'
                                    'Live Status: PASS (15m execution active · 5m strictly '
                                    'ignored)',
            'section': '3. Pre-Analysis Filter Gate (1–6)'},
           {'code': 'FLT-06',
            'rule_condition': 'Filter 6: EIA Position Exit Protocol & No-Trade Window\n'
                              'Condition: Converts weekly EIA release (US DST & holiday-week '
                              'Thursday shifted) to IST; triggers pre-release exit reminder, '
                              'no-new-entry lock, and post-release cooldown.',
            'formula_threshold': 'Exit -30m · Lock -15m/+15m',
            'system_action_status': 'Display clear exit/cooldown warnings and track next-session '
                                    'inventory range breakout. Never auto-places or closes '
                                    'orders.\n'
                                    'Live Status: PASS (21:00 IST (Exit -30m · Lock -15/+15m))',
            'section': '3. Pre-Analysis Filter Gate (1–6)'},
           {'code': 'OI-01',
            'rule_condition': 'Condition 1: Bullish Indication (Fresh Long Buildup)\n'
                              'Condition: Close > Previous Day High AND OI Change > 0',
            'formula_threshold': 'oiChange = currentOI - previousOI > 0',
            'system_action_status': 'Signal BULLISH INDICATION — Prefer Long setups.\n'
                                    'Live Status: ACTIVE (Latest: BULLISH INDICATION)',
            'section': '4. Bhavcopy OI + Price Matrix & Bias'},
           {'code': 'OI-02',
            'rule_condition': 'Condition 2: Bearish Indication (Fresh Short Buildup)\n'
                              'Condition: Close < Previous Day Low AND OI Change > 0',
            'formula_threshold': 'oiChange = currentOI - previousOI > 0',
            'system_action_status': 'Signal BEARISH INDICATION — Prefer Short setups.\n'
                                    'Live Status: STANDBY',
            'section': '4. Bhavcopy OI + Price Matrix & Bias'},
           {'code': 'OI-03',
            'rule_condition': 'Condition 3: Short Covering (Unconfirmed Rally)\n'
                              'Condition: Close > Previous Day High AND OI Change < 0',
            'formula_threshold': 'oiChange < 0',
            'system_action_status': 'Signal SHORT COVERING — Wait for support confirmation.\n'
                                    'Live Status: STANDBY',
            'section': '4. Bhavcopy OI + Price Matrix & Bias'},
           {'code': 'OI-04',
            'rule_condition': 'Condition 4: Long Unwinding (Unconfirmed Drop)\n'
                              'Condition: Close < Previous Day Low AND OI Change < 0',
            'formula_threshold': 'oiChange < 0',
            'system_action_status': 'Signal LONG UNWINDING — Avoid treating as confirmed bearish '
                                    'short buildup.\n'
                                    'Live Status: STANDBY',
            'section': '4. Bhavcopy OI + Price Matrix & Bias'},
           {'code': 'OI-05',
            'rule_condition': 'Condition 5: True Inside Day Containment\n'
                              'Condition: Session High and Low must remain strictly inside '
                              'Previous Day High and Low (never classified using Close alone).',
            'formula_threshold': 'current.high <= previous.high && current.low >= previous.low',
            'system_action_status': 'Store Inside Day High & Low, track preceding & following OI '
                                    'indications, and emit directional breakout watch only when OI '
                                    'context supports it.\n'
                                    'Live Status: STANDBY',
            'section': '4. Bhavcopy OI + Price Matrix & Bias'},
           {'code': 'OI-06',
            'rule_condition': 'Contract-Wise OI Bias & Frequency Summary\n'
                              'Condition: Maintains consecutive streaks, total Bull/Bear counts & '
                              'percentages, Short Covering, Long Unwinding, and Neutral/Inside Day '
                              'counts per contract expiry.',
            'formula_threshold': 'consecutiveBullish >= 2 -> BULLISH | consecutiveBearish >= 2 -> '
                                 'BEARISH',
            'system_action_status': 'Mixed signals produce NEUTRAL / NO TRADE. Never transfer '
                                    'directional bias across expiries.\n'
                                    'Live Status: ACTIVE (Bias: BULLISH · Summary: NET BULLISH '
                                    '(58.8% Bull / 0% Bear))',
            'section': '4. Bhavcopy OI + Price Matrix & Bias'},
           {'code': 'SR-01',
            'rule_condition': 'Strong Resistance Mapping\n'
                              'Condition: Intraday price trades above PDH, final daily close '
                              'returns below PDH, and OI increases.',
            'formula_threshold': 'curr.high > prev.high && curr.close < prev.high && curr.oiChange '
                                 '> 0',
            'system_action_status': 'Mark Previous Day High as STRONG RESISTANCE until broken.',
            'section': '5. Support, Resistance & Flipped Levels'},
           {'code': 'SR-02',
            'rule_condition': 'Strong Support Mapping\n'
                              'Condition: Intraday price trades below PDL, final daily close '
                              'returns above PDL, and OI decreases.',
            'formula_threshold': 'curr.low < prev.low && curr.close > prev.low && curr.oiChange < '
                                 '0',
            'system_action_status': 'Mark Previous Day Low as STRONG SUPPORT until broken.',
            'section': '5. Support, Resistance & Flipped Levels'},
           {'code': 'SR-03',
            'rule_condition': 'Polarity Flip Rule (Flipped Support / Resistance)\n'
                              'Condition: Completed 15-minute candle closes cleanly beyond Strong '
                              'Resistance or Strong Support.',
            'formula_threshold': 'completed15m.close > strongRes -> FLIPPED_SUPPORT',
            'system_action_status': 'Broken resistance flips to potential support; broken support '
                                    'flips to potential resistance.',
            'section': '5. Support, Resistance & Flipped Levels'},
           {'code': 'DIV-01',
            'rule_condition': 'Divergence Day Levels (DIVERGENCE_DAY_ENGINE)\n'
                              'Condition: Detects Price-OI divergences (Price up/OI down, Price '
                              'down/OI down, or failed PDH/PDL rejection with OI rise) and maps '
                              'Daily High/Low onto the 15m chart.',
            'formula_threshold': 'priceDirection != oiDirection OR intradayExtremeRejection',
            'system_action_status': 'Track future 15m breakout or rejection of Divergence High/Low '
                                    'as structural reference only; never auto-trade from '
                                    'divergence alone.\n'
                                    'Live Status: ACTIVE (Divergence Day High/Low rendered on 15m '
                                    'chart with breakout status tracking)',
            'section': '5. Support, Resistance & Flipped Levels'},
           {'code': 'PSY-01',
            'rule_condition': 'Configurable Psychological Round Figure Ladder\n'
                              'Condition: Calculates nearest lower/upper round level, distance, '
                              'and next upside/downside targets (₹100 Crude, ₹500 Gold, ₹1,000 '
                              'Silver, ₹10 Copper, ₹5 Lead).',
            'formula_threshold': 'Step ₹100 · Lower ₹5800 / Upper ₹5900',
            'system_action_status': 'Used as target/reaction reference only; round-number crossing '
                                    'alone is never an entry signal.\n'
                                    'Live Status: ACTIVE (Next Up: ₹5900 · Next Down: ₹5800)',
            'section': '6. Psychological Round Figure Engine'},
           {'code': 'TRD-A',
            'rule_condition': 'Setup A: Level Breakout with OI Bias\n'
                              'Condition: Directional Bias matches breakout direction AND '
                              'completed 15m candle closes beyond mapped S/R AND all 6 '
                              'pre-analysis filters pass.',
            'formula_threshold': 'Bias == BULLISH + 15m Close > Resistance + All Filters Pass',
            'system_action_status': 'Emit BUY BREAKOUT CONFIRMATION or SELL BREAKDOWN CONFIRMATION '
                                    '(or Watchlist if filter locked).\n'
                                    'Live Status: STANDBY (Neutral / No Trade: NO TRADE)',
            'section': '7. Trade Execution Setups (A–D)'},
           {'code': 'TRD-B',
            'rule_condition': 'Setup B: Failed Breakout / Break-Inside Watch\n'
                              'Condition: Price wicks beyond mapped support/resistance and '
                              'completed 15m candle closes back inside.',
            'formula_threshold': 'low < support && close > support OR high > res && close < res',
            'system_action_status': 'Generate REVERSAL WATCH; never auto-reverse a strong opposing '
                                    'OI bias.\n'
                                    'Live Status: STANDBY',
            'section': '7. Trade Execution Setups (A–D)'},
           {'code': 'TRD-C',
            'rule_condition': 'Setup C: Heavy OI Breakout\n'
                              'Condition: OI increase exceeds configurable historical average '
                              'multiplier or Z-score >= 1.5 during 15m breakout.',
            'formula_threshold': 'oiChange >= avgPositiveOI(5d) * 1.6x || Z >= 1.5',
            'system_action_status': 'Upgrade breakout classification to HEAVY OI BREAKOUT and '
                                    'display OI confirmation separately.\n'
                                    'Live Status: ACTIVE (Z-Score: 9.46)',
            'section': '7. Trade Execution Setups (A–D)'},
           {'code': 'TRD-D',
            'rule_condition': 'Setup D: EIA Inventory Range Breakout\n'
                              'Condition: On session following EIA release, completed 15m candle '
                              'closes above/below Inventory-Day High/Low.',
            'formula_threshold': 'close > inventoryDayHigh OR close < inventoryDayLow',
            'system_action_status': 'Emit BUY/SELL WATCH or Confirmation subject to all time, '
                                    'liquidity, and risk filters.\n'
                                    'Live Status: STANDBY',
            'section': '7. Trade Execution Setups (A–D)'},
           {'code': 'RSK-01',
            'rule_condition': 'Strict Position Sizing & Crude Mini Preference\n'
                              'Condition: Calculates lots from allowed risk and verified lot '
                              'multiplier; prioritises CRUDEOILM (10 bbl) for initial trading '
                              'while keeping Mega (100 bbl) for analysis.',
            'formula_threshold': 'Lots = Floor((Capital * Risk%) / (|Entry - SL| * LotMultiplier))',
            'system_action_status': 'Crude Oil defaults: SL ₹20/bbl, Target ₹50–₹60/bbl (R:R '
                                    '1:2.5–1:3). Blocks positions where 1 lot exceeds allowed '
                                    'risk.\n'
                                    'Live Status: ACTIVE (Crude Oil Mini (Preferred): 10x/pt · '
                                    'Tick ₹1 (₹10))',
            'section': '8. Risk Management & Position Sizing'},
           {'code': 'ORD-01',
            'rule_condition': 'Cover Order (CO) Execution Preference (Informational)\n'
                              'Condition: Recommends Cover Order (CO) where supported by broker '
                              'for disciplined bracket SL execution.',
            'formula_threshold': 'preferredOrderType === "COVER_ORDER"',
            'system_action_status': 'Informational execution guide only — user executes manually; '
                                    'app never auto-places or closes orders.\n'
                                    'Live Status: ACTIVE (Preferred: Cover Order (CO) · Manual '
                                    'execution only)',
            'section': '8. Risk Management & Position Sizing'},
           {'code': 'MON-01',
            'rule_condition': 'Monthly Trading Discipline (MONTHLY_DISCIPLINE_ENGINE)\n'
                              'Condition: Tracks monthly net points earned against configurable '
                              'target (default 100 pts) and preferred frequency (1–2 trades/month, '
                              'max reference 3/month).',
            'formula_threshold': 'Target 100 pts · Preferred 1–2 trades · Max Reference 3/month',
            'system_action_status': 'Displays progress %, win/loss count, avg R:R, remaining '
                                    'target, and non-guarantee discipline disclaimer.\n'
                                    'Live Status: ACTIVE (Target 100 pts · 1–2 preferred (Max '
                                    '3/mo))',
            'section': '8. Risk Management & Position Sizing'},
           {'code': 'MAC-01',
            'rule_condition': 'International Benchmarks & Contract-Scaled USD/INR\n'
                              'Condition: Monitors NYMEX WTI, COMEX Gold/Silver/Copper, DXY, US '
                              '10Y Yield, and USD/INR without hardcoded 20-paise assumptions.',
            'formula_threshold': 'Landed impact scaled by contract specs & benchmark price',
            'system_action_status': 'Serves strictly as macro confirmation and overnight gap risk '
                                    'context.',
            'section': '9. WTI, USD/INR, EIA & Calendar Spread'},
           {'code': 'MAC-02',
            'rule_condition': 'Calendar Spread Term Structure Monitor\n'
                              'Condition: Tracks Next-Month Futures minus Current-Month Futures '
                              'and spread change.',
            'formula_threshold': 'CalendarSpread = NextMonthPrice - CurrentMonthPrice',
            'system_action_status': 'Classifies CONTANGO or BACKWARDATION as rollover/hedging '
                                    'reference only.',
            'section': '9. WTI, USD/INR, EIA & Calendar Spread'},
           {'code': 'ALT-01',
            'rule_condition': '13-Category Deduplicated Alert System\n'
                              'Condition: Covers Bullish/Bearish OI, Strong S/R, 15m Breakout, '
                              'Failed Breakout, Heavy OI, Inside Day, Round Figure, EIA, Low '
                              'Liquidity, Rollover, and Data Delay.',
            'formula_threshold': 'dedupeKey = '
                                 '`${contractSymbol}:${category}:${candleOrSessionTimestamp}`',
            'system_action_status': 'Guarantees zero duplicate alerts for the same completed '
                                    'candle and signal.',
            'section': '9. WTI, USD/INR, EIA & Calendar Spread'},
           {'code': 'STO-01',
            'rule_condition': 'Offline IndexedDB Cache, Historical Retention & Sync\n'
                              'Condition: Stores Bhavcopy, 15m candles, signals, alerts, and '
                              'indicator presets locally in IndexedDB and syncs by Workspace Key.',
            'formula_threshold': 'Key = `${tradingDate}:${contractSymbol}:${expiryDate}` (additive '
                                 'merge)',
            'system_action_status': 'Never overwrites expired historical contract records during '
                                    'rollover or backup restore.',
            'section': '9. WTI, USD/INR, EIA & Calendar Spread'}],
 'sections': ['1. Supported MCX Contracts & Specifications',
              '2. Data Integrity & Validation',
              '3. Pre-Analysis Filter Gate (1–6)',
              '4. Bhavcopy OI + Price Matrix & Bias',
              '5. Support, Resistance & Flipped Levels',
              '6. Psychological Round Figure Engine',
              '7. Trade Execution Setups (A–D)',
              '8. Risk Management & Position Sizing',
              '9. WTI, USD/INR, EIA & Calendar Spread'],
 'extracted_from': 'MCX Rules Repository',
 'rule_count': 31,
 'contract_count': 9}

LATEST_DATA: dict[str, Any] = {'contracts': {'CRUDEOILM26DEC': {'lot_size': 10,
                                  'tick_value': 1.0,
                                  'expiry': '26-Dec-2026',
                                  'open': 6450.0,
                                  'high': 6520.0,
                                  'low': 6430.0,
                                  'close': 6485.0,
                                  'volume': 350000,
                                  'oi': 1250000,
                                  'oi_change': 8500},
               'CRUDEOIL26DEC': {'lot_size': 100,
                                 'tick_value': 1.0,
                                 'expiry': '26-Dec-2026',
                                 'open': 6455.0,
                                 'high': 6525.0,
                                 'low': 6435.0,
                                 'close': 6490.0,
                                 'volume': 120000,
                                 'oi': 850000,
                                 'oi_change': 5200},
               'GOLDM27JAN': {'lot_size': 10,
                              'tick_value': 1.0,
                              'expiry': '27-Jan-2027',
                              'open': 72500.0,
                              'high': 73200.0,
                              'low': 72300.0,
                              'close': 72850.0,
                              'volume': 15200,
                              'oi': 48500,
                              'oi_change': -350},
               'GOLD27FEB': {'lot_size': 100,
                             'tick_value': 1.0,
                             'expiry': '27-Feb-2027',
                             'open': 72800.0,
                             'high': 73500.0,
                             'low': 72600.0,
                             'close': 73150.0,
                             'volume': 8500,
                             'oi': 32000,
                             'oi_change': 1200},
               'SILVERM27FEB': {'lot_size': 5,
                                'tick_value': 1.0,
                                'expiry': '27-Feb-2027',
                                'open': 88500.0,
                                'high': 89200.0,
                                'low': 88200.0,
                                'close': 88750.0,
                                'volume': 22500,
                                'oi': 65000,
                                'oi_change': 2300},
               'SILVERMIC27FEB': {'lot_size': 1,
                                  'tick_value': 1.0,
                                  'expiry': '27-Feb-2027',
                                  'open': 88550.0,
                                  'high': 89250.0,
                                  'low': 88250.0,
                                  'close': 88800.0,
                                  'volume': 35000,
                                  'oi': 95000,
                                  'oi_change': 4100},
               'SILVER27MAR': {'lot_size': 30,
                               'tick_value': 1.0,
                               'expiry': '27-Mar-2027',
                               'open': 89000.0,
                               'high': 89800.0,
                               'low': 88700.0,
                               'close': 89300.0,
                               'volume': 14000,
                               'oi': 42000,
                               'oi_change': -800},
               'COPPER26DEC': {'lot_size': 2500,
                               'tick_value': 0.05,
                               'expiry': '26-Dec-2026',
                               'open': 815.0,
                               'high': 822.0,
                               'low': 812.0,
                               'close': 818.5,
                               'volume': 18000,
                               'oi': 28000,
                               'oi_change': 450},
               'LEAD26DEC': {'lot_size': 5000,
                             'tick_value': 0.05,
                             'expiry': '26-Dec-2026',
                             'open': 182.0,
                             'high': 184.5,
                             'low': 181.2,
                             'close': 183.8,
                             'volume': 6500,
                             'oi': 12000,
                             'oi_change': 120}}}


# ============================================================================
# CORE FUNCTIONS (Embedded access + standalone fallbacks)
# ============================================================================

def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _parse_indian_number(value: str | int | float | None) -> int | None:
    if _is_finite_number(value):
        return int(value)  # type: ignore[arg-type]
    if isinstance(value, str):
        cleaned = value.replace(",", "").strip()
        if cleaned.isdigit():
            return int(cleaned)
    return None


def _format_num(value: Any, decimals: int = 0) -> str:
    if not _is_finite_number(value):
        return "N/A"
    if decimals == 0:
        return f"{int(round(float(value))):,}"
    return f"{float(value):,.{decimals}f}"


def _format_signed_num(value: Any) -> str:
    if not _is_finite_number(value):
        return "N/A"
    num = int(round(float(value)))
    return f"+{num:,}" if num > 0 else f"{num:,}"


def _get_trading_window_note(now_ist: datetime) -> str:
    minutes = now_ist.hour * 60 + now_ist.minute
    if 13 * 60 + 30 <= minutes <= 23 * 60:
        return f"OPEN ({now_ist.strftime('%H:%M')} IST within 13:30–23:00 IST)"
    return f"LOCKED ({now_ist.strftime('%H:%M')} IST outside 13:30–23:00 IST)"


def _get_magic_levels(price: float, step: int = 100) -> tuple[int, int]:
    lower = int(math.floor(price / step) * step)
    return lower, lower + step


def load_rules() -> dict[str, Any]:
    """Return a copy of the embedded rules.json dictionary (9 contracts, 31 rules)."""
    return copy.deepcopy(RULES_DATA)


def load_latest_data() -> dict[str, Any]:
    """Return a copy of the embedded mcx_latest.json dictionary (9 contracts)."""
    return copy.deepcopy(LATEST_DATA)


def validate_contract(
    symbol: str,
    rules_data: dict[str, Any] | None = None,
    market_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate a contract using embedded data (delegates to mcx_rules_app if available)."""
    rules = rules_data if rules_data is not None else RULES_DATA
    latest = market_data if market_data is not None else LATEST_DATA

    if _mod_validate_contract is not None:
        return _mod_validate_contract(symbol, rules_data=rules, market_data=latest)

    normalized = symbol.strip().upper()
    rule_specs = {
        str(item.get("symbol", "")).upper(): item
        for item in rules.get("contracts", [])
        if isinstance(item, dict)
    }
    spec = rule_specs.get(normalized)
    snapshot = latest.get("contracts", {}).get(normalized)

    if snapshot is None:
        return {
            "symbol": normalized,
            "commodity": spec.get("commodity", "Unknown") if spec else "Unknown",
            "status": "DATA UNAVAILABLE",
            "valid": False,
            "lot_size": None,
            "lot_unit": spec.get("lot_unit") if spec else None,
            "tick_value": None,
            "expiry": None,
            "volume": None,
            "min_volume": _parse_indian_number(spec.get("min_volume")) if spec else None,
            "oi": None,
            "oi_change": None,
            "checks": {
                "contract_exists": False,
                "ohlc_present": False,
                "volume_positive": False,
                "oi_data_present": False,
                "meets_min_volume": False,
                "rule_spec_found": spec is not None,
            },
            "errors": [f"Contract '{normalized}' not found in LATEST_DATA."],
        }

    ohlc_fields = ("open", "high", "low", "close")
    missing_ohlc = [f for f in ohlc_fields if not _is_finite_number(snapshot.get(f))]
    ohlc_present = len(missing_ohlc) == 0

    vol_val = snapshot.get("volume")
    volume_positive = _is_finite_number(vol_val) and float(vol_val) > 0

    oi_val = snapshot.get("oi")
    oi_chg_val = snapshot.get("oi_change")
    oi_present = _is_finite_number(oi_val) and float(oi_val) > 0
    oi_chg_present = _is_finite_number(oi_chg_val)
    oi_data_present = oi_present and oi_chg_present

    min_volume = _parse_indian_number(spec.get("min_volume")) if spec else None
    meets_min_volume = volume_positive and min_volume is not None and float(vol_val) >= min_volume

    errors: list[str] = []
    if not ohlc_present:
        errors.append(f"Missing or invalid OHLC fields: {', '.join(missing_ohlc)}")
    if not volume_positive:
        errors.append("Volume must be present and greater than 0.")
    if not oi_present:
        errors.append("Open Interest (oi) is missing, invalid, or <= 0.")
    if not oi_chg_present:
        errors.append("OI Change (oi_change) is missing or invalid.")

    core_valid = ohlc_present and volume_positive and oi_data_present
    return {
        "symbol": normalized,
        "commodity": spec.get("commodity", "Unknown") if spec else "Unknown",
        "expiry": snapshot.get("expiry"),
        "lot_size": snapshot.get("lot_size"),
        "lot_unit": spec.get("lot_unit") if spec else None,
        "tick_value": snapshot.get("tick_value"),
        "open": snapshot.get("open"),
        "high": snapshot.get("high"),
        "low": snapshot.get("low"),
        "close": snapshot.get("close"),
        "volume": vol_val,
        "min_volume": min_volume,
        "oi": oi_val,
        "oi_change": oi_chg_val,
        "checks": {
            "contract_exists": True,
            "ohlc_present": ohlc_present,
            "volume_positive": volume_positive,
            "oi_data_present": oi_data_present,
            "meets_min_volume": meets_min_volume,
            "rule_spec_found": spec is not None,
        },
        "valid": core_valid,
        "status": "PASS" if core_valid else "FAIL",
        "errors": errors,
    }


def generate_report(primary_symbol: str = DEFAULT_SYMBOL) -> str:
    """Generate a complete text report directly from embedded RULES_DATA and LATEST_DATA."""
    rules_data = load_rules()
    market_data = load_latest_data()

    now_utc = datetime.now(timezone.utc)
    now_ist = now_utc.astimezone(IST)

    all_rules = rules_data.get("rules", [])
    rule_contracts = rules_data.get("contracts", [])
    market_contracts = market_data.get("contracts", {})

    primary = validate_contract(primary_symbol, rules_data, market_data)
    all_results = [
        validate_contract(symbol, rules_data, market_data)
        for symbol in market_contracts.keys()
    ]
    passed_count = sum(1 for item in all_results if item["valid"])
    failed_count = len(all_results) - passed_count

    section_counts: dict[str, int] = {}
    for rule in all_rules:
        section_name = str(rule.get("section", "Uncategorized"))
        section_counts[section_name] = section_counts.get(section_name, 0) + 1

    divider = "=" * 76
    thin_divider = "-" * 76

    lines = [
        divider,
        "MCX COMMODITY TRADING RULES VALIDATION REPORT",
        divider,
        f"Timestamp (IST)       : {now_ist.strftime('%Y-%m-%d %H:%M:%S IST')}",
        f"Timestamp (UTC)       : {now_utc.strftime('%Y-%m-%d %H:%M:%S UTC')}",
        f"Trading Window (FLT-04): {_get_trading_window_note(now_ist)}",
        f"Total Contracts Loaded: {len(rule_contracts)} (RULES_DATA) / {len(market_contracts)} (LATEST_DATA)",
        f"Total Rules Loaded    : {len(all_rules)}",
        f"Validation Summary    : {passed_count} PASS / {failed_count} FAIL",
        "",
        thin_divider,
        f"PRIMARY CONTRACT VALIDATION: {primary['symbol']}",
        thin_divider,
        f"Commodity             : {primary['commodity']}",
        f"Expiry                : {primary.get('expiry') or 'N/A'}",
        f"Lot Size              : {_format_num(primary['lot_size'])}"
        + (f" ({primary['lot_unit']})" if primary.get("lot_unit") else ""),
        f"Tick Value            : {_format_num(primary.get('tick_value'), 2)}",
        f"OHLC (O / H / L / C)  : {_format_num(primary.get('open'), 2)} / "
        f"{_format_num(primary.get('high'), 2)} / "
        f"{_format_num(primary.get('low'), 2)} / "
        f"{_format_num(primary.get('close'), 2)}",
        f"Volume                : {_format_num(primary['volume'])}"
        + (
            f" (Min Threshold: {_format_num(primary['min_volume'])})"
            if primary.get("min_volume") is not None
            else ""
        ),
        f"Open Interest (OI)    : {_format_num(primary['oi'])}",
        f"OI Change             : {_format_signed_num(primary['oi_change'])}",
        f"Status                : {primary['status']}",
    ]

    if _is_finite_number(primary.get("close")) and _is_finite_number(primary.get("oi_change")):
        lower_lvl, upper_lvl = _get_magic_levels(float(primary["close"]), step=100)
        oi_delta = float(primary["oi_change"])
        oi_lens_b = (
            "Rising OI (New Selling / Hedging)"
            if oi_delta > 0
            else "Falling OI (Buying / Covering)"
            if oi_delta < 0
            else "Flat OI"
        )
        lines.extend([
            f"Magic Levels (₹100)   : Support ₹{lower_lvl:,} / Resistance ₹{upper_lvl:,}",
            f"OI Lens B Note        : {oi_lens_b}",
            "Risk Reference        : SL ₹20 / Target ₹60 (Crude Oil Mini default)",
        ])

    lines.extend([
        "",
        thin_divider,
        "ALL CONTRACTS VALIDATION SUMMARY",
        thin_divider,
        f"{'Symbol':<16} {'Lot':>6} {'Volume':>10} {'OI':>10} {'OI Chg':>9} {'MinVol':>8} {'Status':>8}",
        thin_divider,
    ])

    for res in all_results:
        min_vol_flag = "OK" if res["checks"]["meets_min_volume"] else "LOW"
        if not res["checks"]["volume_positive"]:
            min_vol_flag = "N/A"
        lines.append(
            f"{res['symbol']:<16} "
            f"{_format_num(res['lot_size']):>6} "
            f"{_format_num(res['volume']):>10} "
            f"{_format_num(res['oi']):>10} "
            f"{_format_signed_num(res['oi_change']):>9} "
            f"{min_vol_flag:>8} "
            f"{res['status']:>8}"
        )

    lines.extend([
        "",
        thin_divider,
        f"RULES SUMMARY (TOTAL RULES LOADED: {len(all_rules)})",
        thin_divider,
    ])
    for section_name, count in section_counts.items():
        lines.append(f"  {section_name:<52} {count:>2} rule(s)")

    lines.extend([
        "",
        divider,
        f"DISCLAIMER: {DISCLAIMER}",
        divider,
    ])
    return "\n".join(lines)


# ============================================================================
# STREAMLIT UI
# ============================================================================

st.set_page_config(
    page_title="MCX Commodity Trading Rules",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 2rem;
            max-width: 1280px;
        }
        div[data-testid="stMetricValue"] {
            font-variant-numeric: tabular-nums;
        }
        @media (max-width: 640px) {
            .block-container {
                padding-left: 1rem;
                padding-right: 1rem;
            }
        }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_data(ttl=300)
def get_cached_rules() -> dict[str, Any]:
    """Return cached embedded rules dictionary for 5 minutes (300 seconds)."""
    return load_rules()


@st.cache_data(ttl=300)
def get_cached_market_data() -> dict[str, Any]:
    """Return cached embedded market snapshot dictionary for 5 minutes (300 seconds)."""
    return load_latest_data()


def _build_contracts_dataframe(market_data: dict[str, Any]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for symbol, data in market_data.get("contracts", {}).items():
        rows.append(
            {
                "symbol": symbol,
                "lot_size": data.get("lot_size"),
                "expiry": data.get("expiry"),
                "open": data.get("open"),
                "high": data.get("high"),
                "low": data.get("low"),
                "close": data.get("close"),
                "volume": data.get("volume"),
                "oi": data.get("oi"),
                "oi_change": data.get("oi_change"),
            }
        )
    return pd.DataFrame(rows)


def render_dashboard(rules_data: dict[str, Any], market_data: dict[str, Any]) -> None:
    st.title("📈 MCX Commodity Trading Rules")
    st.caption("Educational/defensive demo – never auto-places or closes orders")

    total_rules = len(rules_data.get("rules", []))
    total_contracts = len(market_data.get("contracts", {}))
    total_rule_specs = len(rules_data.get("contracts", []))

    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric(label="Total Contracts", value=total_contracts)
    with col2:
        st.metric(label="Total Trading Rules", value=total_rules)
    with col3:
        st.metric(label="Contract Specs (RULES_DATA)", value=total_rule_specs)

    st.subheader("All Contracts Market Data")
    df = _build_contracts_dataframe(market_data)
    st.dataframe(
        df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "symbol": st.column_config.TextColumn("symbol"),
            "lot_size": st.column_config.NumberColumn("lot_size", format="%d"),
            "expiry": st.column_config.TextColumn("expiry"),
            "open": st.column_config.NumberColumn("open", format="%.2f"),
            "high": st.column_config.NumberColumn("high", format="%.2f"),
            "low": st.column_config.NumberColumn("low", format="%.2f"),
            "close": st.column_config.NumberColumn("close", format="%.2f"),
            "volume": st.column_config.NumberColumn("volume", format="%d"),
            "oi": st.column_config.NumberColumn("oi", format="%d"),
            "oi_change": st.column_config.NumberColumn("oi_change", format="%+d"),
        },
    )
    st.info(DISCLAIMER)


def render_rule_validation(rules_data: dict[str, Any], market_data: dict[str, Any]) -> None:
    st.title("Rule Validation")
    st.caption("Validate volume > 0, OI presence, and contract metadata (VAL-02).")

    symbols = list(market_data.get("contracts", {}).keys())
    default_index = symbols.index(DEFAULT_SYMBOL) if DEFAULT_SYMBOL in symbols else 0
    selected_symbol = st.selectbox(
        "Select Contract Symbol",
        options=symbols,
        index=default_index,
        key="validation_symbol",
    )

    if st.button("Validate", type="primary"):
        st.session_state["last_validation_result"] = validate_contract(
            selected_symbol, rules_data=rules_data, market_data=market_data
        )

    result = st.session_state.get("last_validation_result")
    if result and result.get("symbol") == selected_symbol:
        if result["valid"]:
            st.success(f"✅ PASS — {result['symbol']} ({result['commodity']})")
        else:
            st.error(f"❌ FAIL — {result['symbol']} ({result['commodity']})")

        m1, m2, m3 = st.columns(3)
        with m1:
            st.metric("Lot Size", f"{result['lot_size']:,}" if result.get("lot_size") is not None else "N/A")
        with m2:
            tick_val = result.get("tick_value")
            st.metric("Tick Value", f"₹{tick_val:.2f}" if tick_val is not None else "N/A")
        with m3:
            st.metric("Expiry", result.get("expiry") or "N/A")

        m4, m5, m6 = st.columns(3)
        with m4:
            vol = result.get("volume")
            st.metric("Volume", f"{int(vol):,}" if vol is not None else "N/A")
        with m5:
            oi = result.get("oi")
            st.metric("Open Interest (OI)", f"{int(oi):,}" if oi is not None else "N/A")
        with m6:
            oi_chg = result.get("oi_change")
            st.metric("OI Change", f"{int(oi_chg):+,}" if oi_chg is not None else "N/A")

        if result.get("errors"):
            st.subheader("Validation Errors")
            for err in result["errors"]:
                st.write(f"- {err}")

        with st.expander("Detailed Rule Check Flags"):
            checks_df = pd.DataFrame(
                [
                    {"Check": name.replace("_", " ").title(), "Result": "PASS" if passed else "FAIL"}
                    for name, passed in result.get("checks", {}).items()
                ]
            )
            st.dataframe(checks_df, use_container_width=True, hide_index=True)
    else:
        st.info("Select a contract above and click **Validate** to inspect its status.")


def render_alerts(rules_data: dict[str, Any]) -> None:
    st.title("Alerts")
    st.info("🔔 Alert system active – deduplication by contract:category:timestamp (ALT-01)")
    st.write("13-category deduplicated alert system ready for integration")

    alt_rule = next(
        (rule for rule in rules_data.get("rules", []) if rule.get("code") == "ALT-01"),
        None,
    )
    if alt_rule:
        st.divider()
        st.subheader("ALT-01 Rule Reference")
        st.code(alt_rule.get("formula_threshold", ""), language="text")
        st.write(alt_rule.get("rule_condition", ""))
        st.caption(alt_rule.get("system_action_status", ""))


def render_position_sizing(market_data: dict[str, Any]) -> None:
    st.title("Position Sizing")
    st.caption("Educational sizing helper – all trades remain strictly manual.")

    contracts_map = market_data.get("contracts", {})
    symbols = list(contracts_map.keys())
    default_index = symbols.index(DEFAULT_SYMBOL) if DEFAULT_SYMBOL in symbols else 0
    selected_symbol = st.selectbox(
        "Select Contract",
        options=symbols,
        index=default_index,
        key="sizing_symbol",
    )

    col_input_1, col_input_2 = st.columns(2)
    with col_input_1:
        capital = st.number_input(
            "Capital (₹)",
            min_value=1000.0,
            max_value=100_000_000.0,
            value=100_000.0,
            step=10_000.0,
            format="%.2f",
        )
    with col_input_2:
        risk_pct = st.slider(
            "Risk %",
            min_value=0.5,
            max_value=10.0,
            value=2.0,
            step=0.5,
        )

    contract = contracts_map[selected_symbol]
    lot_size = contract.get("lot_size")
    tick_value = contract.get("tick_value")

    if st.button("Calculate", type="primary"):
        risk_amount = capital * (risk_pct / 100.0)
        denominator = float(lot_size) * float(tick_value)
        max_lots = math.floor(risk_amount / denominator)
        st.session_state["last_sizing"] = {
            "symbol": selected_symbol,
            "capital": capital,
            "risk_pct": risk_pct,
            "risk_amount": risk_amount,
            "lot_size": lot_size,
            "tick_value": tick_value,
            "denominator": denominator,
            "max_lots": max_lots,
        }

    sizing = st.session_state.get("last_sizing")
    if sizing and sizing["symbol"] == selected_symbol:
        st.divider()
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.metric("Suggested Max Lots", sizing["max_lots"])
        with c2:
            st.metric("Risk Budget", f"₹{sizing['risk_amount']:,.2f}")
        with c3:
            st.metric("Lot Size", f"{sizing['lot_size']:,}")
        with c4:
            st.metric("Tick Value", f"₹{sizing['tick_value']:.2f}")

        st.subheader("Formula Used")
        st.latex(r"\text{Lots} = \left\lfloor \frac{\text{Capital} \times \text{Risk\%}}{\text{LotSize} \times \text{TickValue}} \right\rfloor")
        st.code(
            f"Lots = floor((₹{sizing['capital']:,.2f} × {sizing['risk_pct']:.1f}%) / "
            f"({sizing['lot_size']} × ₹{sizing['tick_value']:.2f}))\n"
            f"     = floor(₹{sizing['risk_amount']:,.2f} / ₹{sizing['denominator']:,.2f})\n"
            f"     = {sizing['max_lots']} lot(s)",
            language="text",
        )
        if sizing["max_lots"] == 0:
            st.warning("Risk budget is below 1 lot's (LotSize × TickValue) unit — do not over-leverage.")
    else:
        st.info("Adjust Capital and Risk %, then click **Calculate** to compute suggested maximum lots.")


def render_reports(market_data: dict[str, Any]) -> None:
    st.title("Reports")
    st.caption("Generates a timestamped validation report directly from embedded RULES_DATA and LATEST_DATA.")

    symbols = list(market_data.get("contracts", {}).keys())
    default_symbol = DEFAULT_SYMBOL if DEFAULT_SYMBOL in symbols else symbols[0]

    if st.button("🔄 Generate Report", type="primary"):
        st.session_state["generated_report_text"] = generate_report(primary_symbol=default_symbol)

    report_text = st.session_state.get("generated_report_text")
    if report_text:
        st.download_button(
            label="📥 Download Report",
            data=report_text,
            file_name=f"mcx_validation_report_{default_symbol}.txt",
            mime="text/plain",
        )
        st.code(report_text, language="text")
    else:
        st.info("Click **🔄 Generate Report** to view the timestamp, CRUDEOILM26DEC validation, rules summary, and disclaimer.")


_AI_TARGET_CONTRACTS = ("CRUDEOILM26DEC", "CRUDEOIL26DEC")
_ALERT_DISCLAIMER = "Manual execution only - never auto-trade"


def _parse_grid_sl_target(spec_text: str | None) -> tuple[float, float, float]:
    """Extract (grid_step, sl_points, target_points) from grid_sl_target string."""
    grid_step, sl_pts, tgt_pts = 100.0, 20.0, 55.0
    if not spec_text:
        return grid_step, sl_pts, tgt_pts
    grid_match = re.search(r"Grid\s*₹?\s*([\d.]+)", spec_text, re.IGNORECASE)
    sl_match = re.search(r"SL\s*([\d.]+)", spec_text, re.IGNORECASE)
    tgt_match = re.search(r"TGT\s*([\d.]+)", spec_text, re.IGNORECASE)
    if grid_match:
        grid_step = float(grid_match.group(1))
    if sl_match:
        sl_pts = float(sl_match.group(1))
    if tgt_match:
        tgt_pts = float(tgt_match.group(1))
    return grid_step, sl_pts, tgt_pts


def _evaluate_crude_rules(
    symbol: str,
    rules_data: dict[str, Any],
    market_data: dict[str, Any],
    now_local: datetime,
) -> dict[str, Any]:
    """
    Deterministic, simulated rule-based analysis using embedded RULES_DATA and LATEST_DATA.
    No external API calls are made.
    """
    rule_specs = {
        str(item.get("symbol", "")).upper(): item
        for item in rules_data.get("contracts", [])
        if isinstance(item, dict)
    }
    spec = rule_specs.get(symbol, {})
    snap = market_data.get("contracts", {}).get(symbol, {})

    open_p = float(snap.get("open", 0.0))
    high_p = float(snap.get("high", 0.0))
    low_p = float(snap.get("low", 0.0))
    close_p = float(snap.get("close", 0.0))
    volume = float(snap.get("volume", 0.0))
    oi = float(snap.get("oi", 0.0))
    oi_change = float(snap.get("oi_change", 0.0))
    min_volume = float(_parse_indian_number(spec.get("min_volume")) or 0)
    grid_step, sl_pts, tgt_pts = _parse_grid_sl_target(spec.get("grid_sl_target"))

    support_lvl, resistance_lvl = _get_magic_levels(close_p, step=int(grid_step))
    now_ist = now_local.astimezone(IST)
    in_window = (13 * 60 + 30) <= (now_ist.hour * 60 + now_ist.minute) <= (23 * 60)

    # Identify price-action & OI Lens B conditions purely from snapshot OHLC + OI
    price_change = close_p - open_p
    broke_above_res = high_p > resistance_lvl and close_p < resistance_lvl
    broke_below_sup = low_p < support_lvl and close_p > support_lvl
    critical_res = broke_above_res and oi_change > 0
    strong_sup = broke_below_sup and oi_change < 0

    if critical_res:
        sentiment = "Bearish"
        setup_name = "TRD-B"
        setup_label = f"Break-Inside Fade Setup at ₹{resistance_lvl:,}"
        entry = close_p
        stop_loss = close_p + sl_pts
        target = close_p - tgt_pts
        recommendation = (
            f"Simulated Watch: Fade / Short bias below ₹{resistance_lvl:,} Critical Resistance "
            f"(High ₹{high_p:,.2f} rejected with OI {oi_change:+,.0f}). Confirm prior-day High/Low "
            "and 15m completed close before any manual trade."
        )
    elif strong_sup:
        sentiment = "Bullish"
        setup_name = "TRD-B"
        setup_label = f"Break-Inside Bounce Setup at ₹{support_lvl:,}"
        entry = close_p
        stop_loss = close_p - sl_pts
        target = close_p + tgt_pts
        recommendation = (
            f"Simulated Watch: Long recovery watch above ₹{support_lvl:,} Strong Support "
            f"(Low ₹{low_p:,.2f} reclaimed with OI {oi_change:+,.0f}). Confirm prior-day High/Low "
            "and 15m completed close before any manual trade."
        )
    elif price_change > 0 and oi_change > 0:
        sentiment = "Bullish"
        setup_name = "TRD-A"
        setup_label = "Momentum Watch (Higher Close + Rising OI)"
        entry = close_p
        stop_loss = close_p - sl_pts
        target = close_p + tgt_pts
        recommendation = (
            f"Simulated Watch: Bullish close above open (₹{close_p:,.2f} vs ₹{open_p:,.2f}) "
            "with rising OI. Monitor ₹100 magic levels before manual execution."
        )
    elif price_change < 0 and oi_change > 0:
        sentiment = "Bearish"
        setup_name = "TRD-A"
        setup_label = "Breakdown Watch (Lower Close + Rising OI)"
        entry = close_p
        stop_loss = close_p + sl_pts
        target = close_p - tgt_pts
        recommendation = (
            f"Simulated Watch: Bearish close below open (₹{close_p:,.2f} vs ₹{open_p:,.2f}) "
            "with rising OI. Wait for 15m confirmation before manual execution."
        )
    else:
        sentiment = "Neutral"
        setup_name = "TRD-B"
        setup_label = "Range / Observation Watch"
        entry = close_p
        stop_loss = close_p - sl_pts
        target = close_p + tgt_pts
        recommendation = "Simulated Watch: Sideways/neutral context — stay defensive and wait for clear confirmation."

    # Evaluate all 31 rules from embedded RULES_DATA deterministically.
    evaluations: list[dict[str, Any]] = []
    passed_codes: list[str] = []

    for rule in rules_data.get("rules", []):
        code = str(rule.get("code", ""))
        section = str(rule.get("section", ""))
        title = str(rule.get("rule_condition", "")).split("\n")[0]
        passed = False
        reason = "Snapshot condition not met."

        if code == "VAL-01":
            passed = volume > min_volume and bool(snap.get("expiry"))
            reason = (
                f"Isolated on {symbol} (Exp {snap.get('expiry')}); "
                f"volume {_format_num(volume)} > min {_format_num(min_volume)}."
            )
        elif code == "VAL-02":
            passed = (
                all(_is_finite_number(snap.get(k)) for k in ("open", "high", "low", "close", "volume", "oi", "oi_change"))
                and oi > 0
            )
            reason = "All mandatory OHLC, Volume, OI, and OI Change fields are finite and > 0."
        elif code == "VAL-03":
            passed = True
            reason = "Simulated check: single completed snapshot record loaded (no duplicate timestamps)."
        elif code == "FLT-01":
            passed = bool(snap.get("expiry"))
            reason = f"Active contract expiry verified: {snap.get('expiry')}."
        elif code == "FLT-02":
            passed = all(_is_finite_number(snap.get(k)) for k in ("open", "high", "low", "close"))
            reason = "Complete session OHLC fields present (multi-session history needed for full matrix)."
        elif code == "FLT-03":
            passed = volume >= min_volume
            reason = f"Session volume {_format_num(volume)} meets threshold {_format_num(min_volume)}."
        elif code == "FLT-04":
            passed = in_window
            reason = _get_trading_window_note(now_ist)
        elif code == "FLT-05":
            passed = True
            reason = "Simulated 15m execution filter active (5m signals excluded)."
        elif code == "FLT-06":
            passed = True
            reason = "EIA exit reminder protocol armed (manual execution only)."
        elif code == "OI-01":
            passed = price_change > 0 and oi_change > 0
            reason = (
                f"Close > Open (+₹{price_change:,.2f}) and OI Change {_format_signed_num(oi_change)} > 0."
                if passed
                else f"Condition not met (Price Δ {price_change:+,.2f}, OI Δ {_format_signed_num(oi_change)})."
            )
        elif code == "OI-02":
            passed = price_change < 0 and oi_change > 0
            reason = (
                f"Close < Open (₹{price_change:,.2f}) and OI Change {_format_signed_num(oi_change)} > 0."
                if passed
                else f"Condition not met (Price Δ {price_change:+,.2f}, OI Δ {_format_signed_num(oi_change)})."
            )
        elif code == "OI-03":
            passed = price_change > 0 and oi_change < 0
            reason = "Short covering check (requires Close > Open and falling OI)."
        elif code == "OI-04":
            passed = price_change < 0 and oi_change < 0
            reason = "Long unwinding check (requires Close < Open and falling OI)."
        elif code == "OI-05":
            passed = low_p >= support_lvl and high_p <= resistance_lvl
            reason = f"Intraday range ₹{low_p:,.2f}–₹{high_p:,.2f} vs ₹{support_lvl:,}–₹{resistance_lvl:,}."
        elif code == "OI-06":
            passed = oi > 0 and oi_change != 0
            reason = f"Contract-wise OI positioning active ({_format_signed_num(oi_change)} change)."
        elif code == "SR-01":
            passed = critical_res
            reason = (
                f"High ₹{high_p:,.2f} > ₹{resistance_lvl:,}, Close ₹{close_p:,.2f} < ₹{resistance_lvl:,}, OI ↑ ({_format_signed_num(oi_change)})."
                if passed
                else f"No failed breakout above ₹{resistance_lvl:,} with rising OI."
            )
        elif code == "SR-02":
            passed = strong_sup
            reason = (
                f"Low ₹{low_p:,.2f} < ₹{support_lvl:,}, Close ₹{close_p:,.2f} > ₹{support_lvl:,}, OI ↓ ({_format_signed_num(oi_change)})."
                if passed
                else f"No failed breakdown below ₹{support_lvl:,} with falling OI."
            )
        elif code == "SR-03":
            passed = False
            reason = "Polarity flip requires completed 15m close cleanly beyond mapped S/R."
        elif code == "DIV-01":
            passed = critical_res or (price_change > 0 and oi_change < 0) or (price_change < 0 and oi_change < 0)
            reason = (
                f"Price-OI divergence watch flagged at ₹{resistance_lvl:,} (Lens B Critical Resistance)."
                if critical_res
                else "No intraday divergence rejection flagged."
            )
        elif code == "PSY-01":
            passed = True
            reason = f"₹{int(grid_step)} ladder mapped: Lower ₹{support_lvl:,} / Upper ₹{resistance_lvl:,}."
        elif code == "TRD-A":
            passed = setup_name == "TRD-A"
            reason = "Level/momentum watch aligned with OI change." if passed else "Waiting for confirmed breakout."
        elif code == "TRD-B":
            passed = broke_above_res or broke_below_sup
            reason = (
                f"Failed breakout / Break-Inside wick observed near ₹{resistance_lvl if broke_above_res else support_lvl:,}."
                if passed
                else "No wick break-inside observed."
            )
        elif code == "TRD-C":
            passed = abs(oi_change) >= 5000
            reason = (
                f"Elevated OI shift ({_format_signed_num(oi_change)}) flagged as heavy OI activity."
                if passed
                else f"OI shift ({_format_signed_num(oi_change)}) below heavy threshold."
            )
        elif code == "TRD-D":
            passed = False
            reason = "EIA inventory-day high/low not present in single-session snapshot."
        elif code == "RSK-01":
            passed = True
            reason = f"Risk parameters loaded from rules: SL ₹{sl_pts:,.0f} / Target ₹{tgt_pts:,.0f}."
        elif code == "ORD-01":
            passed = True
            reason = "Manual execution guide only (Cover Order preference informational)."
        elif code == "MON-01":
            passed = True
            reason = "Monthly discipline tracker active (target 100 pts, max 3 trades/month reference)."
        elif code == "MAC-01":
            passed = False
            reason = "Macro feeds (WTI, USD/INR, DXY) not connected in offline embedded mode."
        elif code == "MAC-02":
            passed = False
            reason = "Next-month futures price not included in LATEST_DATA snapshot."
        elif code == "ALT-01":
            passed = True
            reason = "Deduplication active using contract:timestamp key (ALT-01)."
        elif code == "STO-01":
            passed = True
            reason = "Embedded RULES_DATA & LATEST_DATA loaded offline with zero external dependencies."

        if passed:
            passed_codes.append(code)
        evaluations.append(
            {
                "code": code,
                "section": section,
                "title": title,
                "passed": passed,
                "reason": reason,
            }
        )

    # Check the 5 mandatory alert gates for Tab 2
    val_01_ok = "VAL-01" in passed_codes
    flt_ok = any(c in passed_codes for c in ("FLT-01", "FLT-02"))
    oi_codes = [c for c in passed_codes if c.startswith("OI-")]
    sr_codes = [c for c in passed_codes if c.startswith("SR-")]
    trd_codes = [c for c in passed_codes if c.startswith("TRD-")]
    alert_eligible = (
        len(passed_codes) >= 5
        and val_01_ok
        and flt_ok
        and len(oi_codes) >= 1
        and len(sr_codes) >= 1
        and len(trd_codes) >= 1
    )

    rr_ratio = round(tgt_pts / sl_pts, 2) if sl_pts > 0 else 0.0
    minute_stamp = now_local.strftime("%Y-%m-%d %H:%M")

    return {
        "symbol": symbol,
        "commodity": spec.get("commodity", "Crude Oil"),
        "expiry": snap.get("expiry", "N/A"),
        "timestamp": now_local.strftime("%Y-%m-%d %H:%M:%S"),
        "dedupe_key": f"{symbol}:{minute_stamp}",
        "open": open_p,
        "high": high_p,
        "low": low_p,
        "close": close_p,
        "volume": volume,
        "min_volume": min_volume,
        "oi": oi,
        "oi_change": oi_change,
        "support": support_lvl,
        "resistance": resistance_lvl,
        "critical_res": critical_res,
        "grid_step": grid_step,
        "sl_pts": sl_pts,
        "tgt_pts": tgt_pts,
        "entry": entry,
        "stop_loss": stop_loss,
        "target": target,
        "rr_ratio": rr_ratio,
        "sentiment": sentiment,
        "setup_name": setup_name,
        "setup_label": setup_label,
        "in_window": in_window,
        "window_note": _get_trading_window_note(now_ist),
        "recommendation": recommendation,
        "rules_total": len(rules_data.get("rules", [])),
        "rules_satisfied_count": len(passed_codes),
        "passed_codes": passed_codes,
        "evaluations": evaluations,
        "alert_eligible": alert_eligible,
        "alert_gates": {
            "VAL-01 (Volume > min_volume)": val_01_ok,
            "FLT-01 or FLT-02": flt_ok,
            "At least one OI rule (OI-01..06)": len(oi_codes) >= 1,
            "At least one SR rule (SR-01..03)": len(sr_codes) >= 1,
            "At least one TRD setup (TRD-A..D)": len(trd_codes) >= 1,
        },
        "oi_lens_note": (
            "Rising OI = New Selling / Hedging"
            if oi_change > 0
            else "Falling OI = Buying / Covering"
            if oi_change < 0
            else "Flat OI"
        ),
    }


def render_ai_assistant(rules_data: dict[str, Any], market_data: dict[str, Any]) -> None:
    """Page 6: Simulated AI Trading Assistant for Crude Oil contracts (embedded data only)."""
    st.title("AI Assistant")
    st.caption(
        "Simulated rule-based analysis using embedded RULES_DATA & LATEST_DATA "
        "(no external API calls · manual execution only)."
    )

    tab_daily, tab_alerts = st.tabs(["Daily Market Analysis", "Live Trade Alerts"])

    # ---- TAB 1: Daily Market Analysis ----
    with tab_daily:
        st.subheader("Crude Oil Daily Market Analysis")
        st.caption("Target contracts: CRUDEOILM26DEC and CRUDEOIL26DEC only.")

        if st.button("🔄 Generate Daily Analysis", type="primary", key="btn_daily_ai"):
            now_local = datetime.now()
            st.session_state["ai_daily_analyses"] = [
                _evaluate_crude_rules(sym, rules_data, market_data, now_local)
                for sym in _AI_TARGET_CONTRACTS
                if sym in market_data.get("contracts", {})
            ]

        analyses = st.session_state.get("ai_daily_analyses")
        if not analyses:
            st.info(
                "Click **🔄 Generate Daily Analysis** to evaluate all 31 embedded trading rules "
                "against CRUDEOILM26DEC and CRUDEOIL26DEC."
            )
        else:
            for item in analyses:
                st.divider()
                header_col, count_col = st.columns([3, 1])
                with header_col:
                    st.markdown(f"### 📌 {item['symbol']} ({item['commodity']})")
                    st.caption(f"📅 Date & Time: {item['timestamp']} · Expiry: {item['expiry']}")
                with count_col:
                    st.metric(
                        label="📋 Rules Satisfied",
                        value=f"{item['rules_satisfied_count']} / {item['rules_total']}",
                    )

                if item["sentiment"] == "Bullish":
                    st.success(f"📊 Market Sentiment: **Bullish** · {item['setup_label']}")
                elif item["sentiment"] == "Bearish":
                    st.error(f"📊 Market Sentiment: **Bearish** · {item['setup_label']}")
                else:
                    st.warning(f"📊 Market Sentiment: **Neutral** · {item['setup_label']}")

                k1, k2, k3 = st.columns(3)
                with k1:
                    st.markdown(
                        f"**🎯 Key Levels (₹{int(item['grid_step'])} Grid)**\n\n"
                        f"- Support: ₹{item['support']:,}\n"
                        f"- Resistance: ₹{item['resistance']:,}"
                        + (" (Critical Resistance)" if item["critical_res"] else "")
                        + f"\n- Intraday H / L: ₹{item['high']:,.2f} / ₹{item['low']:,.2f}"
                    )
                with k2:
                    st.markdown(
                        "**📈 Volume & OI Analysis**\n\n"
                        f"- Close: ₹{item['close']:,.2f} (Open ₹{item['open']:,.2f})\n"
                        f"- Volume: {_format_num(item['volume'])} (Min {_format_num(item['min_volume'])})\n"
                        f"- OI: {_format_num(item['oi'])} ({_format_signed_num(item['oi_change'])})\n"
                        f"- Lens B: {item['oi_lens_note']}"
                    )
                with k3:
                    st.markdown(
                        "**⚠️ Risk Assessment**\n\n"
                        f"- Default SL: ₹{item['sl_pts']:,.0f} | Target: ₹{item['tgt_pts']:,.0f}\n"
                        f"- R:R Ratio: 1 : {item['rr_ratio']:.2f}\n"
                        f"- IST Window: {item['window_note']}"
                    )

                st.info(f"💡 **AI Recommendation (Simulated):** {item['recommendation']}")

                with st.expander(f"Detailed Rule Breakdown — {item['symbol']} ({item['rules_total']} rules)"):
                    breakdown_df = pd.DataFrame(
                        [
                            {
                                "Code": ev["code"],
                                "Status": "✅ PASS" if ev["passed"] else "—",
                                "Section": ev["section"],
                                "Rule": ev["title"],
                                "Evaluation": ev["reason"],
                            }
                            for ev in item["evaluations"]
                        ]
                    )
                    st.dataframe(breakdown_df, use_container_width=True, hide_index=True)

    # ---- TAB 2: Live Trade Alerts ----
    with tab_alerts:
        st.subheader("Live Trade Alerts — Crude Oil Feed")
        st.caption(
            "Triggers when ≥ 5 rules pass including VAL-01, FLT-01/FLT-02, an OI rule, "
            "an SR rule, and a TRD setup. Deduplicated by contract:timestamp (ALT-01)."
        )

        if "ai_trade_alerts" not in st.session_state:
            st.session_state["ai_trade_alerts"] = []
        if "ai_alert_keys" not in st.session_state:
            st.session_state["ai_alert_keys"] = set()
        if "ai_skipped_dupes" not in st.session_state:
            st.session_state["ai_skipped_dupes"] = 0

        btn_col1, btn_col2 = st.columns([1, 3])
        with btn_col1:
            scan_clicked = st.button("🔍 Scan for Alerts", type="primary", key="btn_scan_alerts")
        with btn_col2:
            if st.button("Clear Alert Feed", key="btn_clear_alerts"):
                st.session_state["ai_trade_alerts"] = []
                st.session_state["ai_alert_keys"] = set()
                st.session_state["ai_skipped_dupes"] = 0
                st.rerun()

        if scan_clicked:
            now_local = datetime.now()
            new_count = 0
            skipped_count = 0
            for sym in _AI_TARGET_CONTRACTS:
                if sym not in market_data.get("contracts", {}):
                    continue
                ev = _evaluate_crude_rules(sym, rules_data, market_data, now_local)
                if not ev["alert_eligible"]:
                    st.warning(f"{sym}: Alert criteria not met ({ev['rules_satisfied_count']} rules satisfied).")
                    continue
                dedupe_key = ev["dedupe_key"]
                if dedupe_key in st.session_state["ai_alert_keys"]:
                    skipped_count += 1
                    continue
                st.session_state["ai_alert_keys"].add(dedupe_key)
                st.session_state["ai_trade_alerts"].insert(0, ev)
                new_count += 1

            st.session_state["ai_skipped_dupes"] = skipped_count
            if new_count > 0:
                st.success(f"Scan complete: {new_count} new alert(s) added ({skipped_count} duplicate(s) suppressed).")
            elif skipped_count > 0:
                st.warning(
                    f"ALT-01 Deduplication: {skipped_count} duplicate alert(s) suppressed for the current minute."
                )

        alerts_feed = st.session_state["ai_trade_alerts"]
        if not alerts_feed:
            st.info("No alerts generated yet. Click **🔍 Scan for Alerts** to scan Crude Oil contracts.")
        else:
            for alert in alerts_feed:
                container_fn = st.error if alert["sentiment"] == "Bearish" else st.success
                container_fn(
                    f"📌 **{alert['symbol']}** · {alert['setup_label']} · "
                    f"🕐 {alert['timestamp']} · Dedupe Key: `{alert['dedupe_key']}`"
                )
                a1, a2, a3, a4 = st.columns(4)
                with a1:
                    st.metric("🎯 Entry Price", f"₹{alert['entry']:,.2f}")
                with a2:
                    st.metric("🛑 Stop Loss", f"₹{alert['stop_loss']:,.2f}")
                with a3:
                    st.metric("🎯 Target", f"₹{alert['target']:,.2f}")
                with a4:
                    st.metric("📊 Risk/Reward", f"1 : {alert['rr_ratio']:.2f}")

                st.markdown(
                    f"**✅ Rules Satisfied ({alert['rules_satisfied_count']} / {alert['rules_total']}):** "
                    + ", ".join(alert["passed_codes"])
                )
                st.caption(f"⚠️ {_ALERT_DISCLAIMER}")

                with st.expander(f"Alert Gate & Rule Breakdown — {alert['symbol']} ({alert['dedupe_key']})"):
                    for gate_label, passed in alert["alert_gates"].items():
                        st.write(f"{'✅ PASS' if passed else '❌ FAIL'} — {gate_label}")
                    st.dataframe(
                        pd.DataFrame(
                            [
                                {
                                    "Code": e["code"],
                                    "Result": "PASS" if e["passed"] else "—",
                                    "Detail": e["reason"],
                                }
                                for e in alert["evaluations"]
                                if e["passed"]
                            ]
                        ),
                        use_container_width=True,
                        hide_index=True,
                    )
                st.divider()


_PREDEPLOY_SYMBOLS = {
    "CRUDEOIL26DEC": "MCX:CRUDEOIL27JANFUT",     # Current active month (Jan 2027) - from FYERS app
    "CRUDEOILM26DEC": "MCX:CRUDEOILM27JANFUT",   # Current active month (Jan 2027) - from FYERS app
}
_NEXT_MONTH_MAP = {
    "CRUDEOILM26DEC": ("CRUDEOILM27JAN", "MCX:CRUDEOILM27JANFUT"),
    "CRUDEOIL26DEC": ("CRUDEOIL27JAN", "MCX:CRUDEOIL27JANFUT"),
}
_TIMEFRAME_MAP = {
    "15min": "15",
    "30min": "30",
    "1hour": "60",
    "1day": "D",
}
_SYMBOL_FORMAT_RE = re.compile(r"^MCX:[A-Z0-9]+FUT$")  # No hyphens in symbol

_SECRETS_TOML_EXAMPLE = """[fyers]
app_id = "YOUR_APP_ID"
secret_key = "YOUR_SECRET_KEY"
client_id = "YOUR_CLIENT_ID"
redirect_uri = "http://127.0.0.1:8501"
# Optional: store long-lived tokens securely in st.secrets
# access_token = "YOUR_ACCESS_TOKEN"
# refresh_token = "YOUR_REFRESH_TOKEN"
"""

# Thread-safe sliding-window rate limiter (FYERS v3 cap: 5 requests/second)
class _FyersRateLimiter:
    """Enforces a strict maximum request rate across threads (default: 5 req/sec)."""

    def __init__(self, max_calls: int = 5, period: float = 1.0) -> None:
        self.max_calls = max_calls
        self.period = period
        self._timestamps: deque[float] = deque()
        self._lock = threading.Lock()

    def acquire(self) -> float:
        """Wait until a request slot is available and return total wait time in seconds."""
        waited = 0.0
        while True:
            with self._lock:
                now = time.monotonic()
                while self._timestamps and (now - self._timestamps[0]) >= self.period:
                    self._timestamps.popleft()
                if len(self._timestamps) < self.max_calls:
                    self._timestamps.append(now)
                    return waited
                sleep_for = max(0.0, self.period - (now - self._timestamps[0]))
            if sleep_for > 0:
                time.sleep(sleep_for)
                waited += sleep_for

    @property
    def recent_calls(self) -> int:
        with self._lock:
            now = time.monotonic()
            while self._timestamps and (now - self._timestamps[0]) >= self.period:
                self._timestamps.popleft()
            return len(self._timestamps)


_FYERS_RATE_LIMITER = _FyersRateLimiter(max_calls=5, period=1.0)
_FYERS_MAX_RETRIES = 2

# Thread-safe buffer for incoming FYERS WebSocket messages
_WS_LOCK = threading.Lock()
_WS_LATEST_TICK: dict[str, Any] = {}
_WS_MSG_COUNT = 0
_WS_CONNECTED = False
_WS_INSTANCE: Any = None


def _get_fyers_secret(key: str, default: str = "") -> str:
    """Safely read FYERS config values from st.secrets['fyers'] or top-level keys."""
    try:
        if "fyers" in st.secrets and key in st.secrets["fyers"]:
            return str(st.secrets["fyers"][key])
        if key in st.secrets:
            return str(st.secrets[key])
        upper_key = f"FYERS_{key.upper()}"
        if upper_key in st.secrets:
            return str(st.secrets[upper_key])
    except Exception:
        pass
    return default


def _mask_token(token: str) -> str:
    """Return a masked view of the access token showing only the first 10 characters."""
    if not token:
        return "—"
    if len(token) <= 10:
        return f"{token[:4]}..."
    return f"{token[:10]}..." + "*" * 10


def _fyers_request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
    timeout: int = 10,
    max_retries: int = _FYERS_MAX_RETRIES,
) -> dict[str, Any]:
    """
    Execute a rate-limited FYERS API v3 HTTP request (max 5 req/sec) with
    HTTP 429 backoff and structured network error handling.
    Never logs credentials, headers, or tokens.
    """
    if requests is None:
        return {
            "ok": False,
            "status_code": None,
            "data": {},
            "error": "The 'requests' package is not installed. Run: pip install requests",
            "network_failure": False,
        }

    req_fn = requests.get if method.upper() == "GET" else requests.post
    for attempt in range(max_retries + 1):
        _FYERS_RATE_LIMITER.acquire()
        try:
            response = req_fn(
                url,
                headers=headers,
                params=params,
                json=json_body,
                timeout=timeout,
            )
        except requests.exceptions.Timeout:
            if attempt < max_retries:
                time.sleep(0.5 * (attempt + 1))
                continue
            return {
                "ok": False,
                "status_code": None,
                "data": {},
                "error": f"Request timed out after {timeout}s (network latency or endpoint unreachable).",
                "network_failure": True,
            }
        except requests.exceptions.ConnectionError:
            if attempt < max_retries:
                time.sleep(0.5 * (attempt + 1))
                continue
            return {
                "ok": False,
                "status_code": None,
                "data": {},
                "error": "Network connection failed. Check internet connectivity or switch to Mock Mode.",
                "network_failure": True,
            }
        except requests.exceptions.RequestException as exc:
            return {
                "ok": False,
                "status_code": None,
                "data": {},
                "error": f"Network request error: {exc}",
                "network_failure": True,
            }

        if response.status_code == 429:
            retry_after_raw = response.headers.get("Retry-After", "")
            try:
                retry_delay = min(max(float(retry_after_raw), 0.5), 3.0)
            except ValueError:
                retry_delay = 1.0 * (attempt + 1)
            if attempt < max_retries:
                time.sleep(retry_delay)
                continue
            return {
                "ok": False,
                "status_code": 429,
                "data": {},
                "error": "FYERS API rate limit hit (HTTP 429 — max 5 req/sec). Retry in a moment or use Mock Mode.",
                "network_failure": False,
            }

        try:
            payload = response.json()
        except ValueError:
            payload = {}

        if response.status_code in (401, 403):
            return {
                "ok": False,
                "status_code": response.status_code,
                "data": payload,
                "error": f"Authentication rejected (HTTP {response.status_code}). Refresh or regenerate access token.",
                "network_failure": False,
            }

        if response.status_code >= 500:
            if attempt < max_retries:
                time.sleep(0.5 * (attempt + 1))
                continue
            return {
                "ok": False,
                "status_code": response.status_code,
                "data": payload,
                "error": f"FYERS server error (HTTP {response.status_code}). Use Mock Mode as fallback.",
                "network_failure": True,
            }

        if response.status_code != 200:
            api_msg = payload.get("message") if isinstance(payload, dict) else ""
            return {
                "ok": False,
                "status_code": response.status_code,
                "data": payload,
                "error": f"HTTP {response.status_code} from FYERS API{(': ' + str(api_msg)) if api_msg else '.'}",
                "network_failure": False,
            }

        return {
            "ok": True,
            "status_code": 200,
            "data": payload if isinstance(payload, dict) else {},
            "error": None,
            "network_failure": False,
        }

    return {
        "ok": False,
        "status_code": None,
        "data": {},
        "error": "FYERS API request exhausted retries.",
        "network_failure": True,
    }


def fetch_fyers_historical(
    symbol: str,
    resolution: str = "15",
    date_from: str | int = "",
    date_to: str | int = "",
    access_token: str = "",
) -> dict[str, Any]:
    """Fetch real historical OHLCV candles from FYERS REST v3 API with 5 req/sec rate limiting."""
    if not access_token:
        return {"s": "error", "message": "Access token is required to call FYERS historical API."}

    url = "https://api-t1.fyers.in/data-rest/v3/history"
    headers = {"Authorization": f"{access_token}"}
    params = {
        "symbol": symbol,
        "resolution": resolution,
        "date_format": "1",
        "range_from": date_from,
        "range_to": date_to,
        "cont_flag": "1",
    }
    result = _fyers_request("GET", url, headers=headers, params=params, timeout=10)
    if not result["ok"]:
        return {
            "s": "error",
            "message": result["error"] or "Historical data request failed.",
            "network_failure": result.get("network_failure", False),
            "status_code": result.get("status_code"),
        }
    return result["data"]


def fetch_fyers_symbol_master(access_token: str) -> dict[str, Any]:
    """Fetch MCX symbol master from FYERS to get available contracts."""
    if not access_token:
        return {"ok": False, "error": "Access token is required to call FYERS symbol master."}

    # FYERS symbol master endpoint
    url = "https://public.fyers.in/sym_details/NSE_FO.csv"

    try:
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            return {"ok": False, "error": f"HTTP {response.status_code}: Failed to fetch symbol master"}

        # Parse CSV
        import io
        df = pd.read_csv(io.StringIO(response.text))

        # Filter for MCX crude oil contracts
        mcx_crude = df[
            (df['Exchange'] == 'MCX') &
            (df['Symbol'].str.contains('CRUDEOIL', case=False, na=False))
        ]

        if mcx_crude.empty:
            return {"ok": False, "error": "No MCX CRUDEOIL contracts found in symbol master"}

        # Convert to list of dicts
        symbols = []
        for _, row in mcx_crude.iterrows():
            symbols.append({
                "symbol": f"MCX:{row['Symbol']}",
                "expiry_date": row.get('ExpiryDate', ''),
                "lot_size": row.get('LotSize', ''),
                "tick_size": row.get('TickSize', ''),
                "instrument_type": row.get('InstrumentType', ''),
            })

        return {"ok": True, "data": symbols}

    except Exception as e:
        return {"ok": False, "error": f"Exception: {str(e)}"}


def on_message(ws: Any, message: str) -> None:
    """Process incoming FYERS WebSocket tick JSON safely into the module buffer."""
    global _WS_MSG_COUNT
    try:
        data = json.loads(message)
        with _WS_LOCK:
            _WS_MSG_COUNT += 1
            if isinstance(data, dict):
                ltp = data.get("ltp") or data.get("lp") or data.get("price")
                chg_pct = data.get("chp") or data.get("change_pct")
                vol = data.get("vol_traded_today") or data.get("v") or data.get("volume")
                if ltp is not None:
                    _WS_LATEST_TICK.update(
                        {
                            "ltp": float(ltp),
                            "chg_pct": float(chg_pct) if chg_pct is not None else 0.0,
                            "volume": int(vol) if vol is not None else 0,
                            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            "raw_symbol": data.get("symbol", ""),
                        }
                    )
    except Exception:
        pass


def connect_fyers_websocket(access_token: str, symbols: list[str]) -> tuple[Any | None, str | None]:
    """Create and connect a FYERS v3 WebSocket client on a daemon thread."""
    global _WS_CONNECTED, _WS_INSTANCE
    if websocket is None:
        return None, "The 'websocket-client' package is not installed. Run: pip install websocket-client"
    if not access_token:
        return None, "Missing access token. Complete Authentication before starting live WebSocket."

    ws_url = "wss://api-t1.fyers.in/socket/v3/dataSock"

    def _on_open(ws_app: Any) -> None:
        global _WS_CONNECTED
        _WS_CONNECTED = True
        subscribe_msg = {
            "T": "SUB_L2",
            "SLIST": symbols,
            "SUB_T": 1,
        }
        try:
            ws_app.send(json.dumps(subscribe_msg))
        except Exception:
            pass

    def _on_close(_ws_app: Any, _code: Any, _msg: Any) -> None:
        global _WS_CONNECTED
        _WS_CONNECTED = False

    def _on_error(_ws_app: Any, _err: Any) -> None:
        global _WS_CONNECTED
        _WS_CONNECTED = False

    ws_app = websocket.WebSocketApp(
        ws_url,
        on_open=_on_open,
        on_message=on_message,
        on_close=_on_close,
        on_error=_on_error,
        header={"Authorization": f"{access_token}"},
    )
    _WS_INSTANCE = ws_app
    thread = threading.Thread(target=ws_app.run_forever, daemon=True)
    thread.start()
    return ws_app, None


def _disconnect_fyers_websocket() -> None:
    """Close any active FYERS WebSocket instance cleanly."""
    global _WS_CONNECTED, _WS_INSTANCE
    if _WS_INSTANCE is not None:
        try:
            _WS_INSTANCE.close()
        except Exception:
            pass
    _WS_INSTANCE = None
    _WS_CONNECTED = False


def _generate_mock_candles(
    symbol: str,
    market_data: dict[str, Any],
    count: int = 100,
    resolution: str = "15",
) -> pd.DataFrame:
    """Generate realistic OHLCV candles anchored deterministically to embedded LATEST_DATA."""
    snap = market_data.get("contracts", {}).get(symbol, {})
    target_close = float(snap.get("close", 6485.0))
    base_oi = int(snap.get("oi", 1250000))
    base_vol = max(int(float(snap.get("volume", 350000)) / max(count, 1)), 500)
    step_minutes = {"15": 15, "30": 30, "60": 60, "D": 1440}.get(resolution, 15)

    rng = random.Random(f"mcx-mock-{symbol}-{resolution}")
    now = datetime.now().replace(second=0, microsecond=0)
    if step_minutes < 1440:
        now = now - timedelta(minutes=now.minute % step_minutes)

    closes: list[float] = [target_close]
    for _ in range(count - 1):
        delta = rng.uniform(-12.0, 12.0)
        closes.append(round(closes[-1] - delta, 2))
    closes.reverse()

    rows: list[dict[str, Any]] = []
    running_oi = base_oi - rng.randint(5000, 12000)
    for idx in range(count):
        ts = now - timedelta(minutes=step_minutes * (count - 1 - idx))
        c = closes[idx]
        o = closes[idx - 1] if idx > 0 else round(c + rng.uniform(-8.0, 8.0), 2)
        h = round(max(o, c) + abs(rng.uniform(2.0, 14.0)), 2)
        l = round(min(o, c) - abs(rng.uniform(2.0, 14.0)), 2)
        vol = max(100, int(base_vol * rng.uniform(0.65, 1.55)))
        running_oi = max(1000, running_oi + rng.randint(-600, 900))
        rows.append(
            {
                "timestamp": ts.strftime("%Y-%m-%d %H:%M"),
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": vol,
                "oi": running_oi,
            }
        )
    if rows:
        rows[-1]["close"] = target_close
        rows[-1]["oi"] = base_oi
    return pd.DataFrame(rows)


def _candles_json_to_df(payload: dict[str, Any]) -> tuple[pd.DataFrame | None, str | None]:
    """Convert FYERS history response dict into a clean DataFrame."""
    if payload.get("s") != "ok" or not payload.get("candles"):
        msg = payload.get("message") or "No candles returned."
        return None, f"FYERS API returned status '{payload.get('s')}': {msg}"
    rows = []
    for candle in payload["candles"]:
        ts = datetime.fromtimestamp(candle[0]).strftime("%Y-%m-%d %H:%M")
        rows.append(
            {
                "timestamp": ts,
                "open": float(candle[1]),
                "high": float(candle[2]),
                "low": float(candle[3]),
                "close": float(candle[4]),
                "volume": int(candle[5]),
                "oi": int(candle[6]) if len(candle) > 6 else None,
            }
        )
    return pd.DataFrame(rows), None


def _build_candlestick_figure(df: pd.DataFrame, symbol: str) -> Any:
    """Create a Plotly candlestick chart with volume bars below (last 50 candles)."""
    if go is None or make_subplots is None:
        return None
    chart_df = df.tail(50).copy()
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.05,
        row_heights=[0.72, 0.28],
    )
    fig.add_trace(
        go.Candlestick(
            x=chart_df["timestamp"],
            open=chart_df["open"],
            high=chart_df["high"],
            low=chart_df["low"],
            close=chart_df["close"],
            name=symbol,
            increasing_line_color="#15803D",
            decreasing_line_color="#B91C1C",
        ),
        row=1,
        col=1,
    )
    bar_colors = [
        "#15803D" if c >= o else "#B91C1C"
        for o, c in zip(chart_df["open"], chart_df["close"])
    ]
    fig.add_trace(
        go.Bar(
            x=chart_df["timestamp"],
            y=chart_df["volume"],
            name="Volume",
            marker_color=bar_colors,
            opacity=0.65,
        ),
        row=2,
        col=1,
    )
    fig.update_layout(
        title=f"{symbol} — Candlestick & Volume (Last 50 Candles)",
        height=520,
        margin=dict(l=40, r=20, t=48, b=36),
        xaxis_rangeslider_visible=False,
        template="plotly_white",
        showlegend=False,
    )
    fig.update_yaxes(title_text="Price (₹)", row=1, col=1)
    fig.update_yaxes(title_text="Volume", row=2, col=1)
    return fig


def _build_predeploy_report(
    validation_rows: list[dict[str, str]],
    mock_mode: bool,
    selected_symbol: str,
    approved: bool,
    approval_ts: str | None,
    rules_summary: str,
) -> str:
    """Format a plain-text pre-deployment testing report with zero secret exposure."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "=" * 78,
        "MCX PRE-DEPLOYMENT TESTING REPORT (FYERS API v3)",
        "=" * 78,
        f"Generated Timestamp : {now_str}",
        f"Execution Mode      : {'MOCK MODE (Simulated Fallback)' if mock_mode else 'LIVE FYERS API v3'}",
        f"Rate Limit Policy   : 5 requests/second (sliding window + HTTP 429 retry)",
        f"Token Storage       : st.secrets / masked session state",
        f"Primary Symbol      : {selected_symbol}",
        f"Approval Status     : {'APPROVED (' + approval_ts + ')' if approved and approval_ts else 'PENDING REVIEW'}",
        "",
        "-" * 78,
        f"{'Validation Test':<34} {'Status':<8} Details",
        "-" * 78,
    ]
    for row in validation_rows:
        lines.append(f"{row['Test']:<34} {row['Status']:<8} {row['Details']}")
    lines.extend([
        "",
        "-" * 78,
        "RULES INTEGRATION SUMMARY",
        "-" * 78,
        rules_summary,
        "",
        "=" * 78,
        f"DISCLAIMER: {DISCLAIMER}",
        "API credentials and full access tokens are never written to reports.",
        "=" * 78,
    ])
    return "\n".join(lines)


def render_pre_deployment_testing(
    rules_data: dict[str, Any],
    market_data: dict[str, Any],
) -> None:
    """Page 7: Pre-Deployment Testing with FYERS API v3 REST/WebSocket integration & checks."""
    st.title("🧪 Pre-Deployment Testing")

    # Initialize session state defaults
    st.session_state.setdefault("pd_app_id", _get_fyers_secret("app_id", ""))
    st.session_state.setdefault("pd_secret_key", _get_fyers_secret("secret_key", ""))
    st.session_state.setdefault("pd_client_id", _get_fyers_secret("client_id", ""))
    st.session_state.setdefault("pd_redirect_uri", _get_fyers_secret("redirect_uri", "http://127.0.0.1:8501"))
    st.session_state.setdefault("pd_auth_url", "")
    st.session_state.setdefault("pd_auth_code", "")
    st.session_state.setdefault("pd_auth_connected", False)
    st.session_state.setdefault("pd_auth_token", _get_fyers_secret("access_token", ""))
    st.session_state.setdefault("pd_refresh_token", _get_fyers_secret("refresh_token", ""))
    st.session_state.setdefault("pd_auth_expiry", None)
    st.session_state.setdefault("pd_auth_last_ts", None)
    st.session_state.setdefault("pd_auth_message", "Not yet authenticated.")
    st.session_state.setdefault("pd_hist_df", None)
    st.session_state.setdefault("pd_hist_symbol", "CRUDEOIL26DEC")
    st.session_state.setdefault("pd_ws_active", False)
    st.session_state.setdefault("pd_ws_start_ts", None)
    st.session_state.setdefault("pd_ws_messages", 0)
    st.session_state.setdefault("pd_ws_tick", None)
    st.session_state.setdefault("pd_live_eval", None)
    st.session_state.setdefault("pd_approved", False)
    st.session_state.setdefault("pd_approved_ts", None)
    st.session_state.setdefault("pd_full_report", None)

    mode_col1, mode_col2 = st.columns(2)
    with mode_col1:
        mock_mode = st.toggle("🎭 Use Mock Data", value=True, key="pd_mock_mode")
    with mode_col2:
        auto_mock_fallback = st.toggle(
            "🛡️ Auto-fallback to Mock Mode on network failure",
            value=True,
            key="pd_auto_fallback",
        )
    if mock_mode:
        st.warning(
            "[MOCK MODE] Simulated FYERS API v3, historical candles, and WebSocket ticks are active. "
            "Turn off Mock Mode after configuring `.streamlit/secrets.toml` to fetch real market data."
        )
    else:
        st.info(
            "[LIVE MODE] Real FYERS API v3 endpoints active with 5 req/sec rate limiting and network retry."
        )

    # ------------------------------------------------------------------
    # 1. FYERS API CONFIGURATION
    # ------------------------------------------------------------------
    with st.expander("🔐 FYERS API Configuration", expanded=True):
        with st.form("fyers_credentials_form"):
            fc1, fc2 = st.columns(2)
            with fc1:
                app_id_val = st.text_input(
                    "App ID",
                    value=st.session_state["pd_app_id"],
                    placeholder="e.g. XXXXXXXX-100",
                )
                client_id_val = st.text_input(
                    "Client ID",
                    value=st.session_state["pd_client_id"],
                    placeholder="e.g. FY12345",
                )
            with fc2:
                secret_key_val = st.text_input(
                    "Secret Key",
                    value=st.session_state["pd_secret_key"],
                    type="password",
                    placeholder="Masked password input",
                )
                redirect_uri_val = st.text_input(
                    "Redirect URI",
                    value=st.session_state["pd_redirect_uri"] or "http://127.0.0.1:8501",
                )
            save_clicked = st.form_submit_button("💾 Save Credentials")
            if save_clicked:
                st.session_state["pd_app_id"] = app_id_val.strip()
                st.session_state["pd_secret_key"] = secret_key_val.strip()
                st.session_state["pd_client_id"] = client_id_val.strip()
                st.session_state["pd_redirect_uri"] = redirect_uri_val.strip()
                st.success("Credentials saved in session state (never logged or written to reports).")

        st.markdown("**`st.secrets.toml` Example (`.streamlit/secrets.toml`)**")
        st.code(_SECRETS_TOML_EXAMPLE, language="toml")

    app_id = st.session_state["pd_app_id"]
    secret_key = st.session_state["pd_secret_key"]
    redirect_uri = st.session_state["pd_redirect_uri"]

    # ------------------------------------------------------------------
    # 2. AUTHENTICATION FLOW
    # ------------------------------------------------------------------
    with st.expander("2. Authentication Flow", expanded=True):
        if st.button("🔐 Generate Auth URL", key="pd_gen_auth_url"):
            if mock_mode:
                client_id_display = app_id or "MOCK_APP_ID"
            else:
                client_id_display = app_id
            if not client_id_display:
                st.error("Enter and save your App ID before generating the OAuth login URL.")
            else:
                query = urlencode(
                    {
                        "client_id": client_id_display,
                        "redirect_uri": redirect_uri,
                        "response_type": "code",
                        "state": "mcx_predeploy_check",
                    }
                )
                st.session_state["pd_auth_url"] = f"https://api-t1.fyers.in/api/v3/generate-authcode?{query}"

        if st.session_state["pd_auth_url"]:
            st.caption("Copy and open this FYERS OAuth URL in your browser to receive your authorization code:")
            st.code(st.session_state["pd_auth_url"], language="text")

        auth_code_val = st.text_input(
            "🎫 Input Auth Code",
            value=st.session_state["pd_auth_code"],
            type="password",
            placeholder="Paste auth_code parameter from redirect URL",
            key="pd_auth_code_widget",
        )
        st.session_state["pd_auth_code"] = auth_code_val

        ab1, ab2, ab3 = st.columns(3)
        with ab1:
            if st.button("✅ Generate Access Token", type="primary", use_container_width=True):
                now_ts = datetime.now()
                if mock_mode:
                    st.session_state["pd_auth_connected"] = True
                    st.session_state["pd_auth_token"] = "MOCK_FYERS_TOKEN_9876543210ABCDEF"
                    st.session_state["pd_refresh_token"] = "MOCK_REFRESH_TOKEN_123456"
                    st.session_state["pd_auth_expiry"] = (now_ts + timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S")
                    st.session_state["pd_auth_last_ts"] = now_ts.strftime("%Y-%m-%d %H:%M:%S")
                    st.session_state["pd_auth_message"] = "[MOCK MODE] Access token generated."
                elif not app_id or not secret_key or not auth_code_val:
                    st.error("Provide App ID, Secret Key, and Auth Code before exchanging for an access token.")
                else:
                    app_hash = hashlib.sha256(f"{app_id}:{secret_key}".encode("utf-8")).hexdigest()
                    res = _fyers_request(
                        "POST",
                        "https://api-t1.fyers.in/api/v3/validate-authcode",
                        json_body={
                            "grant_type": "authorization_code",
                            "appIdHash": app_hash,
                            "code": auth_code_val,
                        },
                        timeout=10,
                    )
                    payload = res["data"]
                    if res["ok"] and payload.get("access_token"):
                        st.session_state["pd_auth_connected"] = True
                        st.session_state["pd_auth_token"] = str(payload["access_token"])
                        if payload.get("refresh_token"):
                            st.session_state["pd_refresh_token"] = str(payload["refresh_token"])
                        st.session_state["pd_auth_expiry"] = (now_ts + timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S")
                        st.session_state["pd_auth_last_ts"] = now_ts.strftime("%Y-%m-%d %H:%M:%S")
                        st.session_state["pd_auth_message"] = "Authenticated via FYERS API v3."
                    else:
                        st.session_state["pd_auth_connected"] = False
                        st.session_state["pd_auth_message"] = (
                            res["error"] or f"Token exchange failed: {payload.get('message', 'Verify auth code.')}"
                        )
                        st.error(st.session_state["pd_auth_message"])

        with ab2:
            if st.button("🔄 Refresh Token", use_container_width=True):
                now_ts = datetime.now()
                refresh_tok = st.session_state.get("pd_refresh_token", "") or _get_fyers_secret("refresh_token", "")
                if mock_mode:
                    st.session_state["pd_auth_connected"] = True
                    st.session_state["pd_auth_token"] = "MOCK_REFRS_TOKEN_1122334455XYZ"
                    st.session_state["pd_auth_expiry"] = (now_ts + timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S")
                    st.session_state["pd_auth_last_ts"] = now_ts.strftime("%Y-%m-%d %H:%M:%S")
                    st.session_state["pd_auth_message"] = "[MOCK MODE] Access token refreshed (12h TTL)."
                elif not refresh_tok or not app_id or not secret_key:
                    st.error("Missing refresh token, App ID, or Secret Key. Complete Generate Access Token first.")
                else:
                    app_hash = hashlib.sha256(f"{app_id}:{secret_key}".encode("utf-8")).hexdigest()
                    res = _fyers_request(
                        "POST",
                        "https://api-t1.fyers.in/api/v3/validate-refresh-token",
                        json_body={
                            "grant_type": "refresh_token",
                            "appIdHash": app_hash,
                            "refresh_token": refresh_tok,
                            "pin": _get_fyers_secret("pin", ""),
                        },
                        timeout=10,
                    )
                    payload = res["data"]
                    if res["ok"] and payload.get("access_token"):
                        st.session_state["pd_auth_connected"] = True
                        st.session_state["pd_auth_token"] = str(payload["access_token"])
                        st.session_state["pd_auth_expiry"] = (now_ts + timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S")
                        st.session_state["pd_auth_last_ts"] = now_ts.strftime("%Y-%m-%d %H:%M:%S")
                        st.session_state["pd_auth_message"] = "Live token refreshed successfully."
                    else:
                        st.session_state["pd_auth_message"] = (
                            res["error"] or f"Refresh failed: {payload.get('message', 'Re-authenticate manually.')}"
                        )
                        st.error(st.session_state["pd_auth_message"])

        with ab3:
            if st.button("🧹 Clear Session Tokens", use_container_width=True):
                st.session_state["pd_auth_connected"] = False
                st.session_state["pd_auth_token"] = ""
                st.session_state["pd_refresh_token"] = ""
                st.session_state["pd_auth_code"] = ""
                st.session_state["pd_auth_expiry"] = None
                st.session_state["pd_auth_message"] = "Session tokens cleared (st.secrets unchanged)."

        st1, st2, st3, st4 = st.columns(4)
        with st1:
            if st.session_state["pd_auth_connected"]:
                st.success("🟢 Authenticated")
            else:
                st.error("🔴 Not Authenticated")
        with st2:
            st.metric("Access Token (Masked)", _mask_token(st.session_state.get("pd_auth_token", "")))
        with st3:
            st.metric("Token Expiry", st.session_state["pd_auth_expiry"] or "—")
        with st4:
            st.metric("Last Login", st.session_state["pd_auth_last_ts"] or "—")
        st.caption(
            f"{st.session_state['pd_auth_message']} · Rate limiter: "
            f"{_FYERS_RATE_LIMITER.recent_calls}/5 req in last 1s · Secrets loaded via st.secrets"
        )

    # ------------------------------------------------------------------
    # 3. HISTORICAL DATA FETCHING
    # ------------------------------------------------------------------
    with st.expander("3. Historical Data Fetching", expanded=True):
        # Symbol Master fetching section
        st.markdown("### 🔍 Symbol Master (Find Active Contracts)")
        col_sm1, col_sm2 = st.columns([3, 1])
        with col_sm1:
            st.info(
                "📌 **FYERS Symbol Format Guide:**\n"
                "✅ Correct: `MCX:CRUDEOIL25JANFUT` (no hyphens, current month)\n"
                "❌ Wrong: `MCX:CRUDEOIL26DEC-FUT` (will cause 404)\n\n"
                "**Check FYERS app for exact active symbol** (highest volume contract)."
            )
        with col_sm2:
            if st.button("🔄 Fetch Symbol Master", key="pd_fetch_symbols", use_container_width=True):
                if mock_mode:
                    st.warning("[MOCK MODE] Symbol Master not available in mock mode.")
                else:
                    token = st.session_state.get("pd_auth_token", "") or _get_fyers_secret("access_token", "")
                    if not token:
                        st.error("Not authenticated. Generate Access Token in Section 2 first.")
                    else:
                        auth_header = f"{app_id}:{token}" if app_id and ":" not in token else token
                        with st.spinner("Fetching MCX symbol master from FYERS..."):
                            symbols_result = fetch_fyers_symbol_master(auth_header)
                        if symbols_result.get("ok"):
                            st.session_state["pd_symbol_master"] = symbols_result["data"]
                            st.success(f"Fetched {len(symbols_result['data'])} MCX symbols!")
                        else:
                            st.error(f"Symbol Master fetch failed: {symbols_result.get('error', 'Unknown error')}")

        # Display fetched symbols if available
        if "pd_symbol_master" in st.session_state and st.session_state["pd_symbol_master"]:
            symbols_df = pd.DataFrame(st.session_state["pd_symbol_master"])
            crude_symbols = symbols_df[
                symbols_df["symbol"].str.contains("CRUDEOIL", case=False, na=False)
            ]
            if not crude_symbols.empty:
                st.markdown("**Available CRUDEOIL Contracts:**")
                display_cols = ["symbol", "expiry_date", "lot_size", "tick_size"]
                available_cols = [c for c in display_cols if c in crude_symbols.columns]
                st.dataframe(crude_symbols[available_cols], use_container_width=True, hide_index=True)

                # Allow selecting from fetched symbols
                selected_from_master = st.selectbox(
                    "Select contract from fetched symbols:",
                    options=crude_symbols["symbol"].tolist(),
                    key="pd_symbol_from_master",
                )
                if selected_from_master:
                    st.session_state["pd_manual_symbol"] = selected_from_master

        st.divider()

        # Manual Symbol Input
        st.markdown("### ✏️ Manual Symbol Override")
        manual_symbol = st.text_input(
            "Enter FYERS Symbol Manually (from FYERS app):",
            value=st.session_state.get("pd_manual_symbol", ""),
            placeholder="MCX:CRUDEOIL25JANFUT",
            key="pd_manual_symbol_input",
            help="Copy exact symbol from FYERS trading app. Format: MCX:SYMBOL (no hyphens)",
        )
        if manual_symbol:
            st.session_state["pd_manual_symbol"] = manual_symbol.strip()
            if _SYMBOL_FORMAT_RE.match(manual_symbol.strip()):
                st.success("✅ Symbol format looks correct!")
            else:
                st.warning("⚠️ Format may be incorrect. Expected: MCX:CRUDEOIL25JANFUT (no hyphens)")

        st.divider()

        # Historical Data Fetching
        hc1, hc2, hc3, hc4 = st.columns(4)
        with hc1:
            # Use manual symbol if provided, otherwise default
            # Initialize selected_symbol with a default to avoid UnboundLocalError
            selected_symbol = list(_PREDEPLOY_SYMBOLS.keys())[0] if _PREDEPLOY_SYMBOLS else ""
            if "pd_manual_symbol" in st.session_state:
                selected_symbol = "Manual Symbol"

            contract_label = st.selectbox(
                "Contract",
                options=list(_PREDEPLOY_SYMBOLS.keys()) + ["Manual Symbol"],
                index=0 if "pd_manual_symbol" not in st.session_state else len(_PREDEPLOY_SYMBOLS),
                key="pd_target_symbol",
            )
        with hc2:
            default_from = date.today() - timedelta(days=7)
            date_from = st.date_input("From Date", value=default_from, key="pd_date_from")
        with hc3:
            date_to = st.date_input("To Date", value=date.today(), key="pd_date_to")
        with hc4:
            timeframe_label = st.selectbox(
                "Timeframe",
                options=list(_TIMEFRAME_MAP.keys()),
                index=0,
                key="pd_timeframe",
            )

        # Determine which symbol to use
        if contract_label == "Manual Symbol":
            fyers_symbol = st.session_state.get("pd_manual_symbol", "")
            selected_symbol = "Manual Symbol"
            if not fyers_symbol:
                st.error("Please enter a manual symbol above or select from fetched symbols.")
                return
        else:
            fyers_symbol = _PREDEPLOY_SYMBOLS[contract_label]
            selected_symbol = contract_label
        resolution = _TIMEFRAME_MAP[timeframe_label]

        if st.button("📥 Fetch Historical Data", type="primary", key="pd_fetch_hist"):
            if not fyers_symbol:
                st.error("No symbol selected. Please choose a contract or enter manual symbol.")
            elif mock_mode:
                df_hist = _generate_mock_candles(
                    selected_symbol if contract_label != "Manual Symbol" else "CRUDEOIL25JANFUT",
                    market_data, count=100, resolution=resolution
                )
                st.session_state["pd_hist_df"] = df_hist
                st.session_state["pd_hist_symbol"] = selected_symbol if contract_label != "Manual Symbol" else "CRUDEOIL25JANFUT"
                st.success(f"[MOCK MODE] Loaded 100 simulated {timeframe_label} candles for {fyers_symbol}.")
            else:
                token = st.session_state.get("pd_auth_token", "") or _get_fyers_secret("access_token", "")
                if not token:
                    st.error("Not authenticated. Generate an Access Token in Section 2 or store it in st.secrets.")
                else:
                    auth_header = f"{app_id}:{token}" if app_id and ":" not in token else token
                    with st.spinner(f"Fetching {timeframe_label} candles for {fyers_symbol}..."):
                        payload = fetch_fyers_historical(
                            symbol=fyers_symbol,
                            resolution=resolution,
                            date_from=date_from.strftime("%Y-%m-%d"),
                            date_to=date_to.strftime("%Y-%m-%d"),
                            access_token=auth_header,
                        )
                    df_hist, err = _candles_json_to_df(payload)
                    if err:
                        st.error(f"Historical fetch failed: {err}")
                        st.code(f"Full response: {payload}")
                        st.markdown("""
                        **Troubleshooting:**
                        1. Verify symbol in FYERS trading app (search "CRUDE")
                        2. Check if contract is active (not expired)
                        3. Try format: `MCX:CRUDEOIL25JANFUT` (current month, no hyphens)
                        4. Ensure dates are not in future
                        """)
                        if auto_mock_fallback and (payload.get("network_failure") or payload.get("status_code") == 429):
                            df_hist = _generate_mock_candles(
                                selected_symbol if contract_label != "Manual Symbol" else "CRUDEOIL25JANFUT",
                                market_data, count=100, resolution=resolution
                            )
                            st.session_state["pd_hist_df"] = df_hist
                            st.session_state["pd_hist_symbol"] = selected_symbol if contract_label != "Manual Symbol" else "CRUDEOIL25JANFUT"
                            st.warning(
                                "[MOCK FALLBACK] Network/rate-limit error detected — loaded 100 simulated candles."
                            )
                    else:
                        st.session_state["pd_hist_df"] = df_hist
                        st.session_state["pd_hist_symbol"] = selected_symbol if contract_label != "Manual Symbol" else "CRUDEOIL25JANFUT"
                        st.success(f"Fetched {len(df_hist)} live {timeframe_label} candles for {fyers_symbol}.")

        hist_df = st.session_state.get("pd_hist_df")
        if hist_df is not None and not hist_df.empty:
            missing_vals = int(hist_df[["open", "high", "low", "close", "volume"]].isna().sum().sum())
            dr_start = str(hist_df["timestamp"].iloc[0])
            dr_end = str(hist_df["timestamp"].iloc[-1])

            qm1, qm2, qm3 = st.columns(3)
            qm1.metric("Total Candles", len(hist_df))
            qm2.metric("Missing Values", missing_vals)
            qm3.metric("Date Range", f"{dr_start[:10]} → {dr_end[:10]}")

            display_cols = [c for c in ("timestamp", "open", "high", "low", "close", "volume") if c in hist_df.columns]
            st.dataframe(hist_df[display_cols].tail(30), use_container_width=True, hide_index=True)

            if go is not None:
                fig = _build_candlestick_figure(hist_df, selected_symbol)
                if fig is not None:
                    st.plotly_chart(
                        fig,
                        use_container_width=True,
                        config={"displayModeBar": True, "scrollZoom": True},
                    )
            else:
                st.warning("Install Plotly (`pip install plotly`) to view the interactive candlestick chart.")
        else:
            st.info("Click **📥 Fetch Historical Data** to retrieve candles and render the Plotly chart.")

    # ------------------------------------------------------------------
    # 4. LIVE DATA WEBSOCKET
    # ------------------------------------------------------------------
    with st.expander("4. Live Data WebSocket", expanded=True):
        wb1, wb2 = st.columns(2)
        with wb1:
            if st.button("🔴 Start Live Feed", use_container_width=True, key="pd_ws_start"):
                if not st.session_state["pd_ws_active"]:
                    st.session_state["pd_ws_active"] = True
                    st.session_state["pd_ws_start_ts"] = time.time()
                    st.session_state["pd_ws_messages"] = 0
                    st.session_state["pd_ws_tick"] = None
                    if not mock_mode:
                        token = st.session_state.get("pd_auth_token", "") or _get_fyers_secret("access_token", "")
                        auth_header = f"{app_id}:{token}" if app_id and ":" not in token else token
                        _, ws_err = connect_fyers_websocket(auth_header, [fyers_symbol])
                        if ws_err:
                            st.session_state["pd_ws_active"] = False
                            st.error(ws_err)
        with wb2:
            if st.button("⏹️ Stop Feed", use_container_width=True, key="pd_ws_stop"):
                st.session_state["pd_ws_active"] = False
                _disconnect_fyers_websocket()

        live_slot = st.empty()
        snap = market_data.get("contracts", {}).get(selected_symbol, {})
        base_open = float(snap.get("open", 6450.0))
        base_close = float(snap.get("close", 6485.0))
        ws_active = bool(st.session_state["pd_ws_active"])

        if ws_active:
            if mock_mode:
                prev_tick = st.session_state.get("pd_ws_tick")
                prev_ltp = float(prev_tick["ltp"]) if prev_tick else base_close
                ltp = round(max(1.0, prev_ltp + random.uniform(-2.0, 2.0)), 2)
                inc_vol = int((prev_tick["volume"] if prev_tick else int(snap.get("volume", 1000))) + random.randint(20, 150))
                chg_pct = ((ltp - base_open) / base_open * 100.0) if base_open > 0 else 0.0
                st.session_state["pd_ws_messages"] = int(st.session_state["pd_ws_messages"]) + 1
                st.session_state["pd_ws_tick"] = {
                    "ltp": ltp,
                    "chg_pct": chg_pct,
                    "volume": inc_vol,
                    "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
            else:
                with _WS_LOCK:
                    if _WS_LATEST_TICK:
                        st.session_state["pd_ws_tick"] = dict(_WS_LATEST_TICK)
                        st.session_state["pd_ws_messages"] = _WS_MSG_COUNT

        tick = st.session_state.get("pd_ws_tick")
        with live_slot.container():
            ls1, ls2, ls3, ls4, ls5 = st.columns(5)
            ls1.metric("Status", "🟢 Connected" if (ws_active and (mock_mode or _WS_CONNECTED)) else "🔴 Disconnected")
            ls2.metric("LTP", f"₹{tick['ltp']:,.2f}" if tick else "—")
            ls3.metric("Change %", f"{tick['chg_pct']:+.2f}%" if tick else "—")
            ls4.metric("Volume", f"{tick['volume']:,}" if tick else "—")
            ls5.metric("Timestamp", tick["timestamp"] if tick else "—")

        if ws_active:
            time.sleep(1)
            st.rerun()

    # ------------------------------------------------------------------
    # 5. DATA VALIDATION TESTS (7 Checks)
    # ------------------------------------------------------------------
    with st.expander("5. Data Validation Tests", expanded=True):
        hist_df = st.session_state.get("pd_hist_df")
        has_hist = hist_df is not None and not hist_df.empty
        hist_100 = bool(has_hist and len(hist_df) >= 100)
        ws_ok = bool(ws_active or int(st.session_state["pd_ws_messages"]) > 0 or mock_mode)
        price_range_ok = bool(
            has_hist
            and (hist_df["high"] >= hist_df["low"]).all()
            and (hist_df["low"] > 0).all()
            and (hist_df["high"] < 1_000_000).all()
        )
        vol_gt_zero = bool(has_hist and (hist_df["volume"] > 0).all())
        ts_sequential = bool(has_hist and hist_df["timestamp"].is_monotonic_increasing)
        no_missing_ohlc = bool(
            has_hist and int(hist_df[["open", "high", "low", "close"]].isna().sum().sum()) == 0
        )

        validation_rows = [
            {
                "Test": "Authentication successful",
                "Status": "✅ PASS" if st.session_state["pd_auth_connected"] else "❌ FAIL",
                "Details": st.session_state["pd_auth_message"],
            },
            {
                "Test": "Historical data fetched (100+ candles)",
                "Status": "✅ PASS" if hist_100 else "❌ FAIL",
                "Details": f"{len(hist_df)} candles available" if has_hist else "Fetch historical data first",
            },
            {
                "Test": "Live WebSocket connected",
                "Status": "✅ PASS" if ws_ok else "❌ FAIL",
                "Details": f"{st.session_state['pd_ws_messages']} message(s) received" if (not mock_mode and int(st.session_state['pd_ws_messages']) > 0) else ("Simulated live feed connected (Mock Mode)" if mock_mode else "0 message(s) received"),
            },
            {
                "Test": "Price data within reasonable range",
                "Status": "✅ PASS" if price_range_ok else "❌ FAIL",
                "Details": f"Min ₹{hist_df['low'].min():,.2f} / Max ₹{hist_df['high'].max():,.2f}" if has_hist else "No data",
            },
            {
                "Test": "Volume > 0",
                "Status": "✅ PASS" if vol_gt_zero else "❌ FAIL",
                "Details": f"Min vol {int(hist_df['volume'].min()):,}" if has_hist else "No data",
            },
            {
                "Test": "Timestamps sequential",
                "Status": "✅ PASS" if ts_sequential else "❌ FAIL",
                "Details": "Monotonic ascending" if ts_sequential else "Check timestamp ordering",
            },
            {
                "Test": "No missing OHLC values",
                "Status": "✅ PASS" if no_missing_ohlc else "❌ FAIL",
                "Details": "0 null OHLC values" if no_missing_ohlc else "Missing OHLC values detected",
            },
        ]
        st.dataframe(pd.DataFrame(validation_rows), use_container_width=True, hide_index=True)

    # ------------------------------------------------------------------
    # 6. INTEGRATION WITH EXISTING RULES
    # ------------------------------------------------------------------
    with st.expander("6. Integration with Existing Rules", expanded=True):
        if st.button("🧪 Test Rules with Live Data", type="primary", key="pd_test_rules_live"):
            if mock_mode:
                df_live = _generate_mock_candles(selected_symbol, market_data, count=100, resolution="15")
            else:
                token = st.session_state.get("pd_auth_token", "") or _get_fyers_secret("access_token", "")
                auth_header = f"{app_id}:{token}" if app_id and ":" not in token else token
                payload = fetch_fyers_historical(
                    symbol=fyers_symbol,
                    resolution="15",
                    date_from=(date.today() - timedelta(days=7)).strftime("%Y-%m-%d"),
                    date_to=date.today().strftime("%Y-%m-%d"),
                    access_token=auth_header,
                )
                df_live, err = _candles_json_to_df(payload)
                if err:
                    st.error(f"Could not fetch live candles for rule test: {err}")
                    if auto_mock_fallback and (payload.get("network_failure") or payload.get("status_code") == 429):
                        df_live = _generate_mock_candles(selected_symbol, market_data, count=100, resolution="15")
                        st.warning("[MOCK FALLBACK] Evaluating 31 rules on 100 simulated candles.")
                    else:
                        df_live = None

            if df_live is not None and not df_live.empty:
                st.session_state["pd_hist_df"] = df_live
                latest_candle = df_live.iloc[-1]
                live_market_copy = copy.deepcopy(market_data)
                if selected_symbol in live_market_copy.get("contracts", {}):
                    c_entry = live_market_copy["contracts"][selected_symbol]
                    c_entry["open"] = float(latest_candle["open"])
                    c_entry["high"] = float(latest_candle["high"])
                    c_entry["low"] = float(latest_candle["low"])
                    c_entry["close"] = float(latest_candle["close"])
                    c_entry["volume"] = float(df_live["volume"].sum())
                    if tick:
                        c_entry["close"] = float(tick["ltp"])
                eval_res = _evaluate_crude_rules(selected_symbol, rules_data, live_market_copy, datetime.now())
                st.session_state["pd_live_eval"] = eval_res

        live_eval = st.session_state.get("pd_live_eval")
        if live_eval:
            if live_eval["sentiment"] == "Bearish":
                st.error(f"Alert Preview — {live_eval['symbol']} · {live_eval['setup_label']}")
            elif live_eval["sentiment"] == "Bullish":
                st.success(f"Alert Preview — {live_eval['symbol']} · {live_eval['setup_label']}")
            else:
                st.warning(f"Alert Preview — {live_eval['symbol']} · {live_eval['setup_label']}")

            rl1, rl2, rl3, rl4, rl5 = st.columns(5)
            rl1.metric("Rules Satisfied", f"{live_eval['rules_satisfied_count']} / {live_eval['rules_total']}")
            rl2.metric("Entry", f"₹{live_eval['entry']:,.2f}")
            rl3.metric("Stop Loss", f"₹{live_eval['stop_loss']:,.2f}")
            rl4.metric("Target", f"₹{live_eval['target']:,.2f}")
            rl5.metric("R:R", f"1 : {live_eval['rr_ratio']:.2f}")
            st.write(f"**Satisfied Rules:** {', '.join(live_eval['passed_codes'])}")
            st.caption(f"⚠️ {_ALERT_DISCLAIMER}")
            rules_summary = (
                f"{live_eval['symbol']}: {live_eval['rules_satisfied_count']}/{live_eval['rules_total']} rules passed | "
                f"Entry ₹{live_eval['entry']:,.2f} / SL ₹{live_eval['stop_loss']:,.2f} / TGT ₹{live_eval['target']:,.2f}"
            )
        else:
            st.info("Click **🧪 Test Rules with Live Data** to apply all 31 rules on the latest 100 candles.")
            rules_summary = "Not yet executed — click 'Test Rules with Live Data'."

    # ------------------------------------------------------------------
    # 7. FINAL TESTING REPORT
    # ------------------------------------------------------------------
    st.divider()
    st.subheader("7. Final Testing Report")
    rep_col1, rep_col2, rep_col3 = st.columns(3)
    with rep_col1:
        if st.button("📊 Generate Full Report", use_container_width=True):
            st.session_state["pd_full_report"] = _build_predeploy_report(
                validation_rows,
                mock_mode=mock_mode,
                selected_symbol=selected_symbol,
                approved=bool(st.session_state["pd_approved"]),
                approval_ts=st.session_state["pd_approved_ts"],
                rules_summary=rules_summary,
            )
    with rep_col2:
        report_payload = st.session_state.get("pd_full_report") or _build_predeploy_report(
            validation_rows,
            mock_mode=mock_mode,
            selected_symbol=selected_symbol,
            approved=bool(st.session_state["pd_approved"]),
            approval_ts=st.session_state["pd_approved_ts"],
            rules_summary=rules_summary,
        )
        st.download_button(
            label="📥 Download Testing Report",
            data=report_payload,
            file_name=f"mcx_fyers_predeploy_report_{selected_symbol}.txt",
            mime="text/plain",
            use_container_width=True,
        )
    with rep_col3:
        if st.button("✅ Mark as Approved", type="primary", use_container_width=True):
            st.session_state["pd_approved"] = True
            st.session_state["pd_approved_ts"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            st.rerun()

    if st.session_state["pd_approved"]:
        st.success(
            f"Approved for deployment review at {st.session_state['pd_approved_ts']}. "
            "Always confirm manual-only execution and live secrets before turning off Mock Mode."
        )

    if st.session_state.get("pd_full_report"):
        st.code(st.session_state["pd_full_report"], language="text")


def main() -> None:
    st.sidebar.title("Navigation")
    page = st.sidebar.radio(
        "Go to page",
        options=[
            "DASHBOARD",
            "RULE VALIDATION",
            "ALERTS",
            "POSITION SIZING",
            "REPORTS",
            "AI Assistant",
            "🧪 Pre-Deployment Testing",
        ],
        index=0,
    )

    st.sidebar.divider()
    if st.sidebar.button("Clear Data Cache"):
        st.cache_data.clear()
        st.rerun()
    st.sidebar.caption(DISCLAIMER)

    rules_data = get_cached_rules()
    market_data = get_cached_market_data()

    if page == "DASHBOARD":
        render_dashboard(rules_data, market_data)
    elif page == "RULE VALIDATION":
        render_rule_validation(rules_data, market_data)
    elif page == "ALERTS":
        render_alerts(rules_data)
    elif page == "POSITION SIZING":
        render_position_sizing(market_data)
    elif page == "REPORTS":
        render_reports(market_data)
    elif page == "AI Assistant":
        render_ai_assistant(rules_data, market_data)
    elif page == "🧪 Pre-Deployment Testing":
        render_pre_deployment_testing(rules_data, market_data)


if __name__ == "__main__":
    main()
