"""Main window of Viro: fund list, chart, signal panel, backtest and settings."""

from __future__ import annotations

import html
import os
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..backtest import BacktestConfig, BacktestResult
from ..config import (
    APP_NAME_FA,
    APP_TAGLINE,
    APP_VERSION,
    INDICATOR_KEYS,
    INDICATOR_LABELS_FA,
    AppPaths,
    Settings,
)
from ..data.service import MarketService
from ..indicators import sma
from ..models import Fund, FundQuote, SignalResult
from ..signals import ACTION_FA
from ..textfmt import fa_digits, fa_number, fa_pct
from .charts import CandlestickChart, EquityChart
from .theme import AMBER, GOLD, GREEN, MUTED, RED
from .workers import BacktestWorker, RefreshWorker

SIGNAL_COLORS = {"BUY": GREEN, "SELL": RED, "HOLD": AMBER}


class MainWindow(QMainWindow):
    notification_emitted = Signal(str, str)  # (title, text) — also used by tests

    def __init__(
        self,
        service: MarketService,
        paths: AppPaths,
        settings: Settings,
        start_timers: bool = True,
    ) -> None:
        super().__init__()
        self.service = service
        self.service.settings = settings
        self.paths = paths
        self.settings = settings
        self.current_symbol: Optional[str] = None
        self.quotes_cache: list[FundQuote] = []
        self._workers: list[RefreshWorker] = []
        self._refreshing = False
        self._bt_worker: Optional[BacktestWorker] = None
        self._tray: Optional[QSystemTrayIcon] = None
        self.notifications_log: list[tuple[str, str]] = []

        self.setWindowTitle("ویرو | سیگنال صندوق‌های طلای بورس ایران")
        self.resize(1320, 880)
        self.setMinimumSize(1080, 700)

        self._build_ui()
        self._setup_tray()
        self._populate_settings_tab()

        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._auto_tick)
        self._badge_timer = QTimer(self)
        self._badge_timer.timeout.connect(self._apply_market_badge)
        self._configure_timers()
        if start_timers:
            self._refresh_timer.start()
            self._badge_timer.start()

        self._load_from_storage()

    # ------------------------------------------------------------------ #
    # Build UI
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 14, 18, 10)
        root.setSpacing(10)
        self.setCentralWidget(central)

        header = QHBoxLayout()
        header.setSpacing(10)
        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        title = QLabel(APP_NAME_FA)
        title.setObjectName("AppTitle")
        subtitle = QLabel(APP_TAGLINE)
        subtitle.setObjectName("AppSubtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch(1)

        self.market_badge = QLabel("—")
        self.market_badge.setObjectName("MarketBadge")
        header.addWidget(self.market_badge)
        self.lbl_updated = QLabel("")
        self.lbl_updated.setObjectName("Muted")
        header.addWidget(self.lbl_updated)
        self.btn_refresh = QPushButton("به‌روزرسانی")
        self.btn_refresh.setObjectName("PrimaryButton")
        self.btn_refresh.setToolTip("دریافت داده روزانه از TSETMC و محاسبه مجدد سیگنال‌ها (F5)")
        self.btn_refresh.clicked.connect(lambda: self.start_refresh(full=False))
        header.addWidget(self.btn_refresh)
        self.btn_full = QPushButton("دریافت کامل تاریخچه")
        self.btn_full.setToolTip("دریافت کل تاریخچه روزانه برای بک‌تست دقیق‌تر")
        self.btn_full.clicked.connect(lambda: self.start_refresh(full=True))
        header.addWidget(self.btn_full)
        root.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_market_tab(), "بازار")
        self.tabs.addTab(self._build_backtest_tab(), "بک‌تست")
        self.tabs.addTab(self._build_settings_tab(), "تنظیمات")
        root.addWidget(self.tabs, 1)

        self.statusBar().showMessage("آماده")

    def _build_market_tab(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(12)

        # --- fund table (right side in RTL) ----------------------------- #
        table_panel = QVBoxLayout()
        table_panel.setSpacing(6)
        top = QHBoxLayout()
        sec = QLabel("صندوق‌های طلای بورس ایران")
        sec.setObjectName("SectionTitle")
        self.lbl_funds_count = QLabel("")
        self.lbl_funds_count.setObjectName("Muted")
        top.addWidget(sec)
        top.addStretch(1)
        top.addWidget(self.lbl_funds_count)
        table_panel.addLayout(top)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["نماد", "قیمت پایانی", "تغییر روز", "NAV", "حباب", "سیگنال", "اطمینان"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.NoFocus)
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(QHeaderView.Stretch)
        header_view.setMinimumSectionSize(46)
        self.table.setMinimumWidth(600)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        table_panel.addWidget(self.table, 1)

        hint = QLabel(
            "قیمت‌ها به ریال است. NAV ارزش خالص دارایی هر واحد و «حباب» درصد اختلاف قیمت با NAV است. "
            "فقط صندوق‌های طلای قابل معامله در بورس تهران/کالا (داده از TSETMC). "
            "سیگنال‌ها کمکی برای تصمیم‌گیری‌اند و توصیه معاملاتی قطعی نیستند."
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        table_panel.addWidget(hint)
        table_wrap = QWidget()
        table_wrap.setLayout(table_panel)
        table_wrap.setMinimumWidth(620)
        table_wrap.setMaximumWidth(720)
        lay.addWidget(table_wrap, 5)

        # --- chart + signal (left side in RTL) -------------------------- #
        detail = QVBoxLayout()
        detail.setSpacing(8)
        chart_top = QHBoxLayout()
        self.lbl_chart_title = QLabel("یک صندوق را از فهرست انتخاب کنید")
        self.lbl_chart_title.setObjectName("SectionTitle")
        chart_top.addWidget(self.lbl_chart_title)
        chart_top.addStretch(1)
        self.lbl_chart_price = QLabel("")
        self.lbl_chart_price.setObjectName("BigValue")
        chart_top.addWidget(self.lbl_chart_price)
        self.lbl_chart_change = QLabel("")
        chart_top.addWidget(self.lbl_chart_change)
        detail.addLayout(chart_top)

        self.chart = CandlestickChart()
        detail.addWidget(self.chart, 5)

        panel = QFrame()
        panel.setObjectName("SignalPanel")
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(14, 12, 14, 12)
        pl.setSpacing(8)
        top_row = QHBoxLayout()
        top_row.setSpacing(22)
        self.badge = QLabel("—")
        self.badge.setObjectName("SignalHold")
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setMinimumWidth(130)
        top_row.addWidget(self.badge)

        def metric(caption: str) -> tuple[QVBoxLayout, QLabel]:
            box = QVBoxLayout()
            box.setSpacing(0)
            cap = QLabel(caption)
            cap.setObjectName("MetricTitle")
            val = QLabel("—")
            val.setObjectName("MetricValue")
            box.addWidget(cap)
            box.addWidget(val)
            return box, val

        box, self.lbl_conf = metric("اطمینان")
        top_row.addLayout(box)
        box, self.lbl_score = metric("امتیاز خالص (−۱ تا +۱)")
        top_row.addLayout(box)
        box, self.lbl_price = metric("قیمت مبنا (ریال)")
        top_row.addLayout(box)
        box, self.lbl_levels = metric("حد ضرر / هدف بر پایه ATR (ریال)")
        top_row.addLayout(box)
        top_row.addStretch(1)
        pl.addLayout(top_row)

        self.lbl_summary = QLabel("برای مشاهده سیگنال، یک صندوق را انتخاب کنید.")
        self.lbl_summary.setWordWrap(True)
        pl.addWidget(self.lbl_summary)
        self.lbl_market_note = QLabel("")
        self.lbl_market_note.setObjectName("Muted")
        self.lbl_market_note.setWordWrap(True)
        pl.addWidget(self.lbl_market_note)
        detail.addWidget(panel)

        reasons_title = QLabel("دلایل سیگنال (به ترتیب اثر بر امتیاز)")
        reasons_title.setObjectName("SectionTitle")
        detail.addWidget(reasons_title)
        self.reasons_list = QTextBrowser()
        self.reasons_list.setOpenExternalLinks(False)
        self.reasons_list.setFocusPolicy(Qt.NoFocus)
        self.reasons_list.setMinimumHeight(150)
        detail.addWidget(self.reasons_list, 3)

        lay.addLayout(detail, 7)
        return page

    def _build_backtest_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(9)

        controls = QHBoxLayout()
        controls.setSpacing(6)

        def add_control(text: str, widget: QWidget) -> None:
            label = QLabel(text)
            label.setObjectName("Muted")
            controls.addWidget(label)
            controls.addWidget(widget)

        self.bt_symbol = QComboBox()
        self.bt_symbol.setMinimumWidth(150)
        add_control("صندوق:", self.bt_symbol)
        self.bt_days = QSpinBox()
        self.bt_days.setRange(60, 3000)
        self.bt_days.setSingleStep(30)
        self.bt_days.setSuffix(" روز")
        self.bt_days.setValue(self.settings.backtest_days)
        add_control("بازه:", self.bt_days)
        self.bt_fee = QDoubleSpinBox()
        self.bt_fee.setRange(0.0, 5.0)
        self.bt_fee.setDecimals(2)
        self.bt_fee.setSingleStep(0.05)
        self.bt_fee.setSuffix(" ٪ هر طرف")
        self.bt_fee.setValue(self.settings.fee_bps / 100.0)
        add_control("هزینه:", self.bt_fee)
        self.bt_slip = QDoubleSpinBox()
        self.bt_slip.setRange(0.0, 5.0)
        self.bt_slip.setDecimals(2)
        self.bt_slip.setSingleStep(0.05)
        self.bt_slip.setSuffix(" ٪ هر طرف")
        self.bt_slip.setValue(self.settings.slippage_bps / 100.0)
        add_control("لغزش:", self.bt_slip)
        self.bt_tune = QCheckBox("تنظیم خودکار آستانه‌ها روی داده")
        self.bt_tune.setToolTip("آستانه‌های خرید و فروش روی همان داده آزمایش و بهترین انتخاب می‌شود (ممکن است بیش‌برازش باشد)")
        controls.addWidget(self.bt_tune)
        controls.addStretch(1)
        self.btn_run_bt = QPushButton("اجرای بک‌تست")
        self.btn_run_bt.setObjectName("PrimaryButton")
        self.btn_run_bt.clicked.connect(self.run_backtest)
        controls.addWidget(self.btn_run_bt)
        lay.addLayout(controls)

        card = QFrame()
        card.setObjectName("Card")
        grid = QGridLayout(card)
        grid.setContentsMargins(14, 10, 14, 10)
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(6)
        metric_defs = [
            ("trades", "تعداد معامله"),
            ("win", "درصد برد"),
            ("ret", "بازدهی استراتژی"),
            ("bench", "بازدهی نگه داشتن صندوق"),
            ("dd", "بیشترین افت سرمایه"),
            ("bench_dd", "افت سرمایه نگه داشتن"),
            ("pf", "ضریب سود"),
            ("avg", "میانگین هر معامله"),
            ("exposure", "زمان حضور در بازار"),
            ("final", "موجودی نهایی (ریال)"),
        ]
        self.bt_metrics: dict[str, QLabel] = {}
        for idx, (key, title) in enumerate(metric_defs):
            col, row = idx % 5, idx // 5
            box = QVBoxLayout()
            box.setSpacing(0)
            cap = QLabel(title)
            cap.setObjectName("MetricTitle")
            val = QLabel("—")
            val.setObjectName("MetricValue")
            box.addWidget(cap)
            box.addWidget(val)
            wrap = QWidget()
            wrap.setLayout(box)
            grid.addWidget(wrap, row, col)
            self.bt_metrics[key] = val
        lay.addWidget(card)

        self.bt_verdict = QLabel("برای شروع، صندوق و بازه را انتخاب کنید و «اجرای بک‌تست» را بزنید.")
        self.bt_verdict.setWordWrap(True)
        lay.addWidget(self.bt_verdict)
        self.bt_status = QLabel("")
        self.bt_status.setObjectName("Muted")
        lay.addWidget(self.bt_status)

        self.bt_chart = EquityChart()
        lay.addWidget(self.bt_chart, 4)

        trades_title = QLabel("معامله‌ها")
        trades_title.setObjectName("SectionTitle")
        lay.addWidget(trades_title)
        self.bt_trades = QTableWidget(0, 7)
        self.bt_trades.setHorizontalHeaderLabels(
            ["تاریخ خرید", "قیمت خرید", "تاریخ فروش", "قیمت فروش", "سود/ضرر", "سود/ضرر (ریال)", "علت خروج"]
        )
        self.bt_trades.verticalHeader().setVisible(False)
        self.bt_trades.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.bt_trades.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.bt_trades.setAlternatingRowColors(True)
        self.bt_trades.setShowGrid(False)
        self.bt_trades.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.bt_trades.setMaximumHeight(150)
        lay.addWidget(self.bt_trades)

        note = QLabel(
            "روش: سیگنال روی قیمت پایانی روز t محاسبه و در قیمت بازگشایی روز t+1 اجرا می‌شود (بدون نگاه به آینده). "
            "هزینه و لغزش در هر دو سمت خرید و فروش لحاظ شده است. تاریخچه NAV در دسترس نیست، پس نشانگر حباب NAV "
            "در بک‌تست خنثی است. نتیجه گذشته تضمینی برای آینده نیست."
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        return page

    def _build_settings_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.viewport().setStyleSheet("background-color: #12161c;")
        inner = QWidget()
        inner.setObjectName("SettingsInner")
        inner.setAttribute(Qt.WA_StyledBackground, True)
        inner.setStyleSheet("#SettingsInner { background-color: #12161c; border-radius: 10px; }")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(14, 10, 14, 14)
        lay.setSpacing(10)

        # weights
        w_group = QGroupBox("وزن نشانگرها در امتیاز نهایی (۰ تا ۱ — هنگام ذخیره نرمال می‌شوند)")
        w_grid = QGridLayout(w_group)
        w_grid.setHorizontalSpacing(14)
        w_grid.setVerticalSpacing(6)
        self.weight_spins: dict[str, QDoubleSpinBox] = {}
        for idx, key in enumerate(INDICATOR_KEYS):
            row, col = idx % 6, (idx // 6) * 2
            label = QLabel(INDICATOR_LABELS_FA[key])
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 1.0)
            spin.setDecimals(2)
            spin.setSingleStep(0.01)
            spin.setMinimumWidth(90)
            self.weight_spins[key] = spin
            w_grid.addWidget(label, row, col)
            w_grid.addWidget(spin, row, col + 1)
        lay.addWidget(w_group)

        # thresholds
        t_group = QGroupBox("آستانه‌های سیگنال")
        t_row = QHBoxLayout(t_group)
        t_row.setSpacing(8)
        lbl_buy = QLabel("آستانه خرید:")
        self.spin_buy = QDoubleSpinBox()
        self.spin_buy.setRange(0.02, 0.95)
        self.spin_buy.setDecimals(2)
        self.spin_buy.setSingleStep(0.01)
        lbl_sell = QLabel("آستانه فروش:")
        self.spin_sell = QDoubleSpinBox()
        self.spin_sell.setRange(-0.95, -0.02)
        self.spin_sell.setDecimals(2)
        self.spin_sell.setSingleStep(0.01)
        t_row.addWidget(lbl_buy)
        t_row.addWidget(self.spin_buy)
        t_row.addSpacing(16)
        t_row.addWidget(lbl_sell)
        t_row.addWidget(self.spin_sell)
        t_row.addSpacing(16)
        t_hint = QLabel("امتیاز ≥ آستانه خرید ← «خرید» | امتیاز ≤ آستانه فروش ← «فروش» | در غیر این صورت «نگه دار»")
        t_hint.setObjectName("Muted")
        t_hint.setWordWrap(True)
        t_row.addWidget(t_hint, 1)
        lay.addWidget(t_group)

        # refresh + display
        r_group = QGroupBox("به‌روزرسانی و نمایش")
        r_grid = QGridLayout(r_group)
        r_grid.setHorizontalSpacing(10)
        r_grid.setVerticalSpacing(8)
        lbl_interval = QLabel("فاصله به‌روزرسانی خودکار در ساعت بازار (ثانیه):")
        self.spin_interval = QSpinBox()
        self.spin_interval.setRange(15, 3600)
        self.spin_interval.setSingleStep(15)
        self.chk_auto = QCheckBox("به‌روزرسانی خودکار در ساعت بازار فعال باشد")
        self.chk_notify = QCheckBox("اعلان دسکتاپ هنگام تغییر سیگنال")
        lbl_chart = QLabel("تعداد کندل نمودار:")
        self.spin_chart = QSpinBox()
        self.spin_chart.setRange(30, 300)
        self.spin_chart.setSingleStep(10)
        lbl_hist = QLabel("عمق تاریخچه برای به‌روزرسانی (روز):")
        self.spin_hist = QSpinBox()
        self.spin_hist.setRange(60, 3000)
        self.spin_hist.setSingleStep(60)
        self.spin_hist.setToolTip("برای بک‌تست بلندمدت از دکمه «دریافت کامل تاریخچه» استفاده کنید")
        r_grid.addWidget(lbl_interval, 0, 0)
        r_grid.addWidget(self.spin_interval, 0, 1)
        r_grid.addWidget(self.chk_auto, 0, 2, 1, 2)
        r_grid.addWidget(lbl_chart, 1, 0)
        r_grid.addWidget(self.spin_chart, 1, 1)
        r_grid.addWidget(self.chk_notify, 1, 2, 1, 2)
        r_grid.addWidget(lbl_hist, 2, 0)
        r_grid.addWidget(self.spin_hist, 2, 1)
        r_grid.setColumnStretch(3, 1)
        lay.addWidget(r_group)

        # backtest defaults
        b_group = QGroupBox("پیش‌فرض‌های بک‌تست")
        b_grid = QGridLayout(b_group)
        b_grid.setHorizontalSpacing(10)
        b_grid.setVerticalSpacing(8)
        lbl_bd = QLabel("بازه پیش‌فرض بک‌تست (روز):")
        self.spin_bt_days = QSpinBox()
        self.spin_bt_days.setRange(60, 3000)
        self.spin_bt_days.setSingleStep(30)
        lbl_fee = QLabel("هزینه معامله (درصد هر طرف):")
        self.spin_fee = QDoubleSpinBox()
        self.spin_fee.setRange(0.0, 5.0)
        self.spin_fee.setDecimals(2)
        self.spin_fee.setSingleStep(0.05)
        lbl_slip = QLabel("لغزش قیمت (درصد هر طرف):")
        self.spin_slip = QDoubleSpinBox()
        self.spin_slip.setRange(0.0, 5.0)
        self.spin_slip.setDecimals(2)
        self.spin_slip.setSingleStep(0.05)
        lbl_cap = QLabel("سرمایه اولیه (تومان):")
        self.spin_cap = QDoubleSpinBox()
        self.spin_cap.setRange(1_000_000.0, 1e12)
        self.spin_cap.setDecimals(0)
        self.spin_cap.setSingleStep(10_000_000.0)
        b_grid.addWidget(lbl_bd, 0, 0)
        b_grid.addWidget(self.spin_bt_days, 0, 1)
        b_grid.addWidget(lbl_cap, 0, 2)
        b_grid.addWidget(self.spin_cap, 0, 3)
        b_grid.addWidget(lbl_fee, 1, 0)
        b_grid.addWidget(self.spin_fee, 1, 1)
        b_grid.addWidget(lbl_slip, 1, 2)
        b_grid.addWidget(self.spin_slip, 1, 3)
        b_grid.setColumnStretch(4, 1)
        lay.addWidget(b_group)

        save_row = QHBoxLayout()
        self.btn_save = QPushButton("ذخیره تنظیمات")
        self.btn_save.setObjectName("PrimaryButton")
        self.btn_save.clicked.connect(self.save_settings)
        self.btn_defaults = QPushButton("بازگردانی پیش‌فرض‌ها")
        self.btn_defaults.clicked.connect(self._restore_defaults)
        save_row.addWidget(self.btn_save)
        save_row.addWidget(self.btn_defaults)
        self.lbl_settings_msg = QLabel("")
        self.lbl_settings_msg.setObjectName("Muted")
        save_row.addWidget(self.lbl_settings_msg, 1)
        lay.addLayout(save_row)

        info = QLabel(
            f"نسخه {fa_digits(APP_VERSION)} | پوشه داده: {self.paths.data_dir}\n"
            "حریم خصوصی: هیچ داده‌ای ارسال نمی‌شود؛ تنها اتصال شبکه، دریافت داده از cdn.tsetmc.com است."
        )
        info.setObjectName("Muted")
        info.setWordWrap(True)
        lay.addWidget(info)
        lay.addStretch(1)
        scroll.setWidget(inner)
        return scroll

    def _setup_tray(self) -> None:
        self._tray = None
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return
            self._tray = QSystemTrayIcon(self._make_icon(), self)
            self._tray.setToolTip("ویرو — سیگنال صندوق‌های طلا")
            self._tray.show()
        except Exception:
            self._tray = None

    @staticmethod
    def _make_icon() -> QIcon:
        pixmap = QPixmap(64, 64)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(GOLD))
        painter.drawEllipse(4, 4, 56, 56)
        painter.setPen(QColor("#141007"))
        font = QFont("Vazirmatn", 26)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(pixmap.rect(), Qt.AlignCenter, "و")
        painter.end()
        return QIcon(pixmap)

    # ------------------------------------------------------------------ #
    # Data display
    # ------------------------------------------------------------------ #
    def _load_from_storage(self, keep_selection: bool = False) -> None:
        previous = self.current_symbol
        self.quotes_cache = self.service.quotes()
        self._fill_table(self.quotes_cache)
        self._refresh_fund_choices()
        self._apply_market_badge()
        self._update_last_refresh_label()

        target_symbol: Optional[str] = None
        if keep_selection and previous:
            target_symbol = previous
        if target_symbol is None:
            with_data = next((q for q in self.quotes_cache if q.price > 0), None)
            if with_data is not None:
                target_symbol = with_data.symbol
            else:
                resolved = next((q for q in self.quotes_cache if q.ins_code), None)
                target_symbol = resolved.symbol if resolved else None
        if target_symbol:
            self._select_symbol(target_symbol)

    def _fill_table(self, quotes: list[FundQuote]) -> None:
        self.table.blockSignals(True)
        self.table.clearContents()
        self.table.setRowCount(len(quotes))
        for row, q in enumerate(quotes):
            price_txt = fa_number(q.price) if q.price > 0 else "—"
            change_txt = fa_pct(q.change_pct) if q.change_pct is not None else "—"
            nav_txt = fa_number(q.nav) if q.nav else "—"
            bubble_txt = fa_pct(q.bubble_pct) if q.bubble_pct is not None else "—"
            signal_txt = ACTION_FA.get(q.action, "—") if q.action else "—"
            conf_txt = f"{fa_digits(f'{q.confidence:.0f}')}٪" if q.confidence is not None else "—"

            cells = [
                (q.symbol, QColor("#e8ecf1") if not q.error else QColor(MUTED)),
                (price_txt, QColor("#e8ecf1")),
                (change_txt, _change_color(q.change_pct)),
                (nav_txt, QColor("#cfd6e0")),
                (bubble_txt, _bubble_color(q.bubble_pct)),
                (signal_txt, QColor(SIGNAL_COLORS.get(q.action or "", MUTED))),
                (conf_txt, QColor("#cfd6e0")),
            ]
            for col, (text, color) in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignCenter)
                item.setForeground(color)
                if col == 0:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                    item.setData(Qt.UserRole, q.symbol)
                    if q.error:
                        item.setToolTip(q.error)
                if col == 1 and q.date:
                    item.setToolTip(f"تاریخ آخرین داده: {q.date}")
                self.table.setItem(row, col, item)
        self.table.blockSignals(False)
        self.lbl_funds_count.setText(f"{fa_digits(len(quotes))} صندوق")

    def _refresh_fund_choices(self) -> None:
        previous = self.bt_symbol.currentData()
        self.bt_symbol.blockSignals(True)
        self.bt_symbol.clear()
        for fund in self.service.storage.list_funds():
            if fund.resolved:
                self.bt_symbol.addItem(f"{fund.symbol} — {fund.name}", fund.symbol)
        self.bt_symbol.blockSignals(False)
        if previous is not None:
            idx = self.bt_symbol.findData(previous)
            if idx >= 0:
                self.bt_symbol.setCurrentIndex(idx)
        elif self.current_symbol:
            idx = self.bt_symbol.findData(self.current_symbol)
            if idx >= 0:
                self.bt_symbol.setCurrentIndex(idx)

    def _select_symbol(self, symbol: str) -> None:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.data(Qt.UserRole) == symbol:
                self.table.blockSignals(True)
                self.table.selectRow(row)
                self.table.scrollToItem(item)
                self.table.blockSignals(False)
                self._show_fund(symbol)
                return

    def _on_selection_changed(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        item = self.table.item(rows[0].row(), 0)
        if item is None:
            return
        symbol = item.data(Qt.UserRole)
        if symbol:
            self._show_fund(symbol)

    def _show_fund(self, symbol: str) -> None:
        self.current_symbol = symbol
        fund = self.service.storage.get_fund(symbol)
        if fund is None or not fund.resolved or not fund.ins_code:
            self.chart.clear("کد این صندوق هنوز مشخص نشده است. «به‌روزرسانی» را بزنید.")
            self.lbl_chart_title.setText(symbol)
            self.lbl_chart_price.setText("")
            self.lbl_chart_change.setText("")
            return

        bars = self.service.storage.get_candles(
            fund.ins_code, limit=max(260, self.settings.chart_bars)
        )
        quote = next((q for q in self.quotes_cache if q.symbol == symbol), None)
        self.lbl_chart_title.setText(f"{fund.symbol} — {fund.name}")
        if quote is not None and quote.price > 0:
            self.lbl_chart_price.setText(f"{fa_number(quote.price)} ریال")
            self.lbl_chart_change.setText(fa_pct(quote.change_pct))
            self.lbl_chart_change.setStyleSheet(f"color: {_hex(_change_color(quote.change_pct))}; font-weight: 700;")
        else:
            self.lbl_chart_price.setText("")
            self.lbl_chart_change.setText("")

        if bars:
            closes = [c.close for c in bars]
            overlays = {"SMA۲۰": sma(closes, 20), "SMA۵۰": sma(closes, 50)}
            self.chart.set_data(
                bars, title=f"{fund.symbol} ({fund.latin_symbol})", overlays=overlays, max_bars=self.settings.chart_bars
            )
        else:
            self.chart.clear("داده‌ای برای این صندوق ذخیره نشده است. «به‌روزرسانی» را بزنید.")

        result = self.service.compute_signal(fund)
        self._display_signal(result)

    def _display_signal(self, result: SignalResult) -> None:
        name = ACTION_FA.get(result.action, result.action)
        self.badge.setText(name if result.confidence > 0 else "—")
        badge_names = {"BUY": "SignalBuy", "SELL": "SignalSell", "HOLD": "SignalHold"}
        self.badge.setObjectName(badge_names.get(result.action, "SignalHold"))
        self.badge.style().unpolish(self.badge)
        self.badge.style().polish(self.badge)

        self.lbl_conf.setText(f"{fa_digits(f'{result.confidence:.0f}')}٪")
        sign = "+" if result.score > 0 else ""
        self.lbl_score.setText(f"{sign}{fa_number(result.score, 2)}")
        self.lbl_price.setText(fa_number(result.price) if result.price > 0 else "—")
        if result.stop_loss is not None and result.take_profit is not None:
            self.lbl_levels.setText(f"{fa_number(result.stop_loss)} / {fa_number(result.take_profit)}")
        else:
            self.lbl_levels.setText("—")

        self.lbl_summary.setText(result.summary_fa)
        notes = []
        if not result.market_open and result.market_note_fa:
            notes.append(result.market_note_fa)
        if result.data_date:
            notes.append(f"آخرین داده استفاده‌شده: {fa_digits(result.data_date)}")
        self.lbl_market_note.setText(" | ".join(notes))

        parts: list[str] = []
        for reason in result.reasons:
            sign = "+" if reason.contribution > 0 else ""
            if reason.contribution > 0.01:
                color = GREEN
            elif reason.contribution < -0.01:
                color = RED
            else:
                color = MUTED
            parts.append(
                f'<p style="margin:7px 2px; color:{color};">'
                f"• <b>{html.escape(reason.label_fa)}</b>: {html.escape(reason.text_fa)} "
                f'<span style="color:{MUTED};">[سهم در امتیاز: {sign}{fa_number(reason.contribution, 2)}]</span>'
                "</p>"
            )
        if parts:
            body = "".join(parts)
        else:
            body = f'<p style="margin:8px 2px; color:{MUTED};">هنوز دلیلی برای نمایش وجود ندارد.</p>'
        self.reasons_list.setHtml(f'<div dir="rtl">{body}</div>')

    # ------------------------------------------------------------------ #
    # Market badge / timers
    # ------------------------------------------------------------------ #
    def _apply_market_badge(self) -> None:
        state = self.service.market_state()
        self.market_badge.setText(state.label_fa)
        self.market_badge.setToolTip(state.note_fa)
        if state.is_open:
            self.market_badge.setStyleSheet(
                "background-color: #12301c; color: #4fd168; border: 1px solid #1f5c32;"
            )
        else:
            self.market_badge.setStyleSheet(
                "background-color: #1b222c; color: #cfd6e0; border: 1px solid #2a313c;"
            )

    def _update_last_refresh_label(self) -> None:
        last = self.service.storage.get_meta("last_refresh", "")
        if last:
            self.lbl_updated.setText(f"آخرین به‌روزرسانی: {fa_digits(last.replace('T', ' ')[:16])}")
        else:
            self.lbl_updated.setText("هنوز به‌روزرسانی نشده")

    def _configure_timers(self) -> None:
        interval_ms = max(15, int(self.settings.refresh_interval_sec)) * 1000
        self._refresh_timer.setInterval(interval_ms)
        self._badge_timer.setInterval(30_000)

    def _auto_tick(self) -> None:
        self._apply_market_badge()
        if not self.settings.auto_refresh or self._refreshing:
            return
        if self.service.market_state().is_open:
            self.start_refresh(full=False)

    # ------------------------------------------------------------------ #
    # Refresh workers
    # ------------------------------------------------------------------ #
    def start_refresh(self, full: bool = False, fund: Optional[Fund] = None) -> None:
        if self._refreshing:
            return
        self._refreshing = True
        self.btn_refresh.setEnabled(False)
        self.btn_full.setEnabled(False)
        self.btn_refresh.setText("در حال به‌روزرسانی…")
        self.statusBar().showMessage("در حال اتصال به TSETMC…")
        worker = RefreshWorker(self.service, full=full, fund=fund, parent=self)
        worker.progress.connect(self._on_refresh_progress)
        worker.finished_ok.connect(self._on_refresh_done)
        worker.failed.connect(self._on_refresh_failed)
        worker.finished.connect(lambda: self._cleanup_worker(worker))
        self._workers.append(worker)
        worker.start()

    def _cleanup_worker(self, worker: RefreshWorker) -> None:
        if worker in self._workers:
            self._workers.remove(worker)
        worker.deleteLater()

    def _reset_refresh_buttons(self) -> None:
        self._refreshing = False
        self.btn_refresh.setEnabled(True)
        self.btn_full.setEnabled(True)
        self.btn_refresh.setText("به‌روزرسانی")

    def _on_refresh_progress(self, index: int, total: int, symbol: str) -> None:
        self.statusBar().showMessage(
            f"دریافت داده و محاسبه سیگنال: {symbol} ({fa_digits(index + 1)} از {fa_digits(total)})"
        )

    def _on_refresh_done(self, payload: object) -> None:
        self._reset_refresh_buttons()
        if not isinstance(payload, dict):
            self.statusBar().showMessage("پاسخ نامعتبر از به‌روزرسانی", 10000)
            return
        previous_actions = {q.symbol: q.action for q in self.quotes_cache}

        if payload.get("single"):
            symbol = str(payload.get("symbol") or "")
            err = payload.get("error")
            result = payload.get("result")
            if err:
                self.statusBar().showMessage(f"خطا در به‌روزرسانی «{symbol}»: {err}", 12000)
            else:
                if result is not None:
                    old = previous_actions.get(symbol)
                    if old and old != result.action:
                        self._notify_change(symbol, old, result)
                self.statusBar().showMessage(f"«{symbol}» به‌روزرسانی شد.", 8000)
        else:
            summary = payload.get("summary") or {}
            signals: dict[str, SignalResult] = summary.get("signals") or {}
            errors: dict[str, str] = summary.get("errors") or {}
            for symbol, result in signals.items():
                old = previous_actions.get(symbol)
                if old and old != result.action:
                    self._notify_change(symbol, old, result)
            if errors:
                first_symbol, first_error = next(iter(errors.items()))
                message = (
                    f"به‌روزرسانی: {fa_digits(summary.get('ok', 0))} موفق، {fa_digits(len(errors))} ناموفق. "
                    f"نمونه خطا — {first_symbol}: {first_error}"
                )
                self.statusBar().showMessage(message, 15000)
            else:
                self.statusBar().showMessage(
                    f"همه {fa_digits(summary.get('total', 0))} صندوق به‌روزرسانی شدند.", 10000
                )
        self._load_from_storage(keep_selection=True)
        if self.current_symbol:
            self._show_fund(self.current_symbol)

    def _on_refresh_failed(self, message: str) -> None:
        self._reset_refresh_buttons()
        self.statusBar().showMessage(message, 15000)

    def _notify_change(self, symbol: str, old_action: str, result: SignalResult) -> None:
        title = "ویرو — تغییر سیگنال"
        text = (
            f"سیگنال «{symbol}» از «{ACTION_FA.get(old_action, old_action)}» به «{result.action_fa}» تغییر کرد "
            f"(اطمینان {fa_digits(f'{result.confidence:.0f}')}٪)."
        )
        self.notifications_log.append((title, text))
        self.notification_emitted.emit(title, text)
        if not self.settings.notifications:
            return
        if self._tray is not None:
            try:
                self._tray.showMessage(title, text, QSystemTrayIcon.Information, 8000)
            except Exception:
                pass

    # ------------------------------------------------------------------ #
    # Backtest
    # ------------------------------------------------------------------ #
    def run_backtest(self) -> None:
        if self._bt_worker is not None:
            return
        symbol = self.bt_symbol.currentData()
        if not symbol:
            self.bt_verdict.setText("ابتدا «به‌روزرسانی» را بزنید تا صندوق‌ها شناسایی شوند.")
            return
        fund = self.service.storage.get_fund(symbol)
        if fund is None or not fund.resolved:
            self.bt_verdict.setText("این صندوق هنوز کد نماد (insCode) ندارد.")
            return
        cfg = BacktestConfig(
            initial_capital=self.settings.initial_capital,
            fee_bps=self.bt_fee.value() * 100.0,
            slippage_bps=self.bt_slip.value() * 100.0,
            buy_threshold=self.settings.buy_threshold,
            sell_threshold=self.settings.sell_threshold,
            weights=self.settings.normalized_weights(),
            warmup_bars=60,
        )
        self.btn_run_bt.setEnabled(False)
        self.btn_run_bt.setText("در حال اجرا…")
        self.bt_status.setText("در حال آماده‌سازی…")
        worker = BacktestWorker(
            self.service, fund, self.bt_days.value(), self.bt_tune.isChecked(), cfg=cfg, parent=self
        )
        worker.progress.connect(self.bt_status.setText)
        worker.finished_ok.connect(self._on_backtest_done)
        worker.failed.connect(self._on_backtest_failed)
        worker.finished.connect(self._cleanup_bt_worker)
        self._bt_worker = worker
        worker.start()

    def _cleanup_bt_worker(self) -> None:
        worker = self._bt_worker
        self._bt_worker = None
        self.btn_run_bt.setEnabled(True)
        self.btn_run_bt.setText("اجرای بک‌تست")
        if worker is not None:
            worker.deleteLater()

    def _on_backtest_done(self, result: object, table: object) -> None:
        if not isinstance(result, BacktestResult):
            return
        r = result
        m = self.bt_metrics
        m["trades"].setText(fa_digits(r.num_trades))
        m["win"].setText(fa_pct(r.win_rate_pct))
        m["ret"].setText(fa_pct(r.total_return_pct))
        m["ret"].setStyleSheet(f"color: {_hex(_change_color(r.total_return_pct))};")
        m["bench"].setText(fa_pct(r.benchmark_return_pct))
        m["bench"].setStyleSheet(f"color: {_hex(_change_color(r.benchmark_return_pct))};")
        m["dd"].setText(f"{fa_number(r.max_drawdown_pct, 1)}٪")
        m["bench_dd"].setText(f"{fa_number(r.benchmark_max_drawdown_pct, 1)}٪")
        m["pf"].setText("—" if r.profit_factor is None else fa_number(r.profit_factor, 2))
        m["avg"].setText("—" if r.avg_trade_pct is None else fa_pct(r.avg_trade_pct))
        m["exposure"].setText(f"{fa_number(r.exposure_pct, 0)}٪")
        m["final"].setText(fa_number(r.final_equity))

        verdict = r.verdict_fa
        if table:
            verdict += (
                f" آستانه‌های منتخب روی همین داده: خرید {fa_number(r.buy_threshold, 2)} و "
                f"فروش {fa_number(r.sell_threshold, 2)} (از میان {fa_digits(len(table))} ترکیب آزمایش‌شده)."
            )
        self.bt_verdict.setText(verdict)
        fee_txt = fa_number(r.fee_bps / 100.0, 2)
        slip_txt = fa_number(r.slippage_bps / 100.0, 2)
        self.bt_status.setText(
            f"بازه {fa_digits(r.start_date)} تا {fa_digits(r.end_date)} | {fa_digits(r.bars)} کندل | "
            f"هزینه {fee_txt}٪ و لغزش {slip_txt}٪ در هر طرف"
        )
        self.bt_chart.set_data(r.equity_curve, r.benchmark_curve, r.initial_capital)

        self.bt_trades.setRowCount(len(r.trades))
        for row, t in enumerate(r.trades):
            values = [
                fa_digits(t.entry_date),
                fa_number(t.entry_price),
                fa_digits(t.exit_date),
                fa_number(t.exit_price),
                fa_pct(t.pnl_pct),
                fa_number(t.pnl),
                t.exit_reason,
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignCenter)
                if col == 4:
                    item.setForeground(_change_color(t.pnl_pct))
                self.bt_trades.setItem(row, col, item)

    def _on_backtest_failed(self, message: str) -> None:
        self.bt_verdict.setText(f"بک‌تست انجام نشد: {message}")
        self.bt_status.setText("")
        self.bt_chart.clear()

    # ------------------------------------------------------------------ #
    # Settings
    # ------------------------------------------------------------------ #
    def _populate_settings_tab(self, source: Optional[Settings] = None) -> None:
        s = source or self.settings
        weights = s.normalized_weights()
        for key, spin in self.weight_spins.items():
            spin.setValue(weights.get(key, 0.0))
        self.spin_buy.setValue(s.buy_threshold)
        self.spin_sell.setValue(s.sell_threshold)
        self.spin_interval.setValue(s.refresh_interval_sec)
        self.chk_auto.setChecked(s.auto_refresh)
        self.chk_notify.setChecked(s.notifications)
        self.spin_chart.setValue(s.chart_bars)
        self.spin_hist.setValue(s.history_days)
        self.spin_bt_days.setValue(s.backtest_days)
        self.spin_fee.setValue(s.fee_bps / 100.0)
        self.spin_slip.setValue(s.slippage_bps / 100.0)
        self.spin_cap.setValue(s.initial_capital / 10.0)  # rials -> toman

    def _collect_settings(self) -> Settings:
        return Settings(
            weights={key: spin.value() for key, spin in self.weight_spins.items()},
            buy_threshold=self.spin_buy.value(),
            sell_threshold=self.spin_sell.value(),
            refresh_interval_sec=self.spin_interval.value(),
            auto_refresh=self.chk_auto.isChecked(),
            notifications=self.chk_notify.isChecked(),
            history_days=self.spin_hist.value(),
            backtest_days=self.spin_bt_days.value(),
            initial_capital=self.spin_cap.value() * 10.0,  # toman -> rials
            fee_bps=self.spin_fee.value() * 100.0,
            slippage_bps=self.spin_slip.value() * 100.0,
            chart_bars=self.spin_chart.value(),
            holidays=list(self.settings.holidays),
        ).sanitize()

    def save_settings(self) -> None:
        try:
            new_settings = self._collect_settings()
            new_settings.save(self.paths.settings_path)
        except OSError as exc:
            self.lbl_settings_msg.setText(f"ذخیره تنظیمات ناموفق بود: {exc}")
            return
        self.settings = new_settings
        self.service.settings = new_settings
        self._populate_settings_tab(new_settings)
        self._configure_timers()
        self.lbl_settings_msg.setText("تنظیمات ذخیره شد؛ سیگنال‌ها با تنظیمات جدید محاسبه شدند.")
        # _load_from_storage(keep_selection=True) recomputes the current fund with the new settings.
        self._load_from_storage(keep_selection=True)

    def _restore_defaults(self) -> None:
        defaults = Settings(holidays=list(self.settings.holidays)).sanitize()
        self._populate_settings_tab(defaults)
        self.lbl_settings_msg.setText("مقادیر پیش‌فرض نمایش داده شد؛ برای اعمال، «ذخیره تنظیمات» را بزنید.")

    # ------------------------------------------------------------------ #
    # Window events
    # ------------------------------------------------------------------ #
    def closeEvent(self, event) -> None:  # noqa: N802
        self._refresh_timer.stop()
        self._badge_timer.stop()
        for worker in list(self._workers):
            worker.requestInterruption()
            worker.wait(1500)
        if self._bt_worker is not None:
            self._bt_worker.requestInterruption()
            self._bt_worker.wait(1500)
        if self._tray is not None:
            self._tray.hide()
        super().closeEvent(event)


def _hex(color: QColor) -> str:
    return color.name()


def _change_color(value: Optional[float]) -> QColor:
    if value is None:
        return QColor(MUTED)
    if value > 0:
        return QColor(GREEN)
    if value < 0:
        return QColor(RED)
    return QColor(MUTED)


def _bubble_color(value: Optional[float]) -> QColor:
    if value is None:
        return QColor(MUTED)
    if value > 3:
        return QColor(RED)
    if value < -3:
        return QColor(GREEN)
    return QColor(MUTED)
