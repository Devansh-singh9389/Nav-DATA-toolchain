"""
app/gui/main_window.py

Root widget for the GNSS Signal Simulator Lab Tool.
Contains a ttk.Notebook with four tabs:
  1. BRDC Downloader
  2. GPS-SDR-SIM Generator  (placeholder)
  3. Signal File Manager     (placeholder)
  4. HackRF Transmitter      (placeholder)

Design language: dark-navy cockpit palette (#0D1B2A background) with
electric-cyan accents — evoking an SDR waterfall display.  One
deliberate signature element: a live UTC clock in the header bar,
reinforcing the time-critical nature of navigation data.
"""

from __future__ import annotations

import datetime
import os
import queue
import re
import shlex
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, scrolledtext, filedialog, messagebox
from typing import Optional

# Optional: tkcalendar — imported lazily so the rest of the app still
# works if the package is not installed.
try:
    from tkcalendar import DateEntry
    _HAS_TKCALENDAR = True
except ImportError:
    _HAS_TKCALENDAR = False

from app.utils.brdc_downloader import download_brdc

# ---------------------------------------------------------------------------
# Colour / style constants  (cockpit dark-navy + electric-cyan palette)
# ---------------------------------------------------------------------------
C_BG        = "#0D1B2A"   # deep navy — main background
C_PANEL     = "#112236"   # slightly lighter navy — card/panel background
C_BORDER    = "#1E3A5F"   # muted blue border
C_ACCENT    = "#00D4FF"   # electric cyan — primary accent
C_ACCENT2   = "#0099BB"   # darker cyan — hover / secondary
C_TEXT      = "#D0E8F2"   # light blue-white — primary text
C_MUTED     = "#6B8FA8"   # muted steel — secondary / disabled text
C_SUCCESS   = "#00E57A"   # green — success state
C_ERROR     = "#FF4D6D"   # red — error state
C_WARNING   = "#FFB740"   # amber — warning
C_ENTRY_BG  = "#0A1520"   # very dark — entry field background
C_TAB_BG    = "#0F2035"   # tab bar background

OPTIMIZATION_OPTIONS = {
    "No Optimization": "-O0",
    "Basic Optimization": "-O1",
    "Recommended Standard": "-O2",
    "Aggressive Optimization": "-O3",
}

FONT_MONO   = ("Courier New", 10)
FONT_BODY   = ("Segoe UI", 10) if os.name == "nt" else ("DejaVu Sans", 10)
FONT_LABEL  = ("Segoe UI", 10, "bold") if os.name == "nt" else ("DejaVu Sans", 10, "bold")
FONT_TITLE  = ("Segoe UI", 13, "bold") if os.name == "nt" else ("DejaVu Sans", 13, "bold")
FONT_HEADER = ("Segoe UI", 16, "bold") if os.name == "nt" else ("DejaVu Sans", 16, "bold")
FONT_CLOCK  = ("Courier New", 13, "bold")


# ---------------------------------------------------------------------------
# Reusable themed widgets
# ---------------------------------------------------------------------------

class _StyledFrame(tk.Frame):
    """A tk.Frame pre-filled with the panel background."""

    def __init__(self, parent, **kwargs):
        kwargs.setdefault("bg", C_PANEL)
        super().__init__(parent, **kwargs)


class _SectionLabel(tk.Label):
    """Small all-caps category label used as a visual divider."""

    def __init__(self, parent, text: str, **kwargs):
        super().__init__(
            parent,
            text=text.upper(),
            fg=C_ACCENT,
            bg=kwargs.pop("bg", C_PANEL),
            font=("Courier New", 9, "bold"),
            **kwargs,
        )


class _FieldLabel(tk.Label):
    def __init__(self, parent, text: str, **kwargs):
        super().__init__(
            parent,
            text=text,
            fg=C_TEXT,
            bg=kwargs.pop("bg", C_PANEL),
            font=FONT_BODY,
            **kwargs,
        )


class _Entry(tk.Entry):
    """Styled entry widget that matches the cockpit palette."""

    def __init__(self, parent, **kwargs):
        kwargs.setdefault("bg", C_ENTRY_BG)
        kwargs.setdefault("fg", C_TEXT)
        kwargs.setdefault("insertbackground", C_ACCENT)
        kwargs.setdefault("relief", tk.FLAT)
        kwargs.setdefault("font", FONT_BODY)
        kwargs.setdefault("highlightthickness", 1)
        kwargs.setdefault("highlightcolor", C_ACCENT)
        kwargs.setdefault("highlightbackground", C_BORDER)
        super().__init__(parent, **kwargs)


class _Button(tk.Button):
    """Primary action button."""

    def __init__(self, parent, **kwargs):
        kwargs.setdefault("bg", C_ACCENT)
        kwargs.setdefault("fg", C_BG)
        kwargs.setdefault("activebackground", C_ACCENT2)
        kwargs.setdefault("activeforeground", C_BG)
        kwargs.setdefault("relief", tk.FLAT)
        kwargs.setdefault("font", FONT_LABEL)
        kwargs.setdefault("cursor", "hand2")
        kwargs.setdefault("padx", 14)
        kwargs.setdefault("pady", 6)
        super().__init__(parent, **kwargs)
        self.bind("<Enter>", lambda _: self.config(bg=C_ACCENT2))
        self.bind("<Leave>", lambda _: self.config(bg=kwargs["bg"]))


class _GhostButton(tk.Button):
    """Secondary / ghost button with outline style."""

    def __init__(self, parent, **kwargs):
        kwargs.setdefault("bg", C_PANEL)
        kwargs.setdefault("fg", C_ACCENT)
        kwargs.setdefault("activebackground", C_BORDER)
        kwargs.setdefault("activeforeground", C_ACCENT)
        kwargs.setdefault("relief", tk.FLAT)
        kwargs.setdefault("font", FONT_BODY)
        kwargs.setdefault("cursor", "hand2")
        kwargs.setdefault("padx", 12)
        kwargs.setdefault("pady", 5)
        kwargs.setdefault("highlightthickness", 1)
        kwargs.setdefault("highlightcolor", C_ACCENT)
        kwargs.setdefault("highlightbackground", C_BORDER)
        super().__init__(parent, **kwargs)
        self.bind("<Enter>", lambda _: self.config(bg=C_BORDER))
        self.bind("<Leave>", lambda _: self.config(bg=C_PANEL))


class _Divider(tk.Frame):
    """Thin horizontal rule."""

    def __init__(self, parent, **kwargs):
        kwargs.setdefault("bg", C_BORDER)
        super().__init__(parent, height=1, **kwargs)   



# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class MainWindow(tk.Frame):
    """
    Root application widget.  Packed into the Tk root by main.py.
    """

    def __init__(self, master: tk.Tk, **kwargs):
        super().__init__(master, bg=C_BG, **kwargs)
        master.configure(bg=C_BG)
        self._build_styles()
        self._build_header()
        self._build_notebook()
        self._start_clock()

    # ------------------------------------------------------------------
    # ttk style sheet
    # ------------------------------------------------------------------

    def _build_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")

        style.configure(
            "App.TNotebook",
            background=C_TAB_BG,
            borderwidth=0,
            tabmargins=[0, 0, 0, 0],
        )
        style.configure(
            "App.TNotebook.Tab",
            background=C_TAB_BG,
            foreground=C_MUTED,
            font=FONT_BODY,
            padding=[18, 8],
            borderwidth=0,
        )
        style.map(
            "App.TNotebook.Tab",
            background=[("selected", C_PANEL)],
            foreground=[("selected", C_ACCENT)],
            expand=[("selected", [0, 0, 0, 0])],
        )
        style.configure(
            "Accent.Horizontal.TProgressbar",
            troughcolor=C_BORDER,
            background=C_ACCENT,
            borderwidth=0,
            thickness=10,
        )
        style.configure(
            "TCombobox",
            fieldbackground=C_ENTRY_BG,
            background=C_ENTRY_BG,
            foreground=C_TEXT,
            selectbackground=C_BORDER,
            selectforeground=C_TEXT,
            bordercolor=C_BORDER,
            arrowcolor=C_ACCENT,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", C_ENTRY_BG)],
            foreground=[("readonly", C_TEXT)],
        )

    # ------------------------------------------------------------------
    # Header bar  (app title + live UTC clock)
    # ------------------------------------------------------------------

    def _build_header(self) -> None:
        hdr = tk.Frame(self, bg=C_BG, pady=12, padx=20)
        hdr.pack(fill=tk.X, side=tk.TOP)

        # Left: app icon area + title
        left = tk.Frame(hdr, bg=C_BG)
        left.pack(side=tk.LEFT)

        # Antenna SVG rendered as Unicode stand-in (no asset required)
        icon_lbl = tk.Label(
            left, text="📡", font=("", 26), bg=C_BG, fg=C_ACCENT
        )
        icon_lbl.pack(side=tk.LEFT, padx=(0, 10))

        titles = tk.Frame(left, bg=C_BG)
        titles.pack(side=tk.LEFT)
        tk.Label(
            titles,
            text="GNSS Signal Simulator Lab",
            font=FONT_HEADER,
            fg=C_TEXT,
            bg=C_BG,
        ).pack(anchor=tk.W)
        tk.Label(
            titles,
            text="RF Test & Navigation Data Toolchain",
            font=FONT_BODY,
            fg=C_MUTED,
            bg=C_BG,
        ).pack(anchor=tk.W)

        # Right: live UTC clock (the signature design element)
        right = tk.Frame(hdr, bg=C_BG)
        right.pack(side=tk.RIGHT)
        tk.Label(right, text="UTC", font=("Courier New", 9), fg=C_MUTED, bg=C_BG).pack()
        self._clock_var = tk.StringVar(value="--:--:--")
        tk.Label(
            right,
            textvariable=self._clock_var,
            font=FONT_CLOCK,
            fg=C_ACCENT,
            bg=C_BG,
        ).pack()

        # Separator below header
        tk.Frame(self, height=1, bg=C_BORDER).pack(fill=tk.X)

    def _start_clock(self) -> None:
        def tick():
            now = datetime.datetime.now(datetime.UTC)
            self._clock_var.set(now.strftime("%H:%M:%S"))
            self.after(1000, tick)
        tick()

    # ------------------------------------------------------------------
    # Notebook
    # ------------------------------------------------------------------

    def _build_notebook(self) -> None:
        nb = ttk.Notebook(self, style="App.TNotebook")
        nb.pack(fill=tk.BOTH, expand=True, padx=0, pady=0)
        self.latest_brdc_path = tk.StringVar(value=self._find_latest_brdc_file())

        # Tab 1 — BRDC Downloader
        tab1 = BRDCDownloaderTab(nb, latest_brdc_var=self.latest_brdc_path)
        nb.add(tab1, text="  BRDC Downloader  ")

        # Tab 2 — GPS-SDR-SIM
        tab2 = GPSSdrSimTab(nb, latest_brdc_var=self.latest_brdc_path)
        nb.add(tab2, text="  GPS-SDR-SIM  ")

        # Tab 3 — Signal File Manager
        tab3 = SignalFileManagerTab(nb)
        nb.add(tab3, text="  Signal File Manager  ")

        # Tab 4 — HackRF Transmitter
        tab4 = HackRFTab(nb)
        nb.add(tab4, text="  HackRF Transmitter  ")

    @staticmethod
    def _find_latest_brdc_file() -> str:
        data_dir = Path(__file__).resolve().parents[2] / "data"
        candidates = sorted(
            data_dir.glob("brdc*.*n"),
            key=lambda p: p.stat().st_mtime if p.exists() else 0,
            reverse=True,
        )
        return str(candidates[0]) if candidates else ""


# ===========================================================================
# Tab 1 — BRDC Downloader
# ===========================================================================

class BRDCDownloaderTab(tk.Frame):
    """
    Full-featured BRDC ephemeris file downloader.

    Layout (grid):
      Row 0 — section header
      Row 1 — credentials panel  (left) | date panel (right)
      Row 2 — divider
      Row 3 — action row (download button + progress bar)
      Row 4 — status log (expands)
    """

    def __init__(self, master, latest_brdc_var: Optional[tk.StringVar] = None, **kwargs):
        super().__init__(master, bg=C_BG, **kwargs)
        self._latest_brdc_var = latest_brdc_var
        self._progress_queue: queue.Queue = queue.Queue()
        self._is_downloading = False
        self._build_ui()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(4, weight=1)

        # --- Row 0: section header ---
        hdr = tk.Frame(self, bg=C_BG, padx=24, pady=14)
        hdr.grid(row=0, column=0, sticky="ew")
        tk.Label(
            hdr,
            text="Broadcast Ephemeris Downloader",
            font=FONT_TITLE,
            fg=C_TEXT,
            bg=C_BG,
        ).pack(side=tk.LEFT)
        tk.Label(
            hdr,
            text="Source: NASA CDDIS  •  RINEX 2 (.yyN)",
            font=FONT_BODY,
            fg=C_MUTED,
            bg=C_BG,
        ).pack(side=tk.RIGHT)

        _Divider(self).grid(row=0, column=0, sticky="ew", padx=24, pady=(0, 0))

        # --- Row 1: two-column config panel ---
        config_row = tk.Frame(self, bg=C_BG)
        config_row.grid(row=1, column=0, sticky="ew", padx=24, pady=12)
        config_row.columnconfigure(0, weight=1)
        config_row.columnconfigure(1, weight=1)

        self._build_credentials_panel(config_row)
        self._build_date_panel(config_row)

        # --- Row 2: divider ---
        _Divider(self, bg=C_BORDER).grid(row=2, column=0, sticky="ew", padx=24)

        # --- Row 3: action row ---
        self._build_action_row()

        # --- Row 4: status log ---
        self._build_log()

    # -- Credentials panel -----------------------------------------------

    def _build_credentials_panel(self, parent: tk.Frame) -> None:
        panel = _StyledFrame(parent, padx=18, pady=16)
        panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        panel.columnconfigure(1, weight=1)

        _SectionLabel(panel, "NASA Earthdata Credentials").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 10)
        )

        # Username
        _FieldLabel(panel, "Username").grid(row=1, column=0, sticky="w", pady=4)
        self._username_var = tk.StringVar()
        user_entry = _Entry(panel, textvariable=self._username_var, width=26)
        user_entry.grid(row=1, column=1, columnspan=2, sticky="ew", pady=4, padx=(8, 0))

        # Password
        _FieldLabel(panel, "Password").grid(row=2, column=0, sticky="w", pady=4)
        self._password_var = tk.StringVar()
        self._pw_entry = _Entry(
            panel, textvariable=self._password_var, show="●", width=26
        )
        self._pw_entry.grid(row=2, column=1, sticky="ew", pady=4, padx=(8, 4))

        # Show / hide toggle
        self._show_pw_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            panel,
            text="Show",
            variable=self._show_pw_var,
            command=self._toggle_password,
            bg=C_PANEL,
            fg=C_MUTED,
            activebackground=C_PANEL,
            activeforeground=C_ACCENT,
            selectcolor=C_ENTRY_BG,
            font=("Courier New", 9),
            relief=tk.FLAT,
            cursor="hand2",
        ).grid(row=2, column=2, pady=4)

        # Info hint
        tk.Label(
            panel,
            text="Register at: urs.earthdata.nasa.gov",
            fg=C_MUTED,
            bg=C_PANEL,
            font=("Courier New", 8),
        ).grid(row=3, column=0, columnspan=3, sticky="w", pady=(6, 0))

    def _toggle_password(self) -> None:
        self._pw_entry.config(show="" if self._show_pw_var.get() else "●")

    # -- Date panel -------------------------------------------------------

    def _build_date_panel(self, parent: tk.Frame) -> None:
        panel = _StyledFrame(parent, padx=18, pady=16)
        panel.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        panel.columnconfigure(1, weight=1)

        _SectionLabel(panel, "Ephemeris Date").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 10)
        )

        # Radio: today / custom
        self._date_mode = tk.StringVar(value="today")

        today_rb = tk.Radiobutton(
            panel,
            text="Today's BRDC  (UTC)",
            variable=self._date_mode,
            value="today",
            command=self._on_date_mode_change,
            bg=C_PANEL,
            fg=C_TEXT,
            activebackground=C_PANEL,
            activeforeground=C_ACCENT,
            selectcolor=C_ENTRY_BG,
            font=FONT_BODY,
            cursor="hand2",
        )
        today_rb.grid(row=1, column=0, columnspan=3, sticky="w", pady=3)

        custom_rb = tk.Radiobutton(
            panel,
            text="Select date:",
            variable=self._date_mode,
            value="custom",
            command=self._on_date_mode_change,
            bg=C_PANEL,
            fg=C_TEXT,
            activebackground=C_PANEL,
            activeforeground=C_ACCENT,
            selectcolor=C_ENTRY_BG,
            font=FONT_BODY,
            cursor="hand2",
        )
        custom_rb.grid(row=2, column=0, sticky="w", pady=3)

        # Date widgets — tkcalendar if available, else spinboxes
        if _HAS_TKCALENDAR:
            self._date_entry = DateEntry(
                panel,
                width=14,
                background=C_ENTRY_BG,
                foreground=C_TEXT,
                borderwidth=0,
                date_pattern="yyyy-mm-dd",
                state="disabled",
            )
            self._date_entry.grid(row=2, column=1, sticky="w", padx=(8, 0))
            self._date_widgets = [self._date_entry]
        else:
            self._build_spinbox_date(panel)

        # Today label
        now_utc = datetime.datetime.now(datetime.UTC)
        self._today_label = tk.Label(
            panel,
            text=f"Current UTC date: {now_utc.strftime('%Y-%m-%d')}",
            fg=C_SUCCESS,
            bg=C_PANEL,
            font=("Courier New", 9),
        )
        self._today_label.grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 0))

    def _build_spinbox_date(self, panel: tk.Frame) -> None:
        """Fallback date selector using three Spinbox widgets."""
        now = datetime.datetime.now(datetime.UTC)
        spin_kw = dict(
            bg=C_ENTRY_BG,
            fg=C_TEXT,
            buttonbackground=C_BORDER,
            relief=tk.FLAT,
            font=FONT_BODY,
            width=5,
            state="disabled",
        )
        date_frame = tk.Frame(panel, bg=C_PANEL)
        date_frame.grid(row=2, column=1, columnspan=2, sticky="w", padx=(8, 0))

        self._year_var  = tk.StringVar(value=str(now.year))
        self._month_var = tk.StringVar(value=str(now.month).zfill(2))
        self._day_var   = tk.StringVar(value=str(now.day).zfill(2))

        self._year_spin = tk.Spinbox(
            date_frame, from_=2000, to=2099, textvariable=self._year_var,
            width=5, **{k: v for k, v in spin_kw.items() if k != "width"}
        )
        self._month_spin = tk.Spinbox(
            date_frame, from_=1, to=12, textvariable=self._month_var,
            width=3, **{k: v for k, v in spin_kw.items() if k != "width"}
        )
        self._day_spin = tk.Spinbox(
            date_frame, from_=1, to=31, textvariable=self._day_var,
            width=3, **{k: v for k, v in spin_kw.items() if k != "width"}
        )
        self._year_spin.pack(side=tk.LEFT, padx=(0, 2))
        tk.Label(date_frame, text="-", fg=C_MUTED, bg=C_PANEL).pack(side=tk.LEFT)
        self._month_spin.pack(side=tk.LEFT, padx=2)
        tk.Label(date_frame, text="-", fg=C_MUTED, bg=C_PANEL).pack(side=tk.LEFT)
        self._day_spin.pack(side=tk.LEFT, padx=(2, 0))
        self._date_widgets = [self._year_spin, self._month_spin, self._day_spin]

    def _on_date_mode_change(self) -> None:
        state = "normal" if self._date_mode.get() == "custom" else "disabled"
        for w in self._date_widgets:
            try:
                w.config(state=state)
            except tk.TclError:
                pass  # DateEntry manages its own state differently

    # -- Action row -------------------------------------------------------

    def _build_action_row(self) -> None:
        row = tk.Frame(self, bg=C_BG, padx=24, pady=10)
        row.grid(row=3, column=0, sticky="ew")
        row.columnconfigure(1, weight=1)

        self._download_btn = _Button(
            row,
            text="⬇  Download BRDC File",
            command=self._start_download,
        )
        self._download_btn.grid(row=0, column=0, sticky="w")

        # Progress bar
        pb_frame = tk.Frame(row, bg=C_BG)
        pb_frame.grid(row=0, column=1, sticky="ew", padx=(16, 0))
        pb_frame.columnconfigure(0, weight=1)

        self._progress_var = tk.DoubleVar(value=0.0)
        self._progress_bar = ttk.Progressbar(
            pb_frame,
            variable=self._progress_var,
            maximum=1.0,
            style="Accent.Horizontal.TProgressbar",
            length=200,
        )
        self._progress_bar.grid(row=0, column=0, sticky="ew")

        self._progress_label = tk.Label(
            pb_frame, text="Idle", fg=C_MUTED, bg=C_BG, font=("Courier New", 9)
        )
        self._progress_label.grid(row=1, column=0, sticky="w", pady=(2, 0))

    # -- Status log -------------------------------------------------------

    def _build_log(self) -> None:
        log_frame = tk.Frame(self, bg=C_BG, padx=24)
        log_frame.grid(row=4, column=0, sticky="nsew", pady=(0, 16))
        log_frame.rowconfigure(1, weight=1)
        log_frame.columnconfigure(0, weight=1)

        header = tk.Frame(log_frame, bg=C_BG)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        _SectionLabel(header, "Activity Log", bg=C_BG).pack(side=tk.LEFT)
        _GhostButton(
            header, text="Clear", command=self._clear_log, bg=C_BG
        ).pack(side=tk.RIGHT)

        self._log = scrolledtext.ScrolledText(
            log_frame,
            height=10,
            bg=C_ENTRY_BG,
            fg=C_TEXT,
            font=FONT_MONO,
            relief=tk.FLAT,
            wrap=tk.WORD,
            state=tk.DISABLED,
            insertbackground=C_ACCENT,
            highlightthickness=1,
            highlightbackground=C_BORDER,
            highlightcolor=C_ACCENT,
        )
        self._log.grid(row=1, column=0, sticky="nsew")

        # Tag colours for log levels
        self._log.tag_config("success", foreground=C_SUCCESS)
        self._log.tag_config("error",   foreground=C_ERROR)
        self._log.tag_config("warn",    foreground=C_WARNING)
        self._log.tag_config("info",    foreground=C_TEXT)
        self._log.tag_config("muted",   foreground=C_MUTED)

    # ------------------------------------------------------------------
    # Logic
    # ------------------------------------------------------------------

    def _log_line(self, msg: str, tag: str = "info") -> None:
        """Append a line to the status log (must be called from the main thread)."""
        ts = datetime.datetime.now(datetime.UTC).strftime("%H:%M:%S")
        self._log.config(state=tk.NORMAL)
        self._log.insert(tk.END, f"[{ts}]  {msg}\n", tag)
        self._log.see(tk.END)
        self._log.config(state=tk.DISABLED)

    def _clear_log(self) -> None:
        self._log.config(state=tk.NORMAL)
        self._log.delete("1.0", tk.END)
        self._log.config(state=tk.DISABLED)

    def _get_selected_date(self) -> Optional[datetime.date]:
        """Return the date the user has selected, or None on parse error."""
        if self._date_mode.get() == "today":
            return datetime.datetime.now(datetime.UTC).date()
        try:
            if _HAS_TKCALENDAR:
                return self._date_entry.get_date()
            else:
                y = int(self._year_var.get())
                m = int(self._month_var.get())
                d = int(self._day_var.get())
                return datetime.date(y, m, d)
        except (ValueError, AttributeError):
            return None

    def _start_download(self) -> None:
        if self._is_downloading:
            return

        username = self._username_var.get().strip()
        password = self._password_var.get().strip()

        if not username or not password:
            self._log_line("Enter NASA Earthdata credentials before downloading.", "warn")
            return

        date = self._get_selected_date()
        if date is None:
            self._log_line("Invalid date selection.", "warn")
            return

        future_limit = datetime.datetime.now(datetime.UTC).date()
        if date > future_limit:
            self._log_line("Cannot download data for a future date.", "warn")
            return

        # Update UI state
        self._is_downloading = True
        self._download_btn.config(state=tk.DISABLED, text="⏳  Downloading …")
        self._progress_var.set(0.0)
        self._progress_label.config(text="Starting …", fg=C_MUTED)
        self._log_line(f"Initiating download for {date.isoformat()} …", "muted")

        # Run in background thread
        thread = threading.Thread(
            target=download_brdc,
            args=(username, password, date, self._progress_queue),
            daemon=True,
        )
        thread.start()

        # Begin polling the queue
        self.after(100, self._poll_queue)

    def _poll_queue(self) -> None:
        """Drain the progress queue and update the GUI."""
        try:
            while True:
                item = self._progress_queue.get_nowait()
                kind = item["type"]

                if kind == "log":
                    msg = item["msg"]
                    tag = (
                        "error"   if msg.startswith("[ERROR]") else
                        "warn"    if msg.startswith("[WARN]")  else
                        "success" if msg.startswith("✅")       else
                        "info"
                    )
                    self._log_line(msg, tag)

                elif kind == "progress":
                    val = item["value"]
                    self._progress_var.set(val)
                    pct = int(val * 100)
                    self._progress_label.config(
                        text=f"{pct}%",
                        fg=C_SUCCESS if pct == 100 else C_MUTED,
                    )

                elif kind == "done":
                    success = item["success"]
                    msg     = item["msg"]
                    if success and self._latest_brdc_var is not None and msg.startswith("Saved to:"):
                        self._latest_brdc_var.set(msg.split("Saved to:", 1)[1].strip())
                    self._log_line(msg, "success" if success else "error")
                    self._is_downloading = False
                    self._download_btn.config(
                        state=tk.NORMAL, text="⬇  Download BRDC File"
                    )
                    self._progress_label.config(
                        text="Complete" if success else "Failed",
                        fg=C_SUCCESS if success else C_ERROR,
                    )
                    return  # Stop polling

        except queue.Empty:
            pass

        if self._is_downloading:
            self.after(100, self._poll_queue)


# ===========================================================================
# Tab 2 — GPS Signal Simulator
# ===========================================================================

class GPSSdrSimTab(tk.Frame):
    """Compile gps-sdr-sim and generate simulated GPS baseband files."""

    def __init__(self, master, latest_brdc_var: Optional[tk.StringVar] = None, **kwargs):
        super().__init__(master, bg=C_BG, **kwargs)
        self._latest_brdc_var = latest_brdc_var or tk.StringVar(value="")
        self._process_queue: queue.Queue = queue.Queue()
        self._current_process: Optional[subprocess.Popen] = None
        self._busy = False
        self._compiled_executable = ""
        self._build_ui()
        self._latest_brdc_var.trace_add("write", self._on_latest_brdc_change)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        hdr = tk.Frame(self, bg=C_BG, padx=24, pady=14)
        hdr.grid(row=0, column=0, sticky="ew")
        tk.Label(
            hdr,
            text="GPS Signal Simulator",
            font=FONT_TITLE,
            fg=C_TEXT,
            bg=C_BG,
        ).pack(side=tk.LEFT)
        tk.Label(
            hdr,
            text="Simulated GPS baseband signal generation for controlled RF testing",
            font=FONT_BODY,
            fg=C_MUTED,
            bg=C_BG,
        ).pack(side=tk.RIGHT)

        _Divider(self, bg=C_BORDER).grid(row=1, column=0, sticky="ew", padx=24)

        form = tk.Frame(self, bg=C_BG)
        form.grid(row=2, column=0, sticky="ew", padx=24, pady=12)
        form.columnconfigure(0, weight=1)
        form.columnconfigure(1, weight=1)
        self._build_compile_panel(form)
        self._build_generate_panel(form)
        self._build_log_panel()

    def _build_compile_panel(self, parent: tk.Frame) -> None:
        panel = _StyledFrame(parent, padx=16, pady=14)
        panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        panel.columnconfigure(1, weight=1)

        _SectionLabel(panel, "Step A - Compile gps-sdr-sim").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8)
        )

        self._src_dir_var = tk.StringVar(value=str(Path.home() / "Code" / "gps-sdr-sim"))
        self._user_motion_size_var = tk.StringVar(value="3000")
        self._float_carr_phase_var = tk.BooleanVar(value=False)
        self._max_sat_var = tk.StringVar(value="32")
        self._max_chan_var = tk.StringVar(value="16")
        self._optimization_var = tk.StringVar(value="Recommended Standard")
        self._extra_cflags_var = tk.StringVar(value="-Wall -Wextra")
        self._output_exe_var = tk.StringVar(value="gps-sdr-sim")
        self._output_dir_var = tk.StringVar(value=self._src_dir_var.get())
        self._clean_before_build_var = tk.BooleanVar(value=False)
        self._build_mode_var = tk.StringVar(value="auto")

        self._path_row(panel, 1, "Source directory", self._src_dir_var, self._browse_source_dir)

        _FieldLabel(panel, "User Motion Size (s)").grid(row=2, column=0, sticky="w", pady=5)
        spin = tk.Spinbox(
            panel,
            from_=1,
            to=86400,
            increment=100,
            textvariable=self._user_motion_size_var,
            bg=C_ENTRY_BG,
            fg=C_TEXT,
            buttonbackground=C_BORDER,
            insertbackground=C_ACCENT,
            relief=tk.FLAT,
            width=10,
            font=FONT_BODY,
        )
        spin.grid(row=2, column=1, sticky="w", pady=5, padx=(8, 0))
        self._attach_tooltip(
            spin,
            "Maximum simulation duration (default 3000, increase for longer trajectories)",
        )

        _FieldLabel(panel, "Optimization").grid(row=3, column=0, sticky="w", pady=5)
        opt = ttk.Combobox(
            panel,
            textvariable=self._optimization_var,
            values=list(OPTIMIZATION_OPTIONS.keys()),
            state="readonly",
            width=20,
        )
        opt.grid(row=3, column=1, sticky="w", pady=5, padx=(8, 0))

        _FieldLabel(panel, "Extra CFLAGS").grid(row=4, column=0, sticky="w", pady=5)
        _Entry(panel, textvariable=self._extra_cflags_var).grid(
            row=4, column=1, columnspan=2, sticky="ew", pady=5, padx=(8, 0)
        )

        _FieldLabel(panel, "Output executable").grid(row=5, column=0, sticky="w", pady=5)
        _Entry(panel, textvariable=self._output_exe_var).grid(
            row=5, column=1, columnspan=2, sticky="ew", pady=5, padx=(8, 0)
        )

        self._path_row(panel, 6, "Output directory", self._output_dir_var, self._browse_compile_output_dir)

        self._build_header_config_panel(panel, 7)

        tk.Checkbutton(
            panel,
            text="Clean before build",
            variable=self._clean_before_build_var,
            bg=C_PANEL,
            fg=C_TEXT,
            activebackground=C_PANEL,
            activeforeground=C_ACCENT,
            selectcolor=C_ENTRY_BG,
            font=FONT_BODY,
            cursor="hand2",
        ).grid(row=8, column=0, columnspan=3, sticky="w", pady=(6, 2))

        mode_row = tk.Frame(panel, bg=C_PANEL)
        mode_row.grid(row=9, column=0, columnspan=3, sticky="w", pady=4)
        for text, value in [
            ("Auto (prefer Makefile)", "auto"),
            ("Force make", "force_make"),
            ("Force gcc", "force_gcc"),
        ]:
            tk.Radiobutton(
                mode_row,
                text=text,
                value=value,
                variable=self._build_mode_var,
                bg=C_PANEL,
                fg=C_TEXT,
                activebackground=C_PANEL,
                activeforeground=C_ACCENT,
                selectcolor=C_ENTRY_BG,
                font=FONT_BODY,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 12))

        action = tk.Frame(panel, bg=C_PANEL)
        action.grid(row=10, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        self._compile_btn = _Button(action, text="Compile", command=self._start_compile)
        self._compile_btn.pack(side=tk.LEFT)
        self._clear_compile_btn = _GhostButton(
            action,
            text="Clear Compilation",
            command=self._clear_compilation_output,
        )
        self._clear_compile_btn.pack(side=tk.LEFT, padx=(8, 0))
        self._exe_status_var = tk.StringVar(value=self._initial_executable_status())
        tk.Label(
            action,
            textvariable=self._exe_status_var,
            fg=C_MUTED,
            bg=C_PANEL,
            font=("Courier New", 9),
        ).pack(side=tk.LEFT, padx=(12, 0))

    def _build_header_config_panel(self, parent: tk.Frame, row: int) -> None:
        box = tk.LabelFrame(
            parent,
            text="Advanced Header Configuration (gpssim.h)",
            bg=C_PANEL,
            fg=C_ACCENT,
            font=("Courier New", 9, "bold"),
            padx=10,
            pady=8,
            highlightbackground=C_BORDER,
            highlightcolor=C_ACCENT,
        )
        box.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(8, 4))
        box.columnconfigure(1, weight=1)
        box.columnconfigure(3, weight=1)

        phase = tk.Checkbutton(
            box,
            text="Enable high-precision carrier phase (FLOAT_CARR_PHASE)",
            variable=self._float_carr_phase_var,
            bg=C_PANEL,
            fg=C_TEXT,
            activebackground=C_PANEL,
            activeforeground=C_ACCENT,
            selectcolor=C_ENTRY_BG,
            font=FONT_BODY,
            cursor="hand2",
        )
        phase.grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        self._attach_tooltip(phase, "Required for RTK receiver testing, increases CPU load")

        _FieldLabel(box, "User Motion Size (seconds)").grid(row=1, column=0, sticky="w", pady=4)
        motion_spin = tk.Spinbox(
            box,
            from_=1,
            to=86400,
            increment=100,
            textvariable=self._user_motion_size_var,
            bg=C_ENTRY_BG,
            fg=C_TEXT,
            buttonbackground=C_BORDER,
            insertbackground=C_ACCENT,
            relief=tk.FLAT,
            width=10,
            font=FONT_BODY,
        )
        motion_spin.grid(row=1, column=1, sticky="w", padx=(8, 14), pady=4)
        self._attach_tooltip(motion_spin, "Maximum duration of dynamic simulation")

        _FieldLabel(box, "Max satellites").grid(row=1, column=2, sticky="w", pady=4)
        tk.Spinbox(
            box,
            from_=8,
            to=40,
            textvariable=self._max_sat_var,
            bg=C_ENTRY_BG,
            fg=C_TEXT,
            buttonbackground=C_BORDER,
            insertbackground=C_ACCENT,
            relief=tk.FLAT,
            width=7,
            font=FONT_BODY,
        ).grid(row=1, column=3, sticky="w", padx=(8, 0), pady=4)

        _FieldLabel(box, "Max channels").grid(row=2, column=0, sticky="w", pady=4)
        tk.Spinbox(
            box,
            from_=4,
            to=32,
            textvariable=self._max_chan_var,
            bg=C_ENTRY_BG,
            fg=C_TEXT,
            buttonbackground=C_BORDER,
            insertbackground=C_ACCENT,
            relief=tk.FLAT,
            width=10,
            font=FONT_BODY,
        ).grid(row=2, column=1, sticky="w", padx=(8, 14), pady=4)

        _GhostButton(
            box,
            text="Restore Header Backup",
            command=self._restore_header_backup,
        ).grid(row=2, column=2, columnspan=2, sticky="e", pady=4)

    def _build_generate_panel(self, parent: tk.Frame) -> None:
        panel = _StyledFrame(parent, padx=16, pady=14)
        panel.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        panel.columnconfigure(1, weight=1)

        _SectionLabel(panel, "Step B - Generate GPS Baseband Signal File").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8)
        )

        default_nav = self._latest_brdc_var.get() or self._find_latest_brdc_file()
        default_out = str(Path(__file__).resolve().parents[2] / "data" / "gpssim.bin")
        default_exe = self._detect_project_executable()
        self._last_brdc_seen = default_nav

        self._exe_var = tk.StringVar(value=default_exe)
        self._nav_file_var = tk.StringVar(value=default_nav)
        self._output_file_var = tk.StringVar(value=default_out)
        self._start_time_var = tk.StringVar(value="")
        self._duration_var = tk.StringVar(value="300")
        self._sample_rate_var = tk.StringVar(value="2600000")
        self._iq_bits_var = tk.StringVar(value="16")
        self._disable_iono_var = tk.BooleanVar(value=False)
        self._disable_pathloss_var = tk.BooleanVar(value=False)
        self._verbose_var = tk.BooleanVar(value=False)

        self._static_coord_var = tk.StringVar(value="llh")
        self._llh_lat_var = tk.StringVar(value="35.681236")
        self._llh_lon_var = tk.StringVar(value="139.767125")
        self._llh_hgt_var = tk.StringVar(value="40")
        self._ecef_x_var = tk.StringVar(value="")
        self._ecef_y_var = tk.StringVar(value="")
        self._ecef_z_var = tk.StringVar(value="")
        self._traj_format_var = tk.StringVar(value="ecef")
        self._csv_file_var = tk.StringVar(value="")
        self._nmea_file_var = tk.StringVar(value="")

        self._path_row(panel, 1, "Executable", self._exe_var, self._browse_executable)
        self._path_row(panel, 2, "Navigation file", self._nav_file_var, self._browse_nav_file)

        mode_box = ttk.Notebook(panel)
        mode_box.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(8, 6))
        self._motion_mode_var = tk.StringVar(value="static")
        self._motion_notebook = mode_box
        self._build_static_motion_tab(mode_box)
        self._build_csv_motion_tab(mode_box)
        self._build_nmea_motion_tab(mode_box)
        mode_box.bind("<<NotebookTabChanged>>", self._on_motion_tab_changed)

        _FieldLabel(panel, "Start time").grid(row=4, column=0, sticky="w", pady=5)
        _Entry(panel, textvariable=self._start_time_var).grid(
            row=4, column=1, columnspan=2, sticky="ew", pady=5, padx=(8, 0)
        )
        tk.Label(
            panel,
            text="YYYY/MM/DD,hh:mm:ss  (blank uses first BRDC epoch)",
            fg=C_MUTED,
            bg=C_PANEL,
            font=("Courier New", 8),
        ).grid(row=5, column=1, columnspan=2, sticky="w", padx=(8, 0))

        _FieldLabel(panel, "Duration (s)").grid(row=6, column=0, sticky="w", pady=5)
        tk.Spinbox(
            panel,
            from_=1,
            to=86400,
            textvariable=self._duration_var,
            bg=C_ENTRY_BG,
            fg=C_TEXT,
            buttonbackground=C_BORDER,
            insertbackground=C_ACCENT,
            relief=tk.FLAT,
            width=10,
            font=FONT_BODY,
        ).grid(row=6, column=1, sticky="w", pady=5, padx=(8, 0))

        _FieldLabel(panel, "Sampling frequency (Hz)").grid(row=7, column=0, sticky="w", pady=5)
        _Entry(panel, textvariable=self._sample_rate_var, width=16).grid(
            row=7, column=1, sticky="w", pady=5, padx=(8, 0)
        )

        _FieldLabel(panel, "I/Q bit depth").grid(row=8, column=0, sticky="w", pady=5)
        ttk.Combobox(
            panel,
            textvariable=self._iq_bits_var,
            values=["16", "8", "1"],
            state="readonly",
            width=8,
        ).grid(row=8, column=1, sticky="w", pady=5, padx=(8, 0))

        options = tk.Frame(panel, bg=C_PANEL)
        options.grid(row=9, column=0, columnspan=3, sticky="w", pady=(4, 2))
        for text, var in [
            ("Disable ionospheric delay (spacecraft scenario)", self._disable_iono_var),
            ("Disable path loss, hold power constant", self._disable_pathloss_var),
            ("Show detailed channel info", self._verbose_var),
        ]:
            tk.Checkbutton(
                options,
                text=text,
                variable=var,
                bg=C_PANEL,
                fg=C_TEXT,
                activebackground=C_PANEL,
                activeforeground=C_ACCENT,
                selectcolor=C_ENTRY_BG,
                font=FONT_BODY,
                cursor="hand2",
            ).pack(anchor=tk.W)

        self._path_row(panel, 10, "Output file", self._output_file_var, self._browse_output_file)

        action = tk.Frame(panel, bg=C_PANEL)
        action.grid(row=11, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        self._generate_btn = _Button(
            action,
            text="Generate",
            command=self._start_generate,
        )
        self._generate_btn.pack(side=tk.LEFT)
        self._stop_btn = _GhostButton(
            action,
            text="Stop",
            command=self._stop_process,
            state=tk.DISABLED,
        )
        self._stop_btn.pack(side=tk.LEFT, padx=(8, 0))

        self._process_progress = ttk.Progressbar(
            action,
            mode="indeterminate",
            style="Accent.Horizontal.TProgressbar",
            length=170,
        )
        self._process_progress.pack(side=tk.RIGHT, padx=(8, 0))

    def _build_static_motion_tab(self, notebook: ttk.Notebook) -> None:
        tab = _StyledFrame(notebook, padx=10, pady=8)
        tab.columnconfigure(1, weight=1)
        notebook.add(tab, text="Static location")

        coord_row = tk.Frame(tab, bg=C_PANEL)
        coord_row.grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        for text, value in [("Lat/Lon/Height", "llh"), ("ECEF X/Y/Z", "ecef")]:
            tk.Radiobutton(
                coord_row,
                text=text,
                value=value,
                variable=self._static_coord_var,
                bg=C_PANEL,
                fg=C_TEXT,
                activebackground=C_PANEL,
                activeforeground=C_ACCENT,
                selectcolor=C_ENTRY_BG,
                font=FONT_BODY,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 12))

        for row, label, var in [
            (1, "Latitude (deg)", self._llh_lat_var),
            (2, "Longitude (deg)", self._llh_lon_var),
            (3, "Height (m)", self._llh_hgt_var),
            (1, "ECEF X (m)", self._ecef_x_var),
            (2, "ECEF Y (m)", self._ecef_y_var),
            (3, "ECEF Z (m)", self._ecef_z_var),
        ]:
            col = 0 if "ECEF" not in label else 2
            _FieldLabel(tab, label).grid(row=row, column=col, sticky="w", pady=3, padx=(0, 8))
            _Entry(tab, textvariable=var, width=14).grid(
                row=row, column=col + 1, sticky="ew", pady=3, padx=(0, 10)
            )

    def _build_csv_motion_tab(self, notebook: ttk.Notebook) -> None:
        tab = _StyledFrame(notebook, padx=10, pady=8)
        tab.columnconfigure(1, weight=1)
        notebook.add(tab, text="Dynamic CSV")

        fmt = tk.Frame(tab, bg=C_PANEL)
        fmt.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        for text, value in [("ECEF positions", "ecef"), ("Lat/Lon/Height", "llh")]:
            tk.Radiobutton(
                fmt,
                text=text,
                value=value,
                variable=self._traj_format_var,
                bg=C_PANEL,
                fg=C_TEXT,
                activebackground=C_PANEL,
                activeforeground=C_ACCENT,
                selectcolor=C_ENTRY_BG,
                font=FONT_BODY,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 12))

        self._path_row(tab, 1, "CSV file", self._csv_file_var, self._browse_csv_file)
        tk.Label(
            tab,
            text="Use ECEF x,y,z or latitude,longitude,height columns matching the selected format.",
            fg=C_MUTED,
            bg=C_PANEL,
            font=("Courier New", 8),
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))

    def _build_nmea_motion_tab(self, notebook: ttk.Notebook) -> None:
        tab = _StyledFrame(notebook, padx=10, pady=8)
        tab.columnconfigure(1, weight=1)
        notebook.add(tab, text="NMEA GGA")
        self._path_row(tab, 0, "GGA stream file", self._nmea_file_var, self._browse_nmea_file)
        tk.Label(
            tab,
            text="Text file containing NMEA GGA sentences for trajectory simulation.",
            fg=C_MUTED,
            bg=C_PANEL,
            font=("Courier New", 8),
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(4, 0))

    def _build_log_panel(self) -> None:
        log_frame = tk.Frame(self, bg=C_BG, padx=24)
        log_frame.grid(row=3, column=0, sticky="nsew", pady=(0, 16))
        log_frame.rowconfigure(1, weight=1)
        log_frame.columnconfigure(0, weight=1)

        header = tk.Frame(log_frame, bg=C_BG)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        _SectionLabel(header, "Compiler and Simulation Log", bg=C_BG).pack(side=tk.LEFT)
        _GhostButton(header, text="Clear", command=self._clear_log, bg=C_BG).pack(side=tk.RIGHT)

        self._sim_log = scrolledtext.ScrolledText(
            log_frame,
            height=11,
            bg=C_ENTRY_BG,
            fg=C_TEXT,
            font=FONT_MONO,
            relief=tk.FLAT,
            wrap=tk.WORD,
            state=tk.DISABLED,
            insertbackground=C_ACCENT,
            highlightthickness=1,
            highlightbackground=C_BORDER,
            highlightcolor=C_ACCENT,
        )
        self._sim_log.grid(row=1, column=0, sticky="nsew")
        self._sim_log.tag_config("success", foreground=C_SUCCESS)
        self._sim_log.tag_config("error", foreground=C_ERROR)
        self._sim_log.tag_config("warn", foreground=C_WARNING)
        self._sim_log.tag_config("info", foreground=C_TEXT)
        self._sim_log.tag_config("muted", foreground=C_MUTED)

    # ------------------------------------------------------------------
    # Small UI helpers
    # ------------------------------------------------------------------

    def _path_row(self, parent, row: int, label: str, var: tk.StringVar, command) -> None:
        _FieldLabel(parent, label).grid(row=row, column=0, sticky="w", pady=5, padx=(0, 8))
        _Entry(parent, textvariable=var).grid(row=row, column=1, sticky="ew", pady=5, padx=(8, 6))
        _GhostButton(parent, text="Browse", command=command).grid(row=row, column=2, sticky="e", pady=5)

    def _attach_tooltip(self, widget: tk.Widget, text: str) -> None:
        tip = {"window": None}

        def show(_event):
            if tip["window"] is not None:
                return
            x = widget.winfo_rootx() + 16
            y = widget.winfo_rooty() + widget.winfo_height() + 6
            win = tk.Toplevel(widget)
            win.wm_overrideredirect(True)
            win.wm_geometry(f"+{x}+{y}")
            tk.Label(
                win,
                text=text,
                bg=C_ENTRY_BG,
                fg=C_TEXT,
                relief=tk.SOLID,
                borderwidth=1,
                font=("Courier New", 8),
                padx=8,
                pady=4,
            ).pack()
            tip["window"] = win

        def hide(_event):
            if tip["window"] is not None:
                tip["window"].destroy()
                tip["window"] = None

        widget.bind("<Enter>", show)
        widget.bind("<Leave>", hide)

    # ------------------------------------------------------------------
    # Browsers and defaults
    # ------------------------------------------------------------------

    def _browse_source_dir(self) -> None:
        path = filedialog.askdirectory(title="Select gps-sdr-sim source directory")
        if path:
            old_source_dir = self._src_dir_var.get().strip()
            old_output_dir = self._output_dir_var.get().strip() if hasattr(self, "_output_dir_var") else ""
            self._src_dir_var.set(path)
            if not old_output_dir or old_output_dir == old_source_dir:
                self._output_dir_var.set(path)

    def _browse_compile_output_dir(self) -> None:
        path = filedialog.askdirectory(title="Select compiled executable output directory")
        if path:
            self._output_dir_var.set(path)

    def _browse_executable(self) -> None:
        path = filedialog.askopenfilename(title="Select compiled gps-sdr-sim executable")
        if path:
            self._exe_var.set(path)
            self._compiled_executable = path
            self._exe_status_var.set(f"Executable: {Path(path).name}")

    def _browse_nav_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Select BRDC navigation file",
            filetypes=[("RINEX navigation", "*.n *.nav *.rnx"), ("All files", "*.*")],
        )
        if path:
            self._nav_file_var.set(path)

    def _browse_csv_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Select trajectory CSV file",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if path:
            self._csv_file_var.set(path)

    def _browse_nmea_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Select NMEA GGA stream file",
            filetypes=[("Text files", "*.txt *.nmea *.log"), ("All files", "*.*")],
        )
        if path:
            self._nmea_file_var.set(path)

    def _browse_output_file(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Save simulated GPS baseband signal",
            defaultextension=".bin",
            initialfile=Path(self._output_file_var.get() or "gpssim.bin").name,
            filetypes=[("Binary files", "*.bin"), ("All files", "*.*")],
        )
        if path:
            self._output_file_var.set(path)

    def _on_latest_brdc_change(self, *_args) -> None:
        current = self._nav_file_var.get().strip()
        latest = self._latest_brdc_var.get().strip()
        if not current or current == self._last_brdc_seen:
            self._nav_file_var.set(latest)
        self._last_brdc_seen = latest

    def _on_motion_tab_changed(self, _event=None) -> None:
        idx = self._motion_notebook.index(self._motion_notebook.select())
        self._motion_mode_var.set(["static", "csv", "nmea"][idx])

    @staticmethod
    def _find_latest_brdc_file() -> str:
        data_dir = Path(__file__).resolve().parents[2] / "data"
        candidates = sorted(
            data_dir.glob("brdc*.*n"),
            key=lambda p: p.stat().st_mtime if p.exists() else 0,
            reverse=True,
        )
        return str(candidates[0]) if candidates else ""

    @staticmethod
    def _detect_project_executable() -> str:
        exe_name = "gps-sdr-sim.exe" if os.name == "nt" else "gps-sdr-sim"
        path = Path(__file__).resolve().parents[2] / exe_name
        return str(path) if path.exists() else ""

    def _initial_executable_status(self) -> str:
        exe = self._detect_project_executable()
        if exe:
            self._compiled_executable = exe
            return f"Executable detected: {Path(exe).name}"
        return "No compiled executable selected yet"

    # ------------------------------------------------------------------
    # Logging and process management
    # ------------------------------------------------------------------

    def _log_line(self, msg: str, tag: str = "info") -> None:
        ts = datetime.datetime.now(datetime.UTC).strftime("%H:%M:%S")
        self._sim_log.config(state=tk.NORMAL)
        self._sim_log.insert(tk.END, f"[{ts}]  {msg}\n", tag)
        self._sim_log.see(tk.END)
        self._sim_log.config(state=tk.DISABLED)

    def _clear_log(self) -> None:
        self._sim_log.config(state=tk.NORMAL)
        self._sim_log.delete("1.0", tk.END)
        self._sim_log.config(state=tk.DISABLED)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = tk.DISABLED if busy else tk.NORMAL
        self._compile_btn.config(state=state)
        self._clear_compile_btn.config(state=state)
        self._generate_btn.config(state=state)
        self._stop_btn.config(state=tk.NORMAL if busy else tk.DISABLED)
        if busy:
            self._process_progress.start(12)
        else:
            self._process_progress.stop()

    def _queue_log(self, msg: str, tag: str = "info") -> None:
        self._process_queue.put({"type": "log", "msg": msg, "tag": tag})

    def _run_command(self, cmd: list[str], cwd: Optional[Path] = None, env=None) -> int:
        self._queue_log("$ " + " ".join(shlex.quote(str(part)) for part in cmd), "muted")
        try:
            self._current_process = subprocess.Popen(
                cmd,
                cwd=str(cwd) if cwd else None,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=env,
            )
        except OSError as exc:
            self._queue_log(f"[ERROR] Could not start process: {exc}", "error")
            return 127

        assert self._current_process.stdout is not None
        for line in self._current_process.stdout:
            self._queue_log(line.rstrip())
        return_code = self._current_process.wait()
        self._current_process = None
        return return_code

    def _poll_process_queue(self) -> None:
        try:
            while True:
                item = self._process_queue.get_nowait()
                if item["type"] == "log":
                    self._log_line(item["msg"], item.get("tag", "info"))
                elif item["type"] == "done":
                    self._set_busy(False)
                    success = item["success"]
                    executable = item.get("executable")
                    if executable:
                        self._compiled_executable = executable
                        self._exe_var.set(executable)
                        self._exe_status_var.set(f"Executable ready: {Path(executable).name}")
                    self._log_line(item["msg"], "success" if success else "error")
                    if success and item.get("output_folder"):
                        self._offer_open_folder(item["output_folder"])
                    return
        except queue.Empty:
            pass

        if self._busy:
            self.after(100, self._poll_process_queue)

    def _stop_process(self) -> None:
        proc = self._current_process
        if proc and proc.poll() is None:
            self._log_line("Stopping active process ...", "warn")
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        self._set_busy(False)

    # ------------------------------------------------------------------
    # Compile
    # ------------------------------------------------------------------

    def _resolve_compile_output_path(self) -> Optional[Path]:
        output_dir_text = self._output_dir_var.get().strip()
        if not output_dir_text:
            return None
        exe_name = Path(self._output_exe_var.get().strip() or "gps-sdr-sim").name
        if os.name == "nt" and Path(exe_name).suffix.lower() != ".exe":
            exe_name = f"{exe_name}.exe"
        return Path(output_dir_text).expanduser().resolve() / exe_name

    def _clear_compilation_output(self) -> None:
        if self._busy:
            return
        output_path = self._resolve_compile_output_path()
        if output_path is None:
            messagebox.showwarning("Clear compilation", "Select an output directory first.")
            return
        if not output_path.exists():
            self._log_line(f"No compiled executable found in output directory: {output_path}", "warn")
            return
        if output_path.is_dir():
            messagebox.showwarning("Clear compilation", "The resolved compile output is a directory, not a file.")
            return
        if not messagebox.askyesno(
            "Clear compilation",
            f"Remove compiled executable from output directory?\n\n{output_path}",
        ):
            return
        try:
            output_path.unlink()
        except OSError as exc:
            messagebox.showerror("Clear compilation", f"Could not remove compiled executable: {exc}")
            self._log_line(f"Could not clear compiled executable: {exc}", "error")
            return
        if self._compiled_executable == str(output_path):
            self._compiled_executable = ""
            self._exe_var.set("")
            self._exe_status_var.set("Compiled executable cleared")
        self._log_line(f"Cleared compiled executable: {output_path}", "success")

    def _restore_header_backup(self) -> None:
        source_dir = Path(self._src_dir_var.get().strip()).expanduser()
        header_path = source_dir / "gpssim.h"
        backup_path = source_dir / "gpssim.h.codex-backup"
        if not backup_path.exists():
            messagebox.showinfo("Header backup", "No gpssim.h backup was found in the selected source directory.")
            return
        if not messagebox.askyesno(
            "Restore gpssim.h",
            "Restore gpssim.h from gpssim.h.codex-backup?",
        ):
            return
        try:
            shutil.copy2(backup_path, header_path)
        except OSError as exc:
            messagebox.showerror("Header restore", f"Could not restore gpssim.h: {exc}")
            return
        self._log_line(f"Restored gpssim.h from backup: {backup_path}", "success")

    def _write_gpssim_header_config(
        self,
        source_dir: Path,
        float_carr_phase: bool,
        user_motion_size: int,
        max_sat: int,
        max_chan: int,
    ) -> None:
        header_path = self._locate_source_file(source_dir, "gpssim.h")
        if header_path is None:
            raise ValueError("gpssim.h was not found in the selected source directory.")

        backup_path = header_path.with_name("gpssim.h.codex-backup")
        if not backup_path.exists():
            shutil.copy2(header_path, backup_path)
            self._queue_log(f"Created gpssim.h backup: {backup_path}", "muted")

        try:
            lines = header_path.read_text(encoding="utf-8").splitlines(keepends=True)
        except OSError as exc:
            raise ValueError(f"Could not read gpssim.h: {exc}") from exc

        lines, phase_count = self._replace_float_define(lines, float_carr_phase)
        lines, motion_count = self._replace_numeric_define(lines, "USER_MOTION_SIZE", user_motion_size)
        lines, sat_count = self._replace_numeric_define(lines, "MAX_SAT", max_sat)
        lines, chan_count = self._replace_numeric_define(lines, "MAX_CHAN", max_chan)

        missing = []
        if phase_count == 0:
            missing.append("FLOAT_CARR_PHASE")
        if motion_count == 0:
            missing.append("USER_MOTION_SIZE")
        if sat_count == 0:
            missing.append("MAX_SAT")
        if chan_count == 0:
            missing.append("MAX_CHAN")
        if missing:
            raise ValueError(f"gpssim.h could not be parsed for: {', '.join(missing)}")

        try:
            header_path.write_text("".join(lines), encoding="utf-8")
        except OSError as exc:
            raise ValueError(f"Could not update gpssim.h: {exc}") from exc

        phase_state = "enabled" if float_carr_phase else "disabled"
        self._queue_log(
            "Updated gpssim.h: "
            f"set USER_MOTION_SIZE={user_motion_size}, "
            f"set MAX_SAT={max_sat}, set MAX_CHAN={max_chan}, "
            f"{phase_state} FLOAT_CARR_PHASE",
            "success",
        )

    @staticmethod
    def _replace_float_define(lines: list[str], enabled: bool) -> tuple[list[str], int]:
        pattern = re.compile(r"^(?P<indent>\s*)(?://\s*)?#\s*define\s+FLOAT_CARR_PHASE\b(?P<suffix>.*?)(?P<newline>\r?\n)?$")
        count = 0
        updated: list[str] = []
        for line in lines:
            match = pattern.match(line)
            if match:
                prefix = "#define" if enabled else "// #define"
                newline = match.group("newline") or ""
                updated.append(f"{match.group('indent')}{prefix} FLOAT_CARR_PHASE{match.group('suffix')}{newline}")
                count += 1
            else:
                updated.append(line)
        return updated, count

    @staticmethod
    def _replace_numeric_define(lines: list[str], name: str, value: int) -> tuple[list[str], int]:
        pattern = re.compile(
            rf"^(?P<indent>\s*)(?://\s*)?#\s*define\s+{re.escape(name)}\b"
            r"(?P<space>\s+)(?:\(?\s*\d+\s*\)?)(?P<suffix>.*?)(?P<newline>\r?\n)?$"
        )
        count = 0
        updated: list[str] = []
        for line in lines:
            match = pattern.match(line)
            if match:
                newline = match.group("newline") or ""
                updated.append(f"{match.group('indent')}#define {name} ({value}){match.group('suffix')}{newline}")
                count += 1
            else:
                updated.append(line)
        return updated, count

    @staticmethod
    def _locate_source_file(source_dir: Path, filename: str) -> Optional[Path]:
        direct = source_dir / filename
        if direct.exists():
            return direct
        matches = sorted(source_dir.rglob(filename))
        return matches[0] if matches else None

    @staticmethod
    def _resolve_optimization_flag(selection: str) -> str:
        selection = selection.strip()
        if selection in OPTIMIZATION_OPTIONS:
            return OPTIMIZATION_OPTIONS[selection]
        if selection in OPTIMIZATION_OPTIONS.values():
            return selection
        raise ValueError("Select a valid optimization level.")

    def _start_compile(self) -> None:
        if self._busy:
            return
        try:
            source_dir = Path(self._src_dir_var.get().strip()).expanduser().resolve()
            user_motion_size = int(self._user_motion_size_var.get())
            max_sat = int(self._max_sat_var.get())
            max_chan = int(self._max_chan_var.get())
            output_dir_text = self._output_dir_var.get().strip()
            output_dir = Path(output_dir_text).expanduser().resolve() if output_dir_text else None
            extra_cflags = shlex.split(self._extra_cflags_var.get().strip())
            optimization = self._resolve_optimization_flag(self._optimization_var.get())
        except ValueError as exc:
            messagebox.showwarning("Build settings", f"Check numeric values and CFLAGS: {exc}")
            return

        if not source_dir.is_dir():
            messagebox.showwarning("Build settings", "Select a valid gps-sdr-sim source directory.")
            return
        if user_motion_size <= 0:
            messagebox.showwarning("Build settings", "User Motion Size must be greater than zero.")
            return
        if not (8 <= max_sat <= 40):
            messagebox.showwarning("Build settings", "MAX_SAT must be between 8 and 40.")
            return
        if not (4 <= max_chan <= 32):
            messagebox.showwarning("Build settings", "MAX_CHAN must be between 4 and 32.")
            return
        if max_chan > max_sat:
            messagebox.showwarning("Build settings", "MAX_CHAN should not exceed MAX_SAT.")
            return
        if output_dir is None:
            messagebox.showwarning("Build settings", "Select a compiled executable output directory.")
            return

        self._set_busy(True)
        thread = threading.Thread(
            target=self._compile_worker,
            args=(
                source_dir,
                user_motion_size,
                self._float_carr_phase_var.get(),
                max_sat,
                max_chan,
                optimization,
                extra_cflags,
                self._output_exe_var.get().strip() or "gps-sdr-sim",
                output_dir,
                self._clean_before_build_var.get(),
                self._build_mode_var.get(),
            ),
            daemon=True,
        )
        thread.start()
        self.after(100, self._poll_process_queue)

    def _compile_worker(
        self,
        source_dir: Path,
        user_motion_size: int,
        float_carr_phase: bool,
        max_sat: int,
        max_chan: int,
        optimization: str,
        extra_cflags: list[str],
        output_exe: str,
        output_dir: Path,
        clean: bool,
        build_mode: str,
    ) -> None:
        self._queue_log("Starting gps-sdr-sim build for laboratory signal simulation.", "muted")
        try:
            self._write_gpssim_header_config(
                source_dir,
                float_carr_phase,
                user_motion_size,
                max_sat,
                max_chan,
            )
        except (OSError, ValueError) as exc:
            self._process_queue.put({"type": "done", "success": False, "msg": str(exc)})
            return

        exe_name = Path(output_exe).name
        if os.name == "nt" and Path(exe_name).suffix.lower() != ".exe":
            exe_name = f"{exe_name}.exe"
        source_output_path = source_dir / exe_name
        final_output_path = output_dir / exe_name

        try:
            output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._process_queue.put({"type": "done", "success": False, "msg": f"Could not create output directory: {exc}"})
            return

        makefile_exists = any((source_dir / name).exists() for name in ("Makefile", "makefile"))
        use_make = build_mode in ("auto", "force_make") and makefile_exists
        if build_mode == "force_make" and not makefile_exists:
            self._process_queue.put({"type": "done", "success": False, "msg": "Makefile was not found."})
            return

        cflags = [f"-DUSER_MOTION_SIZE={user_motion_size}", optimization, *extra_cflags]
        env = os.environ.copy()
        env["CFLAGS"] = " ".join(cflags + shlex.split(env.get("CFLAGS", "")))

        if use_make:
            if clean:
                code = self._run_command(["make", "clean"], cwd=source_dir, env=env)
                if code != 0:
                    self._process_queue.put({"type": "done", "success": False, "msg": "Clean step failed."})
                    return
            code = self._run_command(["make", f"CFLAGS={env['CFLAGS']}"], cwd=source_dir, env=env)
            if code != 0:
                self._process_queue.put({"type": "done", "success": False, "msg": "Build failed."})
                return
            default_exe = source_dir / ("gps-sdr-sim.exe" if os.name == "nt" else "gps-sdr-sim")
            if not source_output_path.exists() and default_exe.exists() and source_output_path != default_exe:
                shutil.copy2(default_exe, source_output_path)
                source_output_path.chmod(source_output_path.stat().st_mode | 0o111)
                self._queue_log(f"Copied build output to {source_output_path}", "muted")
        else:
            gpssim_c = self._locate_source_file(source_dir, "gpssim.c")
            getopt_c = self._locate_source_file(source_dir, "getopt.c")
            if gpssim_c is None:
                self._process_queue.put({"type": "done", "success": False, "msg": "gpssim.c was not found."})
                return
            cmd = ["gcc", *cflags, "-I", str(gpssim_c.parent), "-o", str(source_output_path), str(gpssim_c)]
            if os.name == "nt" and getopt_c is not None:
                cmd.append(str(getopt_c))
            elif getopt_c is not None:
                self._queue_log(f"Located getopt.c: {getopt_c}", "muted")
            cmd.append("-lm")
            code = self._run_command(cmd, cwd=source_dir)
            if code != 0:
                self._process_queue.put({"type": "done", "success": False, "msg": "gcc build failed."})
                return

        if source_output_path.exists():
            if source_output_path.resolve() != final_output_path.resolve():
                shutil.copy2(source_output_path, final_output_path)
                final_output_path.chmod(final_output_path.stat().st_mode | 0o111)
                self._queue_log(f"Copied executable to output directory: {final_output_path}", "muted")
            else:
                final_output_path = source_output_path
            self._process_queue.put(
                {
                    "type": "done",
                    "success": True,
                    "msg": f"Compilation completed successfully: {final_output_path}",
                    "executable": str(final_output_path),
                }
            )
        else:
            self._process_queue.put(
                {"type": "done", "success": False, "msg": "Build finished, but the executable was not found."}
            )

    # ------------------------------------------------------------------
    # Generation
    # ------------------------------------------------------------------

    def _start_generate(self) -> None:
        if self._busy:
            return
        try:
            cmd, output_file = self._build_sim_command()
        except ValueError as exc:
            messagebox.showwarning("Simulation settings", str(exc))
            return

        try:
            duration = int(self._duration_var.get())
            motion_limit = int(self._user_motion_size_var.get())
        except ValueError:
            duration = motion_limit = 0
        if duration > motion_limit > 0:
            proceed = messagebox.askyesno(
                "Duration check",
                "Duration exceeds User Motion Size. Continue with the current settings?",
            )
            if not proceed:
                return

        self._set_busy(True)
        thread = threading.Thread(target=self._generate_worker, args=(cmd, output_file), daemon=True)
        thread.start()
        self.after(100, self._poll_process_queue)

    def _build_sim_command(self) -> tuple[list[str], Path]:
        executable_text = self._exe_var.get().strip() or self._compiled_executable
        nav_text = self._nav_file_var.get().strip()
        output_text = self._output_file_var.get().strip()
        if not executable_text:
            raise ValueError("Select a compiled gps-sdr-sim executable.")
        if not nav_text:
            raise ValueError("Select a BRDC navigation file.")
        if not output_text:
            raise ValueError("Choose an output file name.")

        executable = Path(executable_text).expanduser()
        nav_file = Path(nav_text).expanduser()
        output_file = Path(output_text).expanduser()

        if not executable.exists():
            raise ValueError("Select a compiled gps-sdr-sim executable.")
        if not nav_file.exists():
            raise ValueError("Select a valid BRDC navigation file.")
        if not output_file.name or output_file.is_dir():
            raise ValueError("Choose an output file name.")

        duration = int(self._duration_var.get())
        sample_rate = int(self._sample_rate_var.get())
        iq_bits = int(self._iq_bits_var.get())
        if duration <= 0 or sample_rate <= 0:
            raise ValueError("Duration and sampling frequency must be greater than zero.")

        cmd = [str(executable), "-e", str(nav_file)]
        mode = self._motion_mode_var.get()
        if mode == "static":
            if self._static_coord_var.get() == "ecef":
                x = self._required(self._ecef_x_var, "ECEF X")
                y = self._required(self._ecef_y_var, "ECEF Y")
                z = self._required(self._ecef_z_var, "ECEF Z")
                cmd += ["-c", f"{x},{y},{z}"]
            else:
                lat = self._required(self._llh_lat_var, "Latitude")
                lon = self._required(self._llh_lon_var, "Longitude")
                hgt = self._required(self._llh_hgt_var, "Height")
                cmd += ["-l", f"{lat},{lon},{hgt}"]
        elif mode == "csv":
            csv_file = Path(self._csv_file_var.get().strip()).expanduser()
            if not csv_file.exists():
                raise ValueError("Select a valid trajectory CSV file.")
            cmd += ["-u" if self._traj_format_var.get() == "ecef" else "-x", str(csv_file)]
        elif mode == "nmea":
            nmea_file = Path(self._nmea_file_var.get().strip()).expanduser()
            if not nmea_file.exists():
                raise ValueError("Select a valid NMEA GGA stream file.")
            cmd += ["-g", str(nmea_file)]

        start_time = self._start_time_var.get().strip()
        if start_time:
            cmd += ["-t", start_time]
        cmd += ["-d", str(duration), "-s", str(sample_rate), "-b", str(iq_bits), "-o", str(output_file)]

        if self._disable_iono_var.get():
            cmd.append("-i")
        if self._disable_pathloss_var.get():
            cmd.append("-p")
        if self._verbose_var.get():
            cmd.append("-v")
        return cmd, output_file

    @staticmethod
    def _required(var: tk.StringVar, label: str) -> str:
        value = var.get().strip()
        if not value:
            raise ValueError(f"{label} is required.")
        float(value)
        return value

    def _generate_worker(self, cmd: list[str], output_file: Path) -> None:
        output_file.parent.mkdir(parents=True, exist_ok=True)
        self._queue_log("Generating simulated GPS baseband signal.", "muted")
        code = self._run_command(cmd, cwd=output_file.parent)
        if code == 0 and output_file.exists():
            size_mb = output_file.stat().st_size / 1_048_576
            self._process_queue.put(
                {
                    "type": "done",
                    "success": True,
                    "msg": f"Simulation completed successfully: {output_file} ({size_mb:.2f} MB)",
                    "output_folder": str(output_file.parent),
                }
            )
        elif code == 0:
            self._process_queue.put(
                {"type": "done", "success": False, "msg": "Process completed, but output file was not found."}
            )
        else:
            self._process_queue.put(
                {"type": "done", "success": False, "msg": "Simulation process failed."}
            )

    def _offer_open_folder(self, folder: str) -> None:
        if not messagebox.askyesno("Simulation complete", "Simulation completed successfully. Open output folder?"):
            return
        try:
            if os.name == "nt":
                os.startfile(folder)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception as exc:
            self._log_line(f"Could not open folder: {exc}", "warn")


# ===========================================================================
# Tab 3 — Signal File Manager  (placeholder)
# ===========================================================================

class SignalFileManagerTab(tk.Frame):
    def __init__(self, master, **kwargs):
        super().__init__(master, bg=C_BG, **kwargs)
        self._build_ui()

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        hdr = tk.Frame(self, bg=C_BG, padx=24, pady=14)
        hdr.grid(row=0, column=0, sticky="ew")
        tk.Label(
            hdr, text="Signal File Manager",
            font=FONT_TITLE, fg=C_TEXT, bg=C_BG
        ).pack(side=tk.LEFT)
        _pill_badge(hdr, "Coming soon").pack(side=tk.RIGHT)

        _Divider(self, bg=C_BORDER).grid(row=1, column=0, sticky="ew", padx=24)

        panel = _StyledFrame(self, padx=24, pady=20)
        panel.grid(row=2, column=0, sticky="ew", padx=24, pady=16)
        panel.columnconfigure(1, weight=1)

        _SectionLabel(panel, "Baseband File Selection").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 10)
        )
        _FieldLabel(panel, ".bin File").grid(row=1, column=0, sticky="w", pady=6, padx=(0, 12))

        self._file_path_var = tk.StringVar(value="No file selected")
        path_entry = _Entry(panel, textvariable=self._file_path_var, state="disabled")
        path_entry.grid(row=1, column=1, sticky="ew", pady=6, padx=(0, 8))

        _GhostButton(panel, text="Browse …", command=self._browse_file).grid(row=1, column=2)

        self._file_info_label = tk.Label(
            panel, text="", fg=C_MUTED, bg=C_PANEL, font=("Courier New", 9)
        )
        self._file_info_label.grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))

        # Placeholder list
        list_frame = tk.Frame(self, bg=C_BG, padx=24)
        list_frame.grid(row=3, column=0, sticky="nsew", pady=(0, 16))
        list_frame.rowconfigure(1, weight=1)
        list_frame.columnconfigure(0, weight=1)
        _SectionLabel(list_frame, "Files in data/", bg=C_BG).grid(row=0, column=0, sticky="w")
        lb = tk.Listbox(
            list_frame, bg=C_ENTRY_BG, fg=C_TEXT, font=FONT_MONO,
            relief=tk.FLAT, highlightthickness=1,
            highlightbackground=C_BORDER, selectbackground=C_BORDER,
            selectforeground=C_ACCENT,
        )
        lb.grid(row=1, column=0, sticky="nsew", pady=(6, 0))
        self._refresh_file_list(lb)

    def _browse_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Select baseband signal file",
            filetypes=[("Binary files", "*.bin"), ("All files", "*.*")],
        )
        if path:
            self._file_path_var.set(path)
            size_mb = os.path.getsize(path) / 1_048_576
            self._file_info_label.config(
                text=f"Size: {size_mb:.2f} MB  |  Path: {path}",
                fg=C_SUCCESS,
            )

    @staticmethod
    def _refresh_file_list(lb: tk.Listbox) -> None:
        data_dir = os.path.join(os.path.dirname(__file__), "..", "..", "data")
        data_dir = os.path.normpath(data_dir)
        if os.path.isdir(data_dir):
            for fname in sorted(os.listdir(data_dir)):
                lb.insert(tk.END, fname)
        if lb.size() == 0:
            lb.insert(tk.END, "(empty)")


# ===========================================================================
# Tab 4 — HackRF Transmitter  (placeholder)
# ===========================================================================

class HackRFTab(tk.Frame):
    def __init__(self, master, **kwargs):
        super().__init__(master, bg=C_BG, **kwargs)
        self._build_ui()

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)

        hdr = tk.Frame(self, bg=C_BG, padx=24, pady=14)
        hdr.grid(row=0, column=0, sticky="ew")
        tk.Label(
            hdr, text="HackRF One Transmitter",
            font=FONT_TITLE, fg=C_TEXT, bg=C_BG
        ).pack(side=tk.LEFT)
        _pill_badge(hdr, "Coming soon").pack(side=tk.RIGHT)

        _Divider(self, bg=C_BORDER).grid(row=1, column=0, sticky="ew", padx=24)

        panel = _StyledFrame(self, padx=24, pady=20)
        panel.grid(row=2, column=0, sticky="ew", padx=24, pady=16)
        panel.columnconfigure(1, weight=1)

        _SectionLabel(panel, "Transmission Parameters").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 12)
        )

        fields = [
            ("Centre Frequency (Hz)", "1575420000   ← GPS L1"),
            ("Sample Rate (Hz)",      "2600000"),
            ("TX Gain (dB)",          "0"),
            ("IF Gain (dB)",          "47"),
            ("Baseband File",         "Select in Signal File Manager"),
        ]
        for i, (lbl, hint) in enumerate(fields):
            _FieldLabel(panel, lbl).grid(row=i + 1, column=0, sticky="w", pady=6, padx=(0, 12))
            e = _Entry(panel, fg=C_MUTED)
            e.insert(0, hint)
            e.config(state="disabled")
            e.grid(row=i + 1, column=1, sticky="ew", pady=6)

        btn_row = tk.Frame(panel, bg=C_PANEL)
        btn_row.grid(row=len(fields) + 1, column=0, columnspan=2, sticky="w", pady=(16, 0))

        _Button(
            btn_row, text="▶  Start Transmission",
            state=tk.DISABLED, bg=C_MUTED, cursor="arrow"
        ).pack(side=tk.LEFT, padx=(0, 8))

        _GhostButton(
            btn_row, text="■  Stop",
            state=tk.DISABLED, cursor="arrow"
        ).pack(side=tk.LEFT)

        # Device status
        tk.Label(
            panel,
            text="⚠  HackRF device integration will be available in a future release.",
            fg=C_WARNING, bg=C_PANEL, font=("Courier New", 9),
        ).grid(row=len(fields) + 2, column=0, columnspan=2, sticky="w", pady=(14, 0))


# ===========================================================================
# Small helper
# ===========================================================================

def _pill_badge(parent: tk.Widget, text: str) -> tk.Label:
    """Return a small badge label (not yet packed/gridded by this function)."""
    return tk.Label(
        parent,
        text=f"  {text}  ",
        bg=C_BORDER,
        fg=C_MUTED,
        font=("Courier New", 8),
        relief=tk.FLAT,
        padx=6,
        pady=2,
    )
