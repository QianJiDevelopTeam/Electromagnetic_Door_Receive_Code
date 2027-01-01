"""Simple serial monitor for the STC32G8K64 electromagnetic-guide receiver.

Frame format (ASCII, one line per measurement):

    角度,通道2幅度,通道1幅度\r\n

UART settings: 115200 baud, 8 data bits, no parity, 1 stop bit.
"""

from __future__ import annotations

import csv
import ctypes
import math
import queue
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Deque, List, Optional, Tuple

import serial
from serial.tools import list_ports

from serial_protocol import InvalidLine, LineFrameParser, Sample


APP_TITLE = "电磁导航串口监测上位机"
FONT_FAMILY = "Microsoft YaHei UI"

# Palette
BG = "#0B1220"
PANEL = "#111C2E"
CARD = "#16243A"
PLOT_BG = "#0D1828"
BORDER = "#26364F"
GRID = "#203149"
TEXT = "#E7EEF8"
MUTED = "#8FA6C4"
DISABLED = "#243247"
DISABLED_TEXT = "#61738B"
ACCENT = "#38BDF8"
ACCENT_ACTIVE = "#7DD3FC"
GREEN = "#34D399"
RED = "#F87171"
DANGER = "#B91C1C"
DANGER_ACTIVE = "#DC2626"
RECORD_BG = "#7C3AED"
RECORD_ACTIVE = "#8B5CF6"
AMBER = "#FBBF24"
CYAN = "#22D3EE"
PINK = "#FB7185"

DEFAULT_BAUDRATE = 115200
BAUDRATE_CHOICES = ("115200", "9600", "57600", "230400", "460800", "921600")
PLOT_WINDOW_SECONDS = 10.0
PLOT_MAX_POINTS_PER_TRACE = 700
MAX_BUFFERED_SAMPLES = 20000
POLL_INTERVAL_MS = 33
STATS_INTERVAL_SECONDS = 0.25
RATE_WINDOW_SECONDS = 2.0


class CsvRecorder:
    """Append received measurements to a UTF-8 (BOM) CSV file."""

    HEADER = ("时间", "相对时间(s)", "角度(°)", "通道2幅度", "通道1幅度")

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._file = self.path.open("w", encoding="utf-8-sig", newline="")
        self._writer = csv.writer(self._file)
        self._writer.writerow(self.HEADER)
        self._file.flush()
        self._started = time.monotonic()
        self._closed = False
        self.count = 0

    def write(self, sample: Sample, when: Optional[datetime] = None) -> None:
        if self._closed:
            raise ValueError("recorder is already closed")
        when = when or datetime.now()
        elapsed = time.monotonic() - self._started
        timestamp = when.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        self._writer.writerow(
            (
                timestamp,
                f"{elapsed:.3f}",
                f"{sample.angle:.2f}",
                f"{sample.ch2:.2f}",
                f"{sample.ch1:.2f}",
            )
        )
        self.count += 1
        if self.count % 10 == 0:
            self._file.flush()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._file.flush()
        self._file.close()


def nice_axis(lo: float, hi: float, target_divisions: int = 4) -> Tuple[float, float, float]:
    """Return a readable (low, high, step) axis range."""

    if not (math.isfinite(lo) and math.isfinite(hi)):
        return 0.0, 1.0, 0.25
    if lo > hi:
        lo, hi = hi, lo
    if math.isclose(lo, hi, rel_tol=1e-12, abs_tol=1e-12):
        if lo == 0:
            hi = 1.0
        else:
            delta = abs(lo) * 0.1
            lo -= delta
            hi += delta

    span = hi - lo
    raw_step = span / max(1, target_divisions)
    magnitude = 10.0 ** math.floor(math.log10(raw_step))
    normalized = raw_step / magnitude
    if normalized <= 1.0:
        step = magnitude
    elif normalized <= 2.0:
        step = 2.0 * magnitude
    elif normalized <= 5.0:
        step = 5.0 * magnitude
    else:
        step = 10.0 * magnitude

    new_lo = math.floor((lo / step) + 1e-12) * step
    new_hi = math.ceil((hi / step) - 1e-12) * step
    if new_hi <= new_lo:
        new_hi = new_lo + step
    return new_lo, new_hi, step


def axis_ticks(lo: float, hi: float, step: float) -> List[float]:
    if step <= 0:
        return [lo]
    count = int(round((hi - lo) / step))
    ticks: List[float] = []
    for index in range(count + 1):
        value = lo + index * step
        if abs(value) < step * 1e-9:
            value = 0.0
        ticks.append(value)
    return ticks


def format_axis_tick(value: float, step: float) -> str:
    if abs(value) < step * 1e-9:
        value = 0.0
    if step >= 1.0:
        return f"{value:.0f}"
    if step >= 0.1:
        return f"{value:.1f}"
    if step >= 0.01:
        return f"{value:.2f}"
    return f"{value:.3g}"


def _decimate(points: List[Tuple[float, float]], limit: int) -> List[Tuple[float, float]]:
    if len(points) <= limit:
        return points
    stride = int(math.ceil(len(points) / limit))
    result = points[::stride]
    if result[-1] != points[-1]:
        result.append(points[-1])
    return result


class WaveformPlot(tk.Canvas):
    """Dependency-free real-time waveform canvas."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(
            master,
            bg=PLOT_BG,
            highlightthickness=0,
            width=760,
            height=390,
        )
        self._samples: List[Tuple[float, Sample]] = []
        self._window = PLOT_WINDOW_SECONDS
        self._empty_text = "打开串口后，实时曲线将显示在这里"
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, _event: tk.Event) -> None:
        self.redraw()

    def set_empty_text(self, text: str) -> None:
        self._empty_text = text
        if not self._samples:
            self.redraw()

    def clear_data(self, empty_text: Optional[str] = None) -> None:
        self._samples = []
        if empty_text is not None:
            self._empty_text = empty_text
        self.redraw()

    def set_data(self, samples: List[Tuple[float, Sample]], window: float) -> None:
        self._samples = samples
        self._window = window
        self.redraw()

    def _trace(
        self,
        points: List[Tuple[float, float]],
        latest: float,
        x0: float,
        x1: float,
        y0: float,
        y1: float,
        y_min: float,
        y_max: float,
        color: str,
    ) -> None:
        if not points:
            return
        start_time = latest - self._window
        span = max(self._window, 1e-9)
        x_span = max(x1 - x0, 1.0)
        y_span = max(y1 - y0, 1.0)
        value_span = max(y_max - y_min, 1e-12)

        coordinates: List[float] = []
        for timestamp, value in _decimate(points, PLOT_MAX_POINTS_PER_TRACE):
            x = x0 + ((timestamp - start_time) / span) * x_span
            y = y0 + (1.0 - (value - y_min) / value_span) * y_span
            x = min(max(x, x0), x1)
            y = min(max(y, y0), y1)
            coordinates.extend((x, y))

        if len(coordinates) == 2:
            x, y = coordinates
            self.create_oval(x - 2.5, y - 2.5, x + 2.5, y + 2.5, fill=color, outline="")
        elif len(coordinates) >= 4:
            self.create_line(
                *coordinates,
                fill=color,
                width=2,
                capstyle="round",
                joinstyle="round",
            )

    def _draw_grid(
        self,
        x0: float,
        x1: float,
        y0: float,
        y1: float,
        y_min: float,
        y_max: float,
        ticks: List[float],
        step: float,
        draw_time_labels: bool,
    ) -> None:
        value_span = max(y_max - y_min, 1e-12)
        y_span = max(y1 - y0, 1.0)
        for value in ticks:
            ratio = (value - y_min) / value_span
            y = y1 - ratio * y_span
            self.create_line(x0, y, x1, y, fill=GRID, width=1)
            self.create_text(
                x0 - 9,
                y,
                text=format_axis_tick(value, step),
                anchor="e",
                fill=MUTED,
                font=(FONT_FAMILY, 8),
            )

        for index in range(6):
            fraction = index / 5.0
            x = x0 + (x1 - x0) * fraction
            self.create_line(x, y0, x, y1, fill=GRID, width=1)
            if draw_time_labels:
                if index == 5:
                    label = "现在"
                else:
                    relative = -self._window + self._window * fraction
                    label = f"{relative:.0f}s"
                self.create_text(
                    x,
                    y1 + 13,
                    text=label,
                    anchor="center",
                    fill=MUTED,
                    font=(FONT_FAMILY, 8),
                )

    def redraw(self) -> None:
        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 1:
            width = int(self.cget("width"))
        if height <= 1:
            height = int(self.cget("height"))

        self.delete("all")
        left = 64.0
        right = float(width - 18)
        top_title_y = 17.0
        top_y0 = 36.0
        top_y1 = top_y0 + (height - top_y0 - 30.0) * 0.43
        bottom_title_y = top_y1 + 25.0
        bottom_y0 = bottom_title_y + 17.0
        bottom_y1 = float(height - 30)
        if right - left < 40 or bottom_y1 - bottom_y0 < 20:
            return

        # Angle panel: the firmware reports approximately -90..+90 degrees.
        angle_min, angle_max = -100.0, 100.0
        angle_ticks = [-90.0, -45.0, 0.0, 45.0, 90.0]
        self.create_rectangle(left, top_y0, right, top_y1, fill=PLOT_BG, outline=BORDER)
        self._draw_grid(
            left,
            right,
            top_y0,
            top_y1,
            angle_min,
            angle_max,
            angle_ticks,
            45.0,
            False,
        )
        self.create_text(
            left,
            top_title_y,
            text="角度（°）",
            anchor="w",
            fill=AMBER,
            font=(FONT_FAMILY, 10, "bold"),
        )

        if self._samples:
            latest = self._samples[-1][0]
            cutoff = latest - self._window
            visible = [item for item in self._samples if item[0] >= cutoff]
            if not visible:
                visible = self._samples[-1:]
            angle_points = [(timestamp, sample.angle) for timestamp, sample in visible]
            ch2_points = [(timestamp, sample.ch2) for timestamp, sample in visible]
            ch1_points = [(timestamp, sample.ch1) for timestamp, sample in visible]
        else:
            latest = 0.0
            angle_points = []
            ch2_points = []
            ch1_points = []

        amplitude_values = [value for _, value in ch2_points + ch1_points]
        if amplitude_values:
            low = min(0.0, min(amplitude_values))
            high = max(amplitude_values)
            if high <= low:
                high = low + 1.0
            high = low + (high - low) * 1.05
            amp_min, amp_max, amp_step = nice_axis(low, high)
        else:
            amp_min, amp_max, amp_step = 0.0, 1.0, 0.25
        amp_ticks = axis_ticks(amp_min, amp_max, amp_step)

        self.create_rectangle(
            left, bottom_y0, right, bottom_y1, fill=PLOT_BG, outline=BORDER
        )
        self._draw_grid(
            left,
            right,
            bottom_y0,
            bottom_y1,
            amp_min,
            amp_max,
            amp_ticks,
            amp_step,
            True,
        )
        self.create_text(
            left,
            bottom_title_y,
            text="通道 2 幅度",
            anchor="w",
            fill=PINK,
            font=(FONT_FAMILY, 10, "bold"),
        )
        self.create_text(
            left + 118,
            bottom_title_y,
            text="通道 1 幅度",
            anchor="w",
            fill=CYAN,
            font=(FONT_FAMILY, 10, "bold"),
        )

        if not self._samples:
            center_x = (left + right) / 2.0
            center_y = (top_y0 + bottom_y1) / 2.0
            box_width = 268.0
            self.create_rectangle(
                center_x - box_width / 2,
                center_y - 20,
                center_x + box_width / 2,
                center_y + 20,
                fill=PANEL,
                outline=BORDER,
            )
            self.create_text(
                center_x,
                center_y,
                text=self._empty_text,
                fill=MUTED,
                font=(FONT_FAMILY, 10),
            )
            return

        self._trace(
            angle_points,
            latest,
            left,
            right,
            top_y0,
            top_y1,
            angle_min,
            angle_max,
            AMBER,
        )
        self._trace(
            ch2_points,
            latest,
            left,
            right,
            bottom_y0,
            bottom_y1,
            amp_min,
            amp_max,
            PINK,
        )
        self._trace(
            ch1_points,
            latest,
            left,
            right,
            bottom_y0,
            bottom_y1,
            amp_min,
            amp_max,
            CYAN,
        )


def _make_button(
    parent: tk.Misc,
    text: str,
    command,
    *,
    bg: str,
    active_bg: str,
    fg: str = "#FFFFFF",
    padx: int = 15,
    pady: int = 8,
) -> tk.Button:
    return tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        activebackground=active_bg,
        fg=fg,
        activeforeground=fg,
        disabledforeground=DISABLED_TEXT,
        relief="flat",
        bd=0,
        highlightthickness=0,
        padx=padx,
        pady=pady,
        cursor="hand2",
        font=(FONT_FAMILY, 10, "bold"),
        takefocus=False,
    )


class EMSerialMonitorApp:
    """Tk application that reads, displays and records serial measurements."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1120x770")
        self.root.minsize(920, 670)
        self.root.configure(bg=BG)
        self.root.option_add("*Font", (FONT_FAMILY, 10))

        self._serial: Optional[serial.Serial] = None
        self._reader_thread: Optional[threading.Thread] = None
        self._stop_event: Optional[threading.Event] = None
        self._queue: Optional[queue.SimpleQueue] = None
        self._recorder: Optional[CsvRecorder] = None
        self._port_map: dict[str, str] = {}
        self._closing = False
        self._last_stats_time = 0.0

        self._samples: Deque[Tuple[float, Sample]] = deque(maxlen=MAX_BUFFERED_SAMPLES)
        self._arrival_times: Deque[float] = deque(maxlen=MAX_BUFFERED_SAMPLES)
        self._total_samples = 0
        self._invalid_lines = 0
        self._last_sample: Optional[Sample] = None

        self.port_var = tk.StringVar(value="")
        self.baud_var = tk.StringVar(value=str(DEFAULT_BAUDRATE))
        self.status_var = tk.StringVar(value="● 未连接")
        self.stats_var = tk.StringVar(value="等待串口连接")
        self.record_info_var = tk.StringVar(value="")

        self._configure_style()
        self._build_ui()
        self._set_connected_ui(False)
        self._refresh_ports()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(POLL_INTERVAL_MS, self._poll_serial)

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure(
            "Dark.TCombobox",
            fieldbackground=CARD,
            background=CARD,
            foreground=TEXT,
            arrowcolor=MUTED,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=6,
            font=(FONT_FAMILY, 10),
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[
                ("readonly", CARD),
                ("disabled", PANEL),
            ],
            foreground=[
                ("readonly", TEXT),
                ("disabled", DISABLED_TEXT),
            ],
            selectbackground=[("readonly", CARD)],
            selectforeground=[("readonly", TEXT)],
            arrowcolor=[("disabled", DISABLED_TEXT)],
        )
        self.root.option_add("*TCombobox*Listbox.background", CARD)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", BG)

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=BG)
        outer.pack(fill="both", expand=True, padx=22, pady=18)

        header = tk.Frame(outer, bg=BG)
        header.pack(fill="x")
        title_box = tk.Frame(header, bg=BG)
        title_box.pack(side="left")
        tk.Label(
            title_box,
            text="电磁导航串口监测",
            bg=BG,
            fg=TEXT,
            font=(FONT_FAMILY, 22, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_box,
            text="STC32G8K64  ·  UART1 115200 8N1  ·  数据顺序：角度, 通道2幅度, 通道1幅度",
            bg=BG,
            fg=MUTED,
            font=(FONT_FAMILY, 10),
        ).pack(anchor="w", pady=(3, 0))
        self.status_label = tk.Label(
            header,
            textvariable=self.status_var,
            bg=BG,
            fg=RED,
            font=(FONT_FAMILY, 11, "bold"),
        )
        self.status_label.pack(side="right", anchor="ne", pady=(8, 0))

        toolbar_border = tk.Frame(outer, bg=BORDER)
        toolbar_border.pack(fill="x", pady=(15, 12))
        toolbar = tk.Frame(toolbar_border, bg=PANEL)
        toolbar.pack(fill="x", padx=1, pady=1)
        controls = tk.Frame(toolbar, bg=PANEL)
        controls.pack(fill="x", padx=14, pady=10)

        tk.Label(
            controls, text="串口", bg=PANEL, fg=MUTED, font=(FONT_FAMILY, 10)
        ).pack(side="left", padx=(0, 7))
        self.port_combo = ttk.Combobox(
            controls,
            textvariable=self.port_var,
            state="readonly",
            width=27,
            style="Dark.TCombobox",
        )
        self.port_combo.pack(side="left")
        self.refresh_btn = _make_button(
            controls,
            "刷新",
            self._refresh_ports,
            bg=CARD,
            active_bg=BORDER,
            padx=11,
            pady=7,
        )
        self.refresh_btn.pack(side="left", padx=(7, 15))

        tk.Label(
            controls, text="波特率", bg=PANEL, fg=MUTED, font=(FONT_FAMILY, 10)
        ).pack(side="left", padx=(0, 7))
        self.baud_combo = ttk.Combobox(
            controls,
            textvariable=self.baud_var,
            values=BAUDRATE_CHOICES,
            state="readonly",
            width=9,
            style="Dark.TCombobox",
        )
        self.baud_combo.pack(side="left")

        self.connect_btn = _make_button(
            controls,
            "打开串口",
            self._toggle_connection,
            bg=ACCENT,
            active_bg=ACCENT_ACTIVE,
            fg="#06121F",
        )
        self.connect_btn.pack(side="left", padx=(14, 0))

        tk.Frame(controls, bg=PANEL).pack(side="left", fill="x", expand=True)

        self.clear_btn = _make_button(
            controls,
            "清空曲线",
            self._clear_data,
            bg=CARD,
            active_bg=BORDER,
            padx=13,
        )
        self.clear_btn.pack(side="right")
        self.record_btn = _make_button(
            controls,
            "开始记录",
            self._toggle_recording,
            bg=RECORD_BG,
            active_bg=RECORD_ACTIVE,
            padx=13,
        )
        self.record_btn.pack(side="right", padx=(0, 8))

        cards = tk.Frame(outer, bg=BG)
        cards.pack(fill="x", pady=(0, 12))
        for column in range(3):
            cards.columnconfigure(column, weight=1, uniform="value_cards")
        self.value_labels: dict[str, tk.Label] = {}
        self.value_labels["angle"] = self._make_value_card(
            cards,
            0,
            "角度",
            "°",
            "串口第 1 字段  ·  预期约 -90° ~ +90°",
            AMBER,
        )
        self.value_labels["ch2"] = self._make_value_card(
            cards,
            1,
            "通道 2 幅度",
            "",
            "串口第 2 字段  ·  按当前增益折算后的幅度",
            PINK,
        )
        self.value_labels["ch1"] = self._make_value_card(
            cards,
            2,
            "通道 1 幅度",
            "",
            "串口第 3 字段  ·  按当前增益折算后的幅度",
            CYAN,
        )

        plot_border = tk.Frame(outer, bg=BORDER)
        plot_border.pack(fill="both", expand=True)
        self.plot = WaveformPlot(plot_border)
        self.plot.pack(fill="both", expand=True, padx=1, pady=1)

        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x", pady=(10, 0))
        self.stats_label = tk.Label(
            footer,
            textvariable=self.stats_var,
            bg=BG,
            fg=MUTED,
            font=(FONT_FAMILY, 9),
            anchor="w",
        )
        self.stats_label.pack(side="left")
        self.record_info_label = tk.Label(
            footer,
            textvariable=self.record_info_var,
            bg=BG,
            fg=GREEN,
            font=(FONT_FAMILY, 9),
            anchor="e",
        )
        self.record_info_label.pack(side="right")

    def _make_value_card(
        self,
        parent: tk.Misc,
        column: int,
        title: str,
        unit: str,
        hint: str,
        color: str,
    ) -> tk.Label:
        card = tk.Frame(
            parent,
            bg=CARD,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        card.grid(
            row=0,
            column=column,
            sticky="nsew",
            padx=(0, 5) if column == 0 else ((5, 0) if column == 2 else (5, 5)),
        )
        accent = tk.Frame(card, bg=color, width=4)
        accent.pack(side="left", fill="y")
        accent.pack_propagate(False)
        content = tk.Frame(card, bg=CARD)
        content.pack(side="left", fill="both", expand=True, padx=17, pady=13)
        tk.Label(
            content,
            text=title,
            bg=CARD,
            fg=TEXT,
            font=(FONT_FAMILY, 11, "bold"),
        ).pack(anchor="w")
        value_row = tk.Frame(content, bg=CARD)
        value_row.pack(anchor="w", pady=(5, 3))
        value = tk.Label(
            value_row,
            text="--.--",
            bg=CARD,
            fg=color,
            font=(FONT_FAMILY, 28, "bold"),
        )
        value.pack(side="left")
        if unit:
            tk.Label(
                value_row,
                text=unit,
                bg=CARD,
                fg=MUTED,
                font=(FONT_FAMILY, 12),
            ).pack(side="left", anchor="s", padx=(5, 0), pady=(0, 5))
        tk.Label(
            content,
            text=hint,
            bg=CARD,
            fg=MUTED,
            font=(FONT_FAMILY, 9),
        ).pack(anchor="w")
        return value

    def _set_status(self, text: str, color: str) -> None:
        self.status_var.set(text)
        self.status_label.configure(fg=color)

    def _refresh_ports(self) -> None:
        if self._serial is not None:
            return
        try:
            ports = sorted(list_ports.comports(), key=lambda item: item.device)
        except Exception:
            ports = []

        mapping: dict[str, str] = {}
        for item in ports:
            description = (item.description or "").strip()
            if description and description.lower() not in {"n/a", item.device.lower()}:
                label = f"{item.device}  —  {description}"
            else:
                label = item.device
            if label in mapping:
                label = f"{label}  ({item.hwid})"
            mapping[label] = item.device

        previous_device = self._port_map.get(self.port_var.get())
        self._port_map = mapping
        labels = list(mapping.keys())
        if labels:
            self.port_combo.configure(values=labels)
            selected = next(
                (label for label, device in mapping.items() if device == previous_device),
                labels[0],
            )
            self.port_var.set(selected)
            self.port_combo.configure(state="readonly")
            self.connect_btn.configure(
                state="normal",
                bg=ACCENT,
                activebackground=ACCENT_ACTIVE,
                fg="#06121F",
            )
        else:
            self.port_combo.configure(values=["未发现串口"], state="disabled")
            self.port_var.set("未发现串口")
            self.connect_btn.configure(
                state="disabled",
                bg=DISABLED,
                activebackground=DISABLED,
                fg=DISABLED_TEXT,
            )

    def _set_connected_ui(self, connected: bool) -> None:
        if connected:
            self.connect_btn.configure(
                text="关闭串口",
                state="normal",
                bg=DANGER,
                activebackground=DANGER_ACTIVE,
                fg="#FFFFFF",
            )
            self.port_combo.configure(state="disabled")
            self.baud_combo.configure(state="disabled")
            self.refresh_btn.configure(state="disabled")
            self.record_btn.configure(
                state="normal", bg=RECORD_BG, activebackground=RECORD_ACTIVE
            )
        else:
            self.connect_btn.configure(
                text="打开串口",
                state="normal",
                bg=ACCENT,
                activebackground=ACCENT_ACTIVE,
                fg="#06121F",
            )
            self.baud_combo.configure(state="readonly")
            self.refresh_btn.configure(state="normal")
            self.record_btn.configure(
                text="开始记录",
                state="disabled",
                bg=DISABLED,
                activebackground=DISABLED,
            )

    def _toggle_connection(self) -> None:
        if self._serial is not None:
            self._disconnect(status_text="● 未连接")
        else:
            self._open_serial()

    def _open_serial(self) -> None:
        label = self.port_var.get().strip()
        port = self._port_map.get(label)
        if not port:
            self._refresh_ports()
            port = self._port_map.get(self.port_var.get().strip())
        if not port:
            messagebox.showwarning(
                "未发现串口", "没有可用的串口。请连接 USB 转串口模块后点击“刷新”。"
            )
            return
        try:
            baudrate = int(self.baud_var.get())
        except ValueError:
            messagebox.showerror("参数错误", "波特率必须是整数。")
            return

        try:
            connection = serial.Serial(
                port=port,
                baudrate=baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=0.05,
                write_timeout=0.2,
                xonxoff=False,
                rtscts=False,
                dsrdtr=False,
            )
        except (serial.SerialException, OSError, ValueError) as exc:
            self._set_status("● 打开失败", RED)
            messagebox.showerror(
                "无法打开串口",
                f"{port} 打开失败：\n{exc}\n\n"
                "请检查串口是否被其他软件占用，或重新插拔 USB 转串口模块。",
            )
            return

        try:
            connection.reset_input_buffer()
        except (serial.SerialException, OSError):
            pass

        self._serial = connection
        self._stop_event = threading.Event()
        self._queue = queue.SimpleQueue()
        self._reader_thread = threading.Thread(
            target=self._reader_loop,
            args=(connection, self._stop_event, self._queue),
            name="em-serial-reader",
            daemon=True,
        )
        self._total_samples = 0
        self._invalid_lines = 0
        self._last_sample = None
        self._last_stats_time = 0.0
        self._set_connected_ui(True)
        self._set_status(f"● 已连接 {port}", GREEN)
        self._clear_data()
        self._reader_thread.start()

    @staticmethod
    def _reader_loop(
        connection: serial.Serial,
        stop_event: threading.Event,
        event_queue: queue.SimpleQueue,
    ) -> None:
        parser = LineFrameParser()
        try:
            while not stop_event.is_set():
                waiting = connection.in_waiting
                chunk = connection.read(min(waiting, 4096) if waiting > 0 else 1)
                if not chunk:
                    continue
                samples, invalid = parser.feed(chunk)
                if samples or invalid:
                    event_queue.put(("chunk", samples, invalid))
        except Exception as exc:  # pyserial raises SerialException/OSError
            if not stop_event.is_set():
                event_queue.put(("error", str(exc)))
        finally:
            event_queue.put(("closed", None))

    def _poll_serial(self) -> None:
        if self._closing:
            return
        event_queue = self._queue
        dirty = False
        if event_queue is not None:
            for _ in range(1000):
                try:
                    event = event_queue.get_nowait()
                except queue.Empty:
                    break
                if event_queue is not self._queue:
                    break
                kind = event[0]
                if kind == "chunk":
                    samples: List[Sample] = event[1]
                    invalid: List[InvalidLine] = event[2]
                    for sample in samples:
                        self._accept_sample(sample)
                    if samples:
                        dirty = True
                    if invalid:
                        self._invalid_lines += len(invalid)
                        dirty = True
                elif kind == "error":
                    self._disconnect(
                        status_text="● 串口已断开",
                        show_error=True,
                        error_detail=event[1],
                    )
                    event_queue = None
                    break
                elif kind == "closed":
                    self._disconnect(status_text="● 串口已断开")
                    event_queue = None
                    break

        if self._serial is not None:
            now = time.monotonic()
            if dirty:
                self._update_display()
                self._last_stats_time = now
            elif now - self._last_stats_time >= STATS_INTERVAL_SECONDS:
                self._update_stats()
                self._last_stats_time = now
        self.root.after(POLL_INTERVAL_MS, self._poll_serial)

    def _accept_sample(self, sample: Sample, timestamp: Optional[float] = None) -> None:
        now = time.monotonic() if timestamp is None else timestamp
        self._samples.append((now, sample))
        self._arrival_times.append(now)
        self._total_samples += 1
        self._last_sample = sample
        if self._recorder is not None:
            try:
                self._recorder.write(sample)
            except OSError as exc:
                self._stop_recording(error=f"写入 CSV 失败：{exc}")
                messagebox.showerror("记录失败", f"写入 CSV 文件失败：\n{exc}")
            else:
                if self._recorder is not None and self._recorder.count % 5 == 0:
                    self._set_record_info(self._recorder)

    def _update_stats(self) -> None:
        now = time.monotonic()
        cutoff = now - RATE_WINDOW_SECONDS
        while self._arrival_times and self._arrival_times[0] < cutoff:
            self._arrival_times.popleft()
        if len(self._arrival_times) >= 2:
            span = self._arrival_times[-1] - self._arrival_times[0]
            rate = (len(self._arrival_times) - 1) / span if span > 0 else 0.0
        else:
            rate = 0.0

        if self._total_samples == 0:
            if self._serial is not None:
                self.stats_var.set("已连接，等待数据…")
            elif self._invalid_lines:
                self.stats_var.set(f"已接收 0 帧  ·  异常 {self._invalid_lines} 行")
            else:
                self.stats_var.set("等待串口连接")
            return
        parts = [f"已接收 {self._total_samples:,} 帧", f"异常 {self._invalid_lines} 行"]
        if self._serial is not None:
            parts.append(f"{rate:.1f} Hz")
        self.stats_var.set("  ·  ".join(parts))

    def _update_display(self) -> None:
        sample = self._last_sample
        if sample is None:
            self.value_labels["angle"].configure(text="--.--")
            self.value_labels["ch2"].configure(text="--.--")
            self.value_labels["ch1"].configure(text="--.--")
        else:
            self.value_labels["angle"].configure(text=f"{sample.angle:.2f}")
            self.value_labels["ch2"].configure(text=f"{sample.ch2:.2f}")
            self.value_labels["ch1"].configure(text=f"{sample.ch1:.2f}")
        self._update_stats()
        self._update_record_info()
        if self._serial is not None or self._samples:
            self.plot.set_data(list(self._samples), PLOT_WINDOW_SECONDS)

    def _clear_data(self) -> None:
        self._samples.clear()
        self._arrival_times.clear()
        self._total_samples = 0
        self._invalid_lines = 0
        self._last_sample = None
        if self._serial is None:
            self.stats_var.set("等待串口连接")
            empty_text = "打开串口后，实时曲线将显示在这里"
        else:
            self.stats_var.set("已连接，等待数据…")
            empty_text = "已连接，等待数据…"
        for label in self.value_labels.values():
            label.configure(text="--.--")
        self.plot.clear_data(empty_text)

    def _set_record_info(self, recorder: CsvRecorder) -> None:
        self.record_info_var.set(f"● 记录中：{recorder.path.name}（{recorder.count:,} 行）")
        self.record_info_label.configure(fg=PINK)

    def _update_record_info(self) -> None:
        if self._recorder is not None:
            self._set_record_info(self._recorder)

    def _toggle_recording(self) -> None:
        if self._recorder is not None:
            self._stop_recording()
            return
        if self._serial is None:
            return
        default_name = f"em_log_{datetime.now():%Y%m%d_%H%M%S}.csv"
        filename = filedialog.asksaveasfilename(
            parent=self.root,
            title="保存串口记录",
            defaultextension=".csv",
            initialfile=default_name,
            filetypes=[("CSV 文件", "*.csv"), ("所有文件", "*.*")],
        )
        if not filename:
            return
        try:
            self._recorder = CsvRecorder(filename)
        except OSError as exc:
            messagebox.showerror("无法创建文件", f"无法写入：\n{filename}\n\n{exc}")
            return
        self.record_btn.configure(
            text="停止记录",
            bg=DANGER,
            activebackground=DANGER_ACTIVE,
            fg="#FFFFFF",
        )
        self._set_record_info(self._recorder)

    def _stop_recording(self, error: Optional[str] = None) -> None:
        recorder = self._recorder
        if recorder is None:
            return
        self._recorder = None
        close_error: Optional[str] = None
        try:
            recorder.close()
        except OSError as exc:
            close_error = str(exc)
        self.record_btn.configure(
            text="开始记录",
            bg=RECORD_BG,
            activebackground=RECORD_ACTIVE,
            fg="#FFFFFF",
        )
        if error or close_error:
            self.record_info_var.set("记录失败")
            self.record_info_label.configure(fg=RED)
        else:
            self.record_info_var.set(
                f"记录已保存：{recorder.path.name}（{recorder.count:,} 行）"
            )
            self.record_info_label.configure(fg=GREEN)

    def _disconnect(
        self,
        *,
        status_text: str = "● 未连接",
        show_error: bool = False,
        error_detail: str = "",
    ) -> None:
        if self._recorder is not None:
            self._stop_recording()

        connection = self._serial
        stop_event = self._stop_event
        thread = self._reader_thread
        if stop_event is not None:
            stop_event.set()
        if connection is not None:
            try:
                connection.close()
            except (serial.SerialException, OSError):
                pass
        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=1.0)

        self._serial = None
        self._stop_event = None
        self._reader_thread = None
        self._queue = None
        self._set_connected_ui(False)
        self._refresh_ports()
        self._set_status(status_text, MUTED)
        if self._serial is None:
            if self._samples:
                self.plot.set_data(list(self._samples), PLOT_WINDOW_SECONDS)
            else:
                self.plot.set_empty_text("打开串口后，实时曲线将显示在这里")
        self._update_stats()
        if show_error:
            self._set_status("● 串口已断开", RED)
            messagebox.showerror(
                "串口错误",
                f"{error_detail or '串口连接已中断'}\n\n请检查 USB 转串口模块后重新打开串口。",
            )

    def _on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        if self._recorder is not None:
            self._stop_recording()
        if self._serial is not None:
            self._disconnect(status_text="● 未连接")
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def _enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def run_self_test() -> int:
    parser = LineFrameParser()
    samples, invalid = parser.feed(b"12.34,100.00,200.00\r\n")
    if invalid or len(samples) != 1 or samples[0] != Sample(12.34, 100.0, 200.0):
        return 2
    if not math.isclose(samples[0].angle, 12.34, rel_tol=1e-9):
        return 3
    return 0


def run_gui_smoke_test() -> int:
    _enable_dpi_awareness()
    root = tk.Tk()
    root.withdraw()
    app = EMSerialMonitorApp(root)
    now = time.monotonic()
    for index in range(220):
        sample = Sample(
            angle=70.0 * math.sin(index / 12.0),
            ch2=800.0 + 180.0 * math.sin(index / 17.0),
            ch1=700.0 + 150.0 * math.cos(index / 19.0),
        )
        app._accept_sample(sample, timestamp=now - 9.8 + index * 0.045)
    app._total_samples = 220
    app._invalid_lines = 1
    app._update_display()
    root.update_idletasks()
    root.update()
    if app.value_labels["angle"].cget("text") == "--.--":
        app._on_close()
        return 4
    if app.plot.find_all() and len(app.plot.find_all()) < 10:
        app._on_close()
        return 5
    app._on_close()
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if "--self-test" in arguments:
        return run_self_test()
    if "--smoke-test" in arguments:
        return run_gui_smoke_test()
    _enable_dpi_awareness()
    root = tk.Tk()
    EMSerialMonitorApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
