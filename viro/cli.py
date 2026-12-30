"""Command line interface for Viro (headless). Useful for testing and data sync.

Examples:
    python -m viro.cli status
    python -m viro.cli refresh --full
    python -m viro.cli signal --symbol عیار
    python -m viro.cli backtest --symbol عیار --days 365 --tune
"""

from __future__ import annotations

import argparse
import sys
from typing import Optional

from .backtest import BacktestResult
from .config import APP_NAME_FA, APP_VERSION, AppPaths, DataMigrationError, Settings
from .data.service import MarketService
from .data.storage import Storage
from .data.tsetmc import TsetmcClient
from .textfmt import fa_digits, fa_number, fa_pct

ACTION_FA = {"BUY": "خرید", "SELL": "فروش", "HOLD": "نگه دار"}


def build_service(data_dir: Optional[str] = None) -> tuple[MarketService, AppPaths]:
    paths = AppPaths.create(data_dir)
    settings = Settings.load(paths.settings_path)
    storage = Storage(paths.db_path)
    client = TsetmcClient()
    return MarketService(client, storage, settings), paths


def _print_signal(result, detailed: bool = True) -> None:
    state = "بازار باز" if result.market_open else "بازار بسته"
    print(f"نماد: {result.symbol} | سیگنال: {result.action_fa} ({result.action}) | {state}")
    print(f"امتیاز نهایی: {fa_number(result.score, 3)} | اطمینان: {fa_digits(f'{result.confidence:.0f}')}٪")
    print(f"قیمت مبنا: {fa_number(result.price)} ریال | تاریخ داده: {fa_digits(result.data_date or '—')}")
    if result.stop_loss is not None and result.take_profit is not None:
        print(
            f"حد ضرر پیشنهادی (۲ برابر ATR): {fa_number(result.stop_loss)} | "
            f"هدف (۳ برابر ATR): {fa_number(result.take_profit)}"
        )
    if result.market_note_fa:
        print(f"یادداشت بازار: {result.market_note_fa}")
    print(result.summary_fa)
    if detailed:
        print("\nدلایل (به ترتیب اثر):")
        for i, reason in enumerate(result.reasons, 1):
            print(f" {fa_digits(i)}. [{reason.label_fa}] {reason.text_fa} (سهم: {fa_number(reason.contribution, 3)})")


def _print_backtest(result: BacktestResult, table: Optional[list[dict]] = None) -> None:
    print(f"\n=== بک‌تست {result.symbol} ===")
    print(f"بازه: {fa_digits(result.start_date)} تا {fa_digits(result.end_date)} | تعداد کندل: {fa_digits(result.bars)}")
    print(f"سرمایه اولیه: {fa_number(result.initial_capital)} ریال")
    print(
        f"هزینه هر طرف: {fa_pct(result.fee_bps / 100.0, 2, signed=False)} | "
        f"لغزش: {fa_pct(result.slippage_bps / 100.0, 2, signed=False)}"
    )
    print(
        f"آستانه‌ها: خرید {fa_number(result.buy_threshold, 2)} | فروش {fa_number(result.sell_threshold, 2)}"
    )
    print(f"تعداد معامله: {fa_digits(result.num_trades)} | درصد برد: {fa_pct(result.win_rate_pct)}")
    print(
        f"سود/ضرر تجمعی استراتژی: {fa_pct(result.total_return_pct)} "
        f"(موجودی نهایی: {fa_number(result.final_equity)} ریال)"
    )
    print(f"سود/ضرر نگه داشتن صندوق: {fa_pct(result.benchmark_return_pct)}")
    print(f"بیشترین افت سرمایه استراتژی: {fa_number(result.max_drawdown_pct, 2)}٪")
    print(f"بیشترین افت سرمایه نگه داشتن: {fa_number(result.benchmark_max_drawdown_pct, 2)}٪")
    pf = "—" if result.profit_factor is None else fa_number(result.profit_factor, 2)
    avg = "—" if result.avg_trade_pct is None else fa_pct(result.avg_trade_pct)
    print(f"ضریب سود: {pf} | میانگین هر معامله: {avg} | زمان حضور در بازار: {fa_number(result.exposure_pct, 1)}٪")
    print(f"نتیجه‌گیری: {result.verdict_fa}")
    if result.trades:
        print("\nمعامله‌ها:")
        for i, t in enumerate(result.trades, 1):
            print(
                f" {fa_digits(i)}. خرید {fa_digits(t.entry_date)} @ {fa_number(t.entry_price)} → "
                f"فروش {fa_digits(t.exit_date)} @ {fa_number(t.exit_price)} | "
                f"سود {fa_pct(t.pnl_pct)} ({fa_number(t.pnl)} ریال) | {t.exit_reason}"
            )
    if table:
        print("\nجدول آستانه‌های آزمون‌شده (برازش درون‌نمونه):")
        for row in table:
            print(
                f" خرید {fa_number(row['buy_threshold'], 2)} / فروش {fa_number(row['sell_threshold'], 2)} → "
                f"بازده {fa_pct(row['total_return_pct'])} | معاملات {fa_digits(row['num_trades'])} | "
                f"برد {fa_pct(row['win_rate_pct'])} | افت {fa_number(row['max_drawdown_pct'], 2)}٪"
            )


def cmd_status(args: argparse.Namespace) -> int:
    service, paths = build_service(args.data_dir)
    stats = service.storage.stats()
    print(f"{APP_NAME_FA} نسخه {fa_digits(APP_VERSION)}")
    print(f"پوشه داده: {paths.data_dir}")
    print(f"پایگاه داده: {paths.db_path}")
    print(
        f"صندوق‌های شناسایی‌شده: {fa_digits(stats['funds'])} | کندل‌های ذخیره‌شده: {fa_digits(stats['candles'])} | "
        f"رکوردهای NAV: {fa_digits(stats['nav_rows'])} | سیگنال‌های ذخیره‌شده: {fa_digits(stats['signals'])}"
    )
    if stats["candles"]:
        print(f"بازه داده: {fa_digits(stats['first_date'])} تا {fa_digits(stats['last_date'])}")
    last = service.storage.get_meta("last_refresh", "")
    print(f"آخرین به‌روزرسانی: {fa_digits(last) if last else 'هنوز انجام نشده'}")
    print(f"وضعیت بازار (تهران): {service.market_state().label_fa}")
    return 0


def cmd_refresh(args: argparse.Namespace) -> int:
    service, _paths = build_service(args.data_dir)
    service.seed_catalog()
    if not service.client.ping():
        print("اتصال به TSETMC (cdn.tsetmc.com) برقرار نیست. اتصال شبکه را بررسی کنید.", file=sys.stderr)
        return 2
    errors = service.resolve_pending()
    for err in errors:
        print(f"هشدار شناسایی نماد — {err}", file=sys.stderr)

    def progress(idx: int, total: int, fund) -> None:
        print(f"[{fa_digits(idx + 1)}/{fa_digits(total)}] {fund.symbol}", flush=True)

    funds = service.resolved_funds()
    if args.symbol:
        funds = [f for f in funds if f.symbol == args.symbol or f.ins_code == args.symbol]
        if not funds:
            print(f"نماد «{args.symbol}» در فهرست صندوق‌های شناسایی‌شده نیست.", file=sys.stderr)
            return 2
    ok = 0
    failed: dict[str, str] = {}
    for idx, fund in enumerate(funds):
        progress(idx, len(funds), fund)
        result, err = service.refresh_fund(fund, full=args.full)
        if err:
            failed[fund.symbol] = err
        else:
            ok += 1
            if result is not None:
                print(
                    f"    قیمت {fa_number(result.price)} | سیگنال {result.action_fa} | اطمینان {fa_digits(f'{result.confidence:.0f}')}٪"
                )
    print(f"\nبه‌روزرسانی کامل شد: {fa_digits(ok)} موفق، {fa_digits(len(failed))} ناموفق.")
    for sym, err in failed.items():
        print(f"  خطا — {sym}: {err}", file=sys.stderr)
    if args.full:
        service.storage.set_meta("last_full_sync", service.market_state().now_tehran.isoformat(timespec="seconds"))
    return 0 if ok > 0 else 2


def _resolve_if_online(service: MarketService) -> None:
    """Resolve pending insCodes only when TSETMC is reachable (fast-fail offline)."""
    if any(not f.resolved for f in service.storage.list_funds()) and service.client.ping():
        service.resolve_pending()


def cmd_signal(args: argparse.Namespace) -> int:
    service, _paths = build_service(args.data_dir)
    service.seed_catalog()
    _resolve_if_online(service)
    fund = service.storage.get_fund(args.symbol)
    if fund is None or not fund.resolved:
        print(f"نماد «{args.symbol}» پیدا نشد یا کد آن مشخص نشده است.", file=sys.stderr)
        return 2
    if args.update and not service.client.ping():
        if service.storage.candle_count(fund.ins_code) == 0:
            print("اتصال به TSETMC برقرار نیست؛ داده‌ی ذخیره‌شده‌ای هم برای این نماد وجود ندارد.", file=sys.stderr)
            return 2
        print("هشدار: اتصال به TSETMC برقرار نیست؛ از داده‌ی ذخیره‌شده استفاده می‌شود.", file=sys.stderr)
    if service.storage.candle_count(fund.ins_code) == 0 or args.update:
        _res, err = service.refresh_fund(fund, full=args.update)
        if err and service.storage.candle_count(fund.ins_code) == 0:
            print(f"دریافت داده ممکن نشد: {err}", file=sys.stderr)
            return 2
    result = service.compute_signal(fund)
    _print_signal(result)
    return 0


def cmd_backtest(args: argparse.Namespace) -> int:
    service, _paths = build_service(args.data_dir)
    service.seed_catalog()
    _resolve_if_online(service)
    fund = service.storage.get_fund(args.symbol)
    if fund is None or not fund.resolved:
        print(f"نماد «{args.symbol}» پیدا نشد یا کد آن مشخص نشده است.", file=sys.stderr)
        return 2
    try:
        ensure = not args.offline and service.client.ping()
        if not args.offline and not ensure:
            print("هشدار: اتصال به TSETMC برقرار نیست؛ بک‌تست فقط روی داده‌ی ذخیره‌شده اجرا می‌شود.", file=sys.stderr)
        result, table = service.backtest_fund(
            fund,
            days=args.days,
            tune=args.tune,
            ensure_data=ensure,
            progress=lambda msg: print(f"… {msg}", flush=True),
        )
    except Exception as exc:
        print(f"بک‌تست انجام نشد: {exc}", file=sys.stderr)
        return 2
    _print_backtest(result, table)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="viro", description="Viro — سیگنال‌دهی صندوق‌های طلای بورس ایران")
    parser.add_argument("--data-dir", default=None, help="پوشه داده (پیش‌فرض: پوشه data کنار برنامه)")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_data_dir(subparser: argparse.ArgumentParser) -> None:
        # SUPPRESS keeps the value of the global --data-dir when the option is not repeated.
        subparser.add_argument("--data-dir", default=argparse.SUPPRESS, help="پوشه داده (پیش‌فرض: پوشه data کنار برنامه)")

    p_status = sub.add_parser("status", help="وضعیت پایگاه داده و بازار")
    add_data_dir(p_status)
    p_status.set_defaults(func=cmd_status)

    p_refresh = sub.add_parser("refresh", help="دریافت داده روزانه و محاسبه سیگنال‌ها")
    add_data_dir(p_refresh)
    p_refresh.add_argument("--full", action="store_true", help="دریافت کل تاریخچه روزانه")
    p_refresh.add_argument("--symbol", default=None, help="فقط یک نماد")
    p_refresh.set_defaults(func=cmd_refresh)

    p_signal = sub.add_parser("signal", help="نمایش سیگنال و دلایل یک نماد")
    add_data_dir(p_signal)
    p_signal.add_argument("--symbol", required=True)
    p_signal.add_argument("--update", action="store_true", help="ابتدا داده را از TSETMC به‌روز کن")
    p_signal.set_defaults(func=cmd_signal)

    p_bt = sub.add_parser("backtest", help="بک‌تست روی داده تاریخی ذخیره‌شده")
    add_data_dir(p_bt)
    p_bt.add_argument("--symbol", required=True)
    p_bt.add_argument("--days", type=int, default=None)
    p_bt.add_argument("--tune", action="store_true", help="جستجوی آستانه‌های بهتر روی همین داده")
    p_bt.add_argument("--offline", action="store_true", help="فقط از داده ذخیره‌شده استفاده کن")
    p_bt.set_defaults(func=cmd_backtest)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except DataMigrationError as exc:
        print(f"خطا: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("لغو شد.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
