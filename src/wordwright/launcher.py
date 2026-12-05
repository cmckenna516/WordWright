from __future__ import annotations

import ctypes
import os
import subprocess
import time
import tkinter as tk
from datetime import date, timedelta
from pathlib import Path
from tkinter import filedialog
from typing import Callable

from . import __version__
from . import calibration
from .audio import microphone_devices
from .hardware import available_model_labels
from .hotkeys import (
    KEY_CHOICES,
    MODIFIER_CHOICES,
    hold_hotkey_label,
    hotkey_label,
    parse_hold_hotkey,
    parse_hotkey,
)
from .memory import MemoryEntry, Totals, TranscriptMemory
from .settings import SettingsStore, memory_folder_labels, parse_vocabulary
from .sounds import SoundPlayer
from .state import AppState
from .startup import StartupRegistration
from .theme import theme_for


class LauncherWindow:
    """Wordwright's compact, old-school desktop launcher."""

    _MEMORY_PAGE_LIMIT = 200

    _BACKGROUND = "#171919"
    _SIDEBAR = "#121414"
    _TITLEBAR = "#242624"
    _PANEL = "#101212"
    _PANEL_ACTIVE = "#2b2921"
    _BORDER = "#3b3b35"
    _TEXT = "#f2ecdc"
    _BODY = "#c3c0b6"
    _MUTED = "#87887f"
    _ACCENT = "#d6a84b"

    def __init__(
        self,
        root: tk.Tk,
        settings: SettingsStore,
        sounds: SoundPlayer,
        on_toggle: Callable[[], None],
        on_quit: Callable[[], None],
        on_settings_changed: Callable[[], None],
        on_model_changed: Callable[[], None] | None = None,
        model_explainer: Callable[[], str] | None = None,
        hotkey_changer: Callable[[str], str | None] | None = None,
        hold_hotkey_changer: Callable[[str], str | None] | None = None,
        startup_registration: StartupRegistration | None = None,
    ) -> None:
        self._root = root
        self._hotkey_changer = hotkey_changer or (lambda spec: None)
        self._hold_hotkey_changer = hold_hotkey_changer or (lambda spec: None)
        self._startup_registration = startup_registration or StartupRegistration()
        self._settings = settings
        self._sounds = sounds
        self._on_toggle = on_toggle
        self._on_quit = on_quit
        self._on_settings_changed = on_settings_changed
        self._on_model_changed = on_model_changed or (lambda: None)
        self._model_explainer = model_explainer or (lambda: "")
        self._memory = TranscriptMemory()
        self._memory_entries: list[MemoryEntry] = []
        self._visible_memory_entries: list[MemoryEntry] = []
        self._state = AppState.LOADING.value
        self._pages: dict[str, tk.Frame] = {}
        self._nav_buttons: dict[str, tk.Button] = {}
        self._active_page = ""
        self._configure_root()
        self._build_shell()
        self.show_page("dictate")

    def _configure_root(self) -> None:
        self._root.title("Wordwright")
        self._root.geometry("850x700")
        self._root.minsize(760, 680)
        self._root.configure(bg=self._BACKGROUND)
        self._root.protocol("WM_DELETE_WINDOW", self.hide)
        self._root.after(0, self._apply_dark_titlebar)

    def _apply_dark_titlebar(self) -> None:
        if os.name != "nt":
            return
        try:
            self._root.update_idletasks()
            value = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                self._root.winfo_id(), 20, ctypes.byref(value), ctypes.sizeof(value)
            )
        except (AttributeError, OSError, tk.TclError):
            pass

    def _build_shell(self) -> None:
        shell = tk.Frame(
            self._root,
            bg=self._BACKGROUND,
            highlightbackground="#4c4a42",
            highlightthickness=1,
        )
        shell.pack(fill="both", expand=True)

        header = tk.Frame(shell, height=48, bg=self._TITLEBAR)
        header.pack(fill="x")
        header.pack_propagate(False)
        self._build_wordmark(header)
        tk.Label(
            header,
            text="LOCAL DICTATION",
            bg=self._TITLEBAR,
            fg=self._MUTED,
            font=("Courier New", 8),
        ).pack(side="right", padx=17)

        body = tk.Frame(shell, bg=self._BACKGROUND)
        body.pack(fill="both", expand=True)
        sidebar = tk.Frame(body, width=176, bg=self._SIDEBAR)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        for key, label, glyph in (
            ("dictate", "Dictate", "●"),
            ("speech", "Speech", "✎"),
            ("memory", "Memory", "▤"),
            ("settings", "Settings", "⚙"),
        ):
            button = tk.Button(
                sidebar,
                text=f" {glyph}   {label}",
                anchor="w",
                padx=12,
                pady=10,
                bd=0,
                relief="flat",
                bg=self._SIDEBAR,
                fg=self._MUTED,
                activebackground=self._PANEL_ACTIVE,
                activeforeground=self._TEXT,
                font=("Trebuchet MS", 9),
                command=lambda page=key: self.show_page(page),
            )
            button.pack(fill="x", padx=10, pady=2)
            self._nav_buttons[key] = button

        tk.Button(
            sidebar,
            text="×   Quit Wordwright",
            anchor="w",
            padx=14,
            pady=9,
            bd=0,
            relief="flat",
            bg=self._SIDEBAR,
            fg=self._MUTED,
            activebackground=self._PANEL_ACTIVE,
            activeforeground=self._TEXT,
            font=("Courier New", 8),
            command=self._on_quit,
        ).pack(side="bottom", fill="x", padx=10, pady=12)

        content = tk.Frame(body, bg=self._BACKGROUND)
        content.pack(side="left", fill="both", expand=True)
        content.grid_rowconfigure(0, weight=1)
        content.grid_columnconfigure(0, weight=1)
        self._pages["dictate"] = self._build_dictate(content)
        self._pages["speech"] = self._build_speech(content)
        self._pages["memory"] = self._build_memory(content)
        self._pages["settings"] = self._build_settings(content)
        for page in self._pages.values():
            page.grid(row=0, column=0, sticky="nsew")

        footer = tk.Frame(shell, height=30, bg="#111313")
        footer.pack(fill="x")
        footer.pack_propagate(False)
        tk.Label(
            footer,
            text=f"WORDWRIGHT {__version__}",
            bg="#111313",
            fg="#71736d",
            font=("Courier New", 8),
        ).pack(side="left", padx=12)
        tk.Label(
            footer,
            text="Everything stays on this machine",
            bg="#111313",
            fg="#71736d",
            font=("Courier New", 8),
        ).pack(side="right", padx=12)

    def _build_wordmark(self, parent: tk.Widget) -> None:
        mark = tk.Canvas(parent, width=28, height=28, bg=self._TITLEBAR, highlightthickness=0)
        mark.pack(side="left", padx=(14, 5))
        mark.create_line(8, 21, 20, 7, fill=self._ACCENT, width=2)
        mark.create_line(13, 15, 22, 6, fill=self._ACCENT, width=4)
        mark.create_line(8, 22, 19, 22, fill="#9a7035", width=1)
        tk.Label(
            parent,
            text="WORDWRIGHT",
            bg=self._TITLEBAR,
            fg=self._TEXT,
            font=("Georgia", 11, "bold"),
        ).pack(side="left")

    def _page(self, parent: tk.Widget) -> tk.Frame:
        return tk.Frame(parent, bg=self._BACKGROUND, padx=42, pady=32)

    def _heading(self, parent: tk.Widget, eyebrow: str, title: str, copy: str) -> None:
        tk.Label(
            parent,
            text=eyebrow.upper(),
            bg=self._BACKGROUND,
            fg=self._ACCENT,
            font=("Courier New", 8, "bold"),
        ).pack(anchor="w")
        tk.Label(
            parent,
            text=title,
            bg=self._BACKGROUND,
            fg=self._TEXT,
            font=("Georgia", 22),
        ).pack(anchor="w", pady=(7, 5))
        tk.Label(
            parent,
            text=copy,
            bg=self._BACKGROUND,
            fg=self._MUTED,
            justify="left",
            wraplength=555,
            font=("Trebuchet MS", 9),
        ).pack(anchor="w")

    def _build_dictate(self, parent: tk.Widget) -> tk.Frame:
        page = self._page(parent)
        self._heading(
            page,
            "Local dictation utility",
            "Ready at your command.",
            "Tap your toggle shortcut for hands-free dictation, or hold your push-to-talk shortcut. "
            "Wordwright types the finished text where you left your cursor.",
        )
        status_panel = tk.Frame(
            page,
            bg=self._PANEL,
            highlightbackground=self._BORDER,
            highlightthickness=1,
            padx=15,
            pady=14,
        )
        status_panel.pack(fill="x", pady=(28, 0))
        self._status_orb = tk.Canvas(status_panel, width=18, height=18, bg=self._PANEL, highlightthickness=0)
        self._status_orb.pack(side="left", padx=(0, 9))
        self._orb_id = self._status_orb.create_oval(
            4, 4, 14, 14, fill=theme_for(AppState.LOADING).accent, outline=""
        )
        state_copy = tk.Frame(status_panel, bg=self._PANEL)
        state_copy.pack(side="left", fill="x", expand=True)
        tk.Label(
            state_copy,
            text="CURRENT STATE",
            bg=self._PANEL,
            fg=self._MUTED,
            font=("Courier New", 7),
        ).pack(anchor="w")
        self._status_label = tk.Label(
            state_copy,
            text=theme_for(AppState.LOADING).launcher_copy,
            bg=self._PANEL,
            fg=theme_for(AppState.LOADING).accent,
            font=("Trebuchet MS", 9),
        )
        self._status_label.pack(anchor="w", pady=(3, 0))
        self._keycaps = tk.Frame(status_panel, bg=self._PANEL)
        self._keycaps.pack(side="right")
        self._render_keycaps()

        self._record_button = tk.Button(
            page,
            text="●  Start dictation",
            padx=16,
            pady=10,
            bd=0,
            relief="flat",
            bg=self._ACCENT,
            fg="#1b160b",
            activebackground="#e2bc66",
            activeforeground="#1b160b",
            disabledforeground="#88887f",
            font=("Trebuchet MS", 9, "bold"),
            command=self._on_toggle,
        )
        self._record_button.pack(anchor="w", pady=(16, 0))

        details = tk.Frame(page, bg=self._BACKGROUND)
        details.pack(fill="x", side="bottom")
        for index, (label, value) in enumerate(
            (
                ("SCRIBE", "Choosing a model…"),
                ("PRIVACY", "Nothing is saved"),
                ("OVERLAY", "Closed scroll while idle"),
            )
        ):
            block = tk.Frame(details, bg=self._BACKGROUND)
            block.pack(side="left", fill="x", expand=True, padx=(0 if index == 0 else 10, 0))
            tk.Label(
                block,
                text=label,
                bg=self._BACKGROUND,
                fg=self._MUTED,
                font=("Courier New", 7),
            ).pack(anchor="w")
            value_label = tk.Label(
                block,
                text=value,
                bg=self._BACKGROUND,
                fg=self._BODY,
                font=("Trebuchet MS", 8),
            )
            value_label.pack(anchor="w", pady=(5, 0))
            if label == "SCRIBE":
                self._model_card = value_label
        return page

    def _render_keycaps(self) -> None:
        for child in self._keycaps.winfo_children():
            child.destroy()
        tk.Label(
            self._keycaps,
            text="HOLD",
            bg=self._PANEL,
            fg=self._MUTED,
            font=("Courier New", 7, "bold"),
        ).pack(side="left", padx=(0, 6))
        parts = hold_hotkey_label(self._settings.snapshot().hold_hotkey).split("+")
        for index, key in enumerate(parts):
            if index:
                tk.Label(self._keycaps, text="+", bg=self._PANEL, fg=self._MUTED, font=("Courier New", 8)).pack(side="left", padx=3)
            tk.Label(
                self._keycaps,
                text=key.upper(),
                bg="#292b29",
                fg="#c9c4b7",
                padx=6,
                pady=4,
                font=("Courier New", 7),
                highlightbackground="#4b4d46",
                highlightthickness=1,
            ).pack(side="left")

    def _build_memory(self, parent: tk.Widget) -> tk.Frame:
        page = self._page(parent)
        self._heading(
            page,
            "Optional local memory",
            "Keep every transcription when you choose",
            "Memory is off by default. When it is on, Wordwright immediately appends each "
            "transcription to a plain daily Markdown file before typing at the cursor.",
        )

        destination = tk.Frame(page, bg=self._BACKGROUND)
        destination.pack(fill="x", pady=(14, 0))
        tk.Label(
            destination,
            text="Save new transcriptions to",
            bg=self._BACKGROUND,
            fg=self._TEXT,
            font=("Trebuchet MS", 9),
        ).pack(side="left")
        tk.Button(
            destination,
            text="+ Add folder…",
            command=self._add_memory_folder,
            bg=self._PANEL,
            fg=self._TEXT,
            activebackground=self._PANEL_ACTIVE,
            activeforeground=self._TEXT,
            bd=0,
            padx=9,
            pady=5,
            font=("Courier New", 8),
        ).pack(side="right", padx=(6, 0))
        tk.Button(
            destination,
            text="Forget",
            command=self._forget_memory_folder,
            bg=self._PANEL,
            fg=self._MUTED,
            activebackground=self._PANEL_ACTIVE,
            activeforeground=self._TEXT,
            bd=0,
            padx=9,
            pady=5,
            font=("Courier New", 8),
        ).pack(side="right", padx=(6, 0))
        self._memory_destination_display = tk.StringVar(value="Memory off")
        self._memory_destination_menu = tk.OptionMenu(
            destination,
            self._memory_destination_display,
            "Memory off",
        )
        self._memory_destination_menu.configure(
            width=27,
            anchor="e",
            bg=self._PANEL,
            fg=self._TEXT,
            activebackground=self._PANEL_ACTIVE,
            activeforeground=self._TEXT,
            highlightthickness=0,
            bd=0,
            font=("Courier New", 8),
        )
        self._memory_destination_menu["menu"].configure(
            bg=self._PANEL,
            fg=self._TEXT,
            activebackground=self._PANEL_ACTIVE,
        )
        self._memory_destination_menu.pack(side="right")
        self._memory_status = tk.Label(
            page,
            text="",
            bg=self._BACKGROUND,
            fg=self._MUTED,
            justify="left",
            wraplength=590,
            font=("Courier New", 8),
        )
        self._memory_status.pack(anchor="w", pady=(5, 0))

        controls = tk.Frame(page, bg=self._BACKGROUND)
        controls.pack(fill="x", pady=(12, 6))
        self._memory_search = tk.Entry(
            controls,
            bg=self._PANEL,
            fg=self._TEXT,
            insertbackground=self._TEXT,
            relief="flat",
            font=("Trebuchet MS", 9),
        )
        self._memory_search.pack(side="left", fill="x", expand=True, ipady=5)
        self._memory_search.bind("<Return>", lambda event: self._filter_memory_entries())
        tk.Button(
            controls,
            text="Search",
            command=self._filter_memory_entries,
            bg=self._ACCENT,
            fg="#1b160b",
            activebackground="#e2bc66",
            activeforeground="#1b160b",
            bd=0,
            padx=12,
            pady=5,
            font=("Trebuchet MS", 8, "bold"),
        ).pack(side="left", padx=(6, 0))
        self._memory_date_display = tk.StringVar(value="All dates")
        date_menu = tk.OptionMenu(
            controls,
            self._memory_date_display,
            "All dates",
            "Today",
            "Last 7 days",
            "Last 30 days",
            command=lambda value: self._filter_memory_entries(),
        )
        date_menu.configure(
            width=12,
            bg=self._PANEL,
            fg=self._TEXT,
            activebackground=self._PANEL_ACTIVE,
            activeforeground=self._TEXT,
            highlightthickness=0,
            bd=0,
            font=("Courier New", 8),
        )
        date_menu["menu"].configure(
            bg=self._PANEL,
            fg=self._TEXT,
            activebackground=self._PANEL_ACTIVE,
        )
        date_menu.pack(side="left", padx=(6, 0))
        self._memory_result_note = tk.Label(
            page,
            text="",
            bg=self._BACKGROUND,
            fg=self._MUTED,
            anchor="w",
            font=("Courier New", 7),
        )
        self._memory_result_note.pack(fill="x", pady=(0, 4))

        browser = tk.Frame(page, bg=self._BACKGROUND)
        browser.pack(fill="both", expand=True)
        left = tk.Frame(browser, bg=self._PANEL, width=235)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        self._memory_list = tk.Listbox(
            left,
            bg=self._PANEL,
            fg=self._BODY,
            selectbackground=self._PANEL_ACTIVE,
            selectforeground=self._TEXT,
            activestyle="none",
            borderwidth=0,
            highlightthickness=0,
            font=("Courier New", 8),
        )
        list_scroll = tk.Scrollbar(left, command=self._memory_list.yview)
        self._memory_list.configure(yscrollcommand=list_scroll.set)
        list_scroll.pack(side="right", fill="y")
        self._memory_list.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        self._memory_list.bind("<<ListboxSelect>>", self._show_memory_entry)

        right = tk.Frame(browser, bg=self._PANEL, padx=10, pady=8)
        right.pack(side="left", fill="both", expand=True, padx=(8, 0))
        self._memory_preview_title = tk.Label(
            right,
            text="Select a transcription",
            bg=self._PANEL,
            fg=self._ACCENT,
            anchor="w",
            font=("Courier New", 8, "bold"),
        )
        self._memory_preview_title.pack(fill="x")
        preview_frame = tk.Frame(right, bg=self._PANEL)
        preview_frame.pack(fill="both", expand=True, pady=(6, 0))
        self._memory_preview = tk.Text(
            preview_frame,
            wrap="word",
            bg=self._PANEL,
            fg=self._BODY,
            insertbackground=self._TEXT,
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            font=("Trebuchet MS", 9),
            state="disabled",
        )
        preview_scroll = tk.Scrollbar(preview_frame, command=self._memory_preview.yview)
        self._memory_preview.configure(yscrollcommand=preview_scroll.set)
        preview_scroll.pack(side="right", fill="y")
        self._memory_preview.pack(side="left", fill="both", expand=True)

        # Actions and totals are packed against the bottom edge before the
        # browser claims the remaining height, so a small window or larger
        # system font shrinks the list instead of hiding the totals.
        actions = tk.Frame(page, bg=self._BACKGROUND)
        for label, command in (
            ("Refresh", self._refresh_memory),
            ("Open folder", self._open_memory_folder),
            ("Copy", self._copy_memory_entry),
        ):
            tk.Button(
                actions,
                text=label,
                command=command,
                bg=self._PANEL,
                fg=self._TEXT,
                activebackground=self._PANEL_ACTIVE,
                activeforeground=self._TEXT,
                bd=0,
                padx=10,
                pady=4,
                font=("Courier New", 8),
            ).pack(side="left", padx=(0, 6))

        self._memory_archive_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            actions,
            text="Auto Archive",
            variable=self._memory_archive_var,
            command=self._save_memory_archive,
            bg=self._BACKGROUND,
            activebackground=self._BACKGROUND,
            selectcolor=self._PANEL_ACTIVE,
            fg=self._MUTED,
            activeforeground=self._TEXT,
            bd=0,
            highlightthickness=0,
            font=("Trebuchet MS", 8),
        ).pack(side="right")
        self._memory_archive_display = tk.StringVar(value="90 days")
        archive_menu = tk.OptionMenu(
            actions,
            self._memory_archive_display,
            "30 days",
            "90 days",
            "180 days",
            "365 days",
            command=lambda value: self._save_memory_archive(),
        )
        archive_menu.configure(
            width=9,
            bg=self._PANEL,
            fg=self._TEXT,
            activebackground=self._PANEL_ACTIVE,
            activeforeground=self._TEXT,
            highlightthickness=0,
            bd=0,
            font=("Courier New", 8),
        )
        archive_menu["menu"].configure(
            bg=self._PANEL,
            fg=self._TEXT,
            activebackground=self._PANEL_ACTIVE,
        )
        archive_menu.pack(side="right", padx=(0, 4))

        stats = tk.Frame(page, bg=self._PANEL, padx=10, pady=7)
        stats.pack(side="bottom", fill="x", pady=(7, 0), before=browser)
        actions.pack(side="bottom", fill="x", pady=(6, 0), before=browser)
        self._memory_stat_labels: dict[str, tk.Label] = {}
        for column, (key, heading) in enumerate(
            (("today", "TODAY"), ("week", "LAST 7 DAYS"), ("all_time", "ALL TIME"))
        ):
            stats.grid_columnconfigure(column, weight=1)
            tk.Label(
                stats,
                text=heading,
                bg=self._PANEL,
                fg=self._ACCENT,
                font=("Courier New", 7, "bold"),
            ).grid(row=0, column=column, sticky="w")
            label = tk.Label(
                stats,
                text="—",
                bg=self._PANEL,
                fg=self._BODY,
                justify="left",
                font=("Trebuchet MS", 8),
            )
            label.grid(row=1, column=column, sticky="w", pady=(2, 0))
            self._memory_stat_labels[key] = label
        calibration_row = tk.Frame(stats, bg=self._PANEL)
        calibration_row.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(7, 0))
        self._typing_status = tk.Label(
            calibration_row,
            text="",
            bg=self._PANEL,
            fg=self._MUTED,
            anchor="w",
            font=("Courier New", 7),
        )
        tk.Button(
            calibration_row,
            text="Calibrate typing…",
            command=self._open_typing_calibration,
            bg=self._PANEL_ACTIVE,
            fg=self._TEXT,
            activebackground=self._BORDER,
            activeforeground=self._TEXT,
            bd=0,
            padx=9,
            pady=3,
            font=("Courier New", 8),
        ).pack(side="right")
        # Packed after the button so a long summary never hides it.
        self._typing_status.pack(side="left", fill="x", expand=True)
        return page

    def _typing_summary(self) -> str:
        settings = self._settings.snapshot()
        wpm = settings.typing_wpm
        if wpm is None:
            return "Time saved compares dictation with your own typing speed."
        count = len(settings.typing_wpm_samples)
        return (
            f"Your typing: {wpm:.0f} words/min, average of {count} test"
            f"{'' if count == 1 else 's'}"
        )

    def _open_typing_calibration(self) -> None:
        """A one-minute, local typing test of the user's own composed words."""

        existing = getattr(self, "_typing_dialog", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        dialog = tk.Toplevel(self._root, bg=self._BACKGROUND, padx=18, pady=14)
        self._typing_dialog = dialog
        dialog.title("Calibrate typing speed")
        dialog.transient(self._root)
        dialog.geometry("620x430")
        prompts = calibration.PROMPTS
        prompt_index = len(self._settings.snapshot().typing_wpm_samples) % len(prompts)
        tk.Label(
            dialog,
            text="Type your own thoughts at your normal pace",
            bg=self._BACKGROUND,
            fg=self._TEXT,
            anchor="w",
            font=("Trebuchet MS", 11, "bold"),
        ).pack(fill="x")
        tk.Label(
            dialog,
            text=(
                f"The timer starts at your first key and stops after "
                f"{calibration.TEST_SECONDS} seconds. Fix typos as you normally would. "
                "Nothing you type is saved, only the speed."
            ),
            bg=self._BACKGROUND,
            fg=self._MUTED,
            anchor="w",
            justify="left",
            wraplength=580,
            font=("Trebuchet MS", 8),
        ).pack(fill="x", pady=(4, 8))
        tk.Label(
            dialog,
            text=f"Prompt: {prompts[prompt_index]}",
            bg=self._BACKGROUND,
            fg=self._ACCENT,
            anchor="w",
            justify="left",
            wraplength=580,
            font=("Trebuchet MS", 9),
        ).pack(fill="x")
        box = tk.Text(
            dialog,
            height=10,
            wrap="word",
            bg=self._PANEL,
            fg=self._TEXT,
            insertbackground=self._TEXT,
            relief="flat",
            font=("Trebuchet MS", 10),
        )
        box.pack(fill="both", expand=True, pady=(8, 8))
        footer = tk.Frame(dialog, bg=self._BACKGROUND)
        footer.pack(fill="x")
        timer = tk.Label(
            footer,
            text=f"{calibration.TEST_SECONDS} s",
            bg=self._BACKGROUND,
            fg=self._MUTED,
            font=("Courier New", 9),
        )
        timer.pack(side="left")
        state: dict[str, object] = {"started": None, "done": False}

        def elapsed() -> float:
            started = state["started"]
            return 0.0 if started is None else time.monotonic() - float(started)

        def finish() -> None:
            if state["done"]:
                return
            seconds = min(elapsed(), float(calibration.TEST_SECONDS))
            text = box.get("1.0", "end")
            wpm = calibration.words_per_minute(text, seconds)
            if wpm is None:
                timer.configure(
                    text=(
                        f"Keep going: at least {calibration.MINIMUM_SECONDS} s and "
                        f"{calibration.MINIMUM_WORDS} words are needed."
                    ),
                    fg=theme_for(AppState.ERROR).accent,
                )
                return
            state["done"] = True
            box.configure(state="disabled")
            try:
                self._settings.add_typing_sample(wpm)
            except ValueError as exc:
                timer.configure(text=str(exc), fg=theme_for(AppState.ERROR).accent)
                return
            average = self._settings.snapshot().typing_wpm or wpm
            timer.configure(
                text=f"{wpm:.0f} words/min this time · {average:.0f} average",
                fg=self._ACCENT,
            )
            finish_button.configure(text="Close", command=dialog.destroy)
            self._on_settings_changed()
            self._refresh_memory()

        def tick() -> None:
            if state["done"] or not dialog.winfo_exists():
                return
            remaining = calibration.TEST_SECONDS - elapsed()
            if remaining <= 0:
                finish()
                return
            timer.configure(text=f"{remaining:.0f} s", fg=self._TEXT)
            dialog.after(250, tick)

        def on_key(event: object | None = None) -> None:
            del event
            if state["started"] is None and not state["done"]:
                state["started"] = time.monotonic()
                tick()

        box.bind("<Key>", on_key)
        finish_button = tk.Button(
            footer,
            text="Finish early",
            command=finish,
            bg=self._ACCENT,
            fg="#1b160b",
            activebackground="#e2bc66",
            activeforeground="#1b160b",
            bd=0,
            padx=12,
            pady=5,
            font=("Trebuchet MS", 8, "bold"),
        )
        finish_button.pack(side="right")

        def reset() -> None:
            self._settings.clear_typing_samples()
            self._on_settings_changed()
            self._refresh_memory()
            timer.configure(text="Previous typing tests cleared.", fg=self._MUTED)

        tk.Button(
            footer,
            text="Clear past tests",
            command=reset,
            bg=self._PANEL,
            fg=self._MUTED,
            activebackground=self._PANEL_ACTIVE,
            activeforeground=self._TEXT,
            bd=0,
            padx=9,
            pady=5,
            font=("Courier New", 8),
        ).pack(side="right", padx=(0, 6))
        box.focus_set()

    def _refresh_memory_destination_menu(self) -> None:
        settings = self._settings.snapshot()
        labels = memory_folder_labels(settings.memory_folders)
        choices: list[tuple[str, str | None]] = [("Memory off (don't save)", None)]
        for folder in settings.memory_folders:
            label = labels[folder]
            if not Path(folder).is_dir():
                label += " (not found)"
            choices.append((label, folder))
        menu = self._memory_destination_menu["menu"]
        menu.delete(0, "end")
        self._memory_destination_choices = dict(choices)
        for label, folder in choices:
            menu.add_command(
                label=label,
                command=lambda value=folder, display=label: self._select_memory_destination(
                    value, display
                ),
            )
        active_label = choices[0][0]
        if settings.memory_folder is not None:
            active_label = next(
                (label for label, folder in choices if folder == settings.memory_folder),
                labels.get(settings.memory_folder, settings.memory_folder),
            )
        self._memory_destination_display.set(active_label)
        if settings.memory_folder is None:
            self._memory_status.configure(
                text="Memory is off. Failed text insertion still copies the transcription to the clipboard.",
                fg=self._MUTED,
            )
        else:
            available = Path(settings.memory_folder).is_dir()
            self._memory_status.configure(
                text=(
                    f"Saving every completed transcription to {settings.memory_folder}"
                    if available
                    else f"Selected folder is unavailable: {settings.memory_folder}"
                ),
                fg=self._MUTED if available else theme_for(AppState.ERROR).accent,
            )

    def _select_memory_destination(self, folder: str | None, display: str) -> None:
        self._settings.set_memory_destination(folder)
        self._memory_destination_display.set(display)
        self._on_settings_changed()
        self._refresh_memory()

    def _add_memory_folder(self) -> None:
        selected = filedialog.askdirectory(
            parent=self._root,
            title="Choose where Wordwright should save transcriptions",
            mustexist=True,
        )
        if not selected:
            return
        self._settings.add_memory_folder(selected, activate=True)
        self._on_settings_changed()
        self._refresh_memory()

    def _forget_memory_folder(self) -> None:
        active = self._settings.snapshot().memory_folder
        if active is None:
            self._memory_status.configure(
                text="Select a remembered folder before choosing Forget. Files are never deleted.",
                fg=self._MUTED,
            )
            return
        self._settings.remove_memory_folder(active)
        self._on_settings_changed()
        self._refresh_memory()

    def _save_memory_archive(self) -> None:
        days = None
        if self._memory_archive_var.get():
            days = int(self._memory_archive_display.get().split()[0])
        self._settings.update(memory_archive_days=days)
        self._on_settings_changed()
        self._refresh_memory()

    @staticmethod
    def _format_memory_totals(totals: Totals, typing_wpm: float | None = None) -> str:
        if totals.dictations == 0:
            return "No dictations"
        saved = calibration.format_saved(totals.seconds_saved(typing_wpm))
        if typing_wpm is None:
            saved = "Time saved: calibrate typing"
        return (
            f"{totals.dictations} · {totals.words:,} words · {totals.seconds / 60:.1f} min\n"
            f"{totals.words_per_minute:.0f} words/min spoken\n"
            f"{saved}"
        )

    def _refresh_memory(self) -> None:
        settings = self._settings.snapshot()
        self._refresh_memory_destination_menu()
        self._memory_archive_var.set(settings.memory_archive_days is not None)
        if settings.memory_archive_days is not None:
            self._memory_archive_display.set(f"{settings.memory_archive_days} days")
            for folder in settings.memory_folders:
                self._memory.archive_older_than(folder, settings.memory_archive_days)
        self._memory_entries = self._memory.entries(settings.memory_folders)
        stats = self._memory.stats(self._memory_entries)
        for key, label in self._memory_stat_labels.items():
            label.configure(
                text=self._format_memory_totals(getattr(stats, key), settings.typing_wpm)
            )
        self._typing_status.configure(text=self._typing_summary())
        self._filter_memory_entries()

    def _filter_memory_entries(self) -> None:
        query = self._memory_search.get().strip().casefold()
        cutoff: date | None = None
        today = date.today()
        selected_range = self._memory_date_display.get()
        if selected_range == "Today":
            cutoff = today
        elif selected_range == "Last 7 days":
            cutoff = today - timedelta(days=6)
        elif selected_range == "Last 30 days":
            cutoff = today - timedelta(days=29)
        matches: list[MemoryEntry] = []
        for entry in self._memory_entries:
            if cutoff is not None and entry.captured_at.astimezone().date() < cutoff:
                continue
            if query and query not in entry.path.name.casefold() and query not in self._memory.text(
                entry
            ).casefold():
                continue
            matches.append(entry)
        self._visible_memory_entries = matches[: self._MEMORY_PAGE_LIMIT]
        if len(matches) > self._MEMORY_PAGE_LIMIT:
            self._memory_result_note.configure(
                text=(
                    f"Showing the newest {self._MEMORY_PAGE_LIMIT} of {len(matches):,} matches. "
                    "Search and date filters scan the library only when requested."
                )
            )
        else:
            self._memory_result_note.configure(
                text=f"{len(matches):,} transcription{'s' if len(matches) != 1 else ''}"
            )
        self._memory_list.delete(0, "end")
        labels = memory_folder_labels(self._settings.snapshot().memory_folders)
        multiple = len(labels) > 1
        for entry in self._visible_memory_entries:
            folder_label = ""
            if multiple:
                owner = next(
                    (
                        label
                        for folder, label in labels.items()
                        if entry.path == Path(folder) or Path(folder) in entry.path.parents
                    ),
                    "",
                )
                folder_label = f"{owner} · " if owner else ""
            self._memory_list.insert(
                "end",
                f"{folder_label}{entry.captured_at.astimezone():%Y-%m-%d %H:%M:%S}",
            )
        self._clear_memory_preview()

    def _selected_memory_entry(self) -> MemoryEntry | None:
        selected = self._memory_list.curselection()
        if not selected:
            return None
        index = int(selected[0])
        if index >= len(self._visible_memory_entries):
            return None
        return self._visible_memory_entries[index]

    def _show_memory_entry(self, event: object | None = None) -> None:
        del event
        entry = self._selected_memory_entry()
        if entry is None:
            self._clear_memory_preview()
            return
        self._memory_preview_title.configure(
            text=(
                f"{entry.captured_at.astimezone():%A, %B %d, %Y at %I:%M:%S %p}  ·  "
                f"{entry.word_count} words  ·  {entry.words_per_minute:.0f} words/min"
            )
        )
        self._memory_preview.configure(state="normal")
        self._memory_preview.delete("1.0", "end")
        self._memory_preview.insert("1.0", self._memory.text(entry))
        self._memory_preview.configure(state="disabled")

    def _clear_memory_preview(self) -> None:
        self._memory_preview_title.configure(text="Select a transcription")
        self._memory_preview.configure(state="normal")
        self._memory_preview.delete("1.0", "end")
        self._memory_preview.configure(state="disabled")

    def _copy_memory_entry(self) -> None:
        entry = self._selected_memory_entry()
        if entry is None:
            return
        self._root.clipboard_clear()
        self._root.clipboard_append(self._memory.text(entry))
        self._memory_preview_title.configure(text="Copied transcription to the clipboard")

    def _open_memory_folder(self) -> None:
        entry = self._selected_memory_entry()
        folder = entry.path.parent if entry is not None else None
        if folder is None:
            active = self._settings.snapshot().memory_folder
            folder = Path(active) if active else None
        if folder is None or not folder.is_dir():
            return
        if os.name == "nt":
            os.startfile(folder)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(folder)])

    def _build_speech(self, parent: tk.Widget) -> tk.Frame:
        page = self._page(parent)
        self._heading(
            page,
            "Speech recognition",
            "Words Wordwright should know",
            "Names, products, and jargon the model tends to misspell. One per line. "
            "Changes apply to your next dictation.",
        )
        body = tk.Frame(page, bg=self._BACKGROUND)
        body.pack(fill="both", expand=True, pady=(16, 0))
        self._vocabulary_text = tk.Text(
            body,
            height=7,
            wrap="word",
            bg=self._PANEL,
            fg=self._TEXT,
            insertbackground=self._ACCENT,
            selectbackground=self._PANEL_ACTIVE,
            highlightbackground=self._BORDER,
            highlightcolor=self._ACCENT,
            highlightthickness=1,
            bd=0,
            padx=10,
            pady=8,
            font=("Trebuchet MS", 9),
        )
        self._vocabulary_text.pack(fill="x")
        self._vocabulary_text.insert("1.0", "\n".join(self._settings.snapshot().vocabulary))

        actions = tk.Frame(body, bg=self._BACKGROUND)
        actions.pack(fill="x", pady=(8, 0))
        tk.Button(
            actions,
            text="Save words",
            command=self._save_vocabulary,
            bg=self._ACCENT,
            fg="#1b160b",
            activebackground="#e2bc66",
            activeforeground="#1b160b",
            bd=0,
            padx=12,
            pady=5,
            font=("Trebuchet MS", 8, "bold"),
        ).pack(side="left")
        self._vocabulary_status = tk.Label(
            actions,
            text=self._vocabulary_summary(len(self._settings.snapshot().vocabulary)),
            bg=self._BACKGROUND,
            fg=self._MUTED,
            font=("Trebuchet MS", 8),
        )
        self._vocabulary_status.pack(side="left", padx=(10, 0))

        self._section_label(body, "SPEECH MODEL", top=20)
        self._model_var = tk.StringVar(value=self._settings.snapshot().model_choice)
        self._option_row(
            body,
            "Model",
            self._model_var,
            {label: key for key, label in available_model_labels().items()},
            self._save_model_choice,
            width=34,
        )
        self._model_note = tk.Label(
            body,
            text=self._model_explainer(),
            bg=self._BACKGROUND,
            fg=self._MUTED,
            justify="left",
            wraplength=540,
            font=("Trebuchet MS", 8),
        )
        self._model_note.pack(anchor="w", pady=(4, 0))
        return page

    @staticmethod
    def _vocabulary_summary(count: int) -> str:
        if count == 0:
            return "No custom words yet."
        return f"{count} word{'s' if count != 1 else ''} saved. Keep the list short; only the first ~220 tokens are used."

    def _save_vocabulary(self) -> None:
        terms = parse_vocabulary(self._vocabulary_text.get("1.0", "end"))
        try:
            self._settings.update(vocabulary=terms)
        except ValueError as exc:
            self._vocabulary_status.configure(text=str(exc), fg=theme_for(AppState.ERROR).accent)
            return
        self._vocabulary_text.delete("1.0", "end")
        self._vocabulary_text.insert("1.0", "\n".join(terms))
        self._vocabulary_status.configure(text=self._vocabulary_summary(len(terms)), fg=self._MUTED)

    def _save_model_choice(self) -> None:
        self._settings.update(model_choice=self._model_var.get())
        self._model_note.configure(text=self._model_explainer())
        self._on_model_changed()

    def _build_settings(self, parent: tk.Widget) -> tk.Frame:
        page = tk.Frame(parent, bg=self._BACKGROUND)
        canvas = tk.Canvas(
            page,
            bg=self._BACKGROUND,
            highlightthickness=0,
            borderwidth=0,
        )
        scrollbar = tk.Scrollbar(page, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        scroller = tk.Frame(canvas, bg=self._BACKGROUND, padx=42, pady=24)
        scroller_id = canvas.create_window((0, 0), window=scroller, anchor="nw")
        scroller.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(scroller_id, width=event.width),
        )
        self._settings_canvas = canvas
        self._root.bind_all("<MouseWheel>", self._scroll_settings, add="+")

        self._heading(scroller, "Preferences", "Settings", "Keep the utility quiet, local, and easy to understand.")
        settings = self._settings.snapshot()
        self._overlay_var = tk.BooleanVar(value=settings.show_overlay_always)
        self._sounds_var = tk.BooleanVar(value=settings.sounds_enabled)
        self._position_var = tk.StringVar(value=settings.overlay_position)
        self._startup_var = tk.BooleanVar(value=self._startup_registration.is_enabled())
        body = tk.Frame(scroller, bg=self._BACKGROUND)
        body.pack(fill="both", expand=True, pady=(18, 0))
        self._section_label(body, "AUDIO INPUT")
        self._microphone_row(body)
        self._section_label(body, "SHORTCUTS")
        self._shortcut_row(body)
        self._hold_shortcut_row(body)
        self._section_label(body, "WINDOWS", top=17)
        startup_available = self._startup_registration.available
        self._check_row(
            body,
            "Start Wordwright when I sign in to Windows",
            (
                "Starts with only the compact scroll visible. Opening Wordwright yourself still opens the full window."
                if startup_available
                else "Available in the installed Windows app."
            ),
            self._startup_var,
            self._save_startup,
            enabled=startup_available,
        )
        self._startup_status = tk.Label(
            body,
            text="",
            bg=self._BACKGROUND,
            fg=self._MUTED,
            justify="left",
            wraplength=540,
            font=("Trebuchet MS", 8),
        )
        self._startup_status.pack(anchor="w")
        self._section_label(body, "OVERLAY", top=17)
        self._check_row(
            body,
            "Keep the scroll available",
            "When off, the overlay appears only while Wordwright is actively working.",
            self._overlay_var,
            self._save_overlay_visibility,
        )
        self._option_row(
            body,
            "Overlay position",
            self._position_var,
            {
                "Top center": "top_center",
                "Bottom center": "bottom_center",
                "Left center": "left_center",
                "Right center": "right_center",
            },
            self._save_overlay_position,
        )
        self._section_label(body, "SOUNDS", top=17)
        self._check_row(
            body,
            "Enable sound cues",
            "Optional local WAV files play when recording starts and stops.",
            self._sounds_var,
            self._save_sounds_enabled,
        )
        self._sound_row(body, "Start sound", "start_sound_path")
        self._sound_row(body, "Stop sound", "stop_sound_path")
        return page

    def _scroll_settings(self, event: tk.Event) -> None:
        if self._active_page != "settings":
            return
        try:
            x, y = self._root.winfo_pointerxy()
            widget = self._root.winfo_containing(x, y)
        except tk.TclError:
            return
        while widget is not None and widget is not self._settings_canvas:
            widget = getattr(widget, "master", None)
        if widget is self._settings_canvas and event.delta:
            self._settings_canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def _microphone_row(self, parent: tk.Widget) -> None:
        row = tk.Frame(parent, bg=self._BACKGROUND)
        row.pack(fill="x", pady=(4, 2))
        tk.Label(
            row,
            text="Microphone",
            bg=self._BACKGROUND,
            fg=self._TEXT,
            font=("Trebuchet MS", 9),
        ).pack(side="left")
        tk.Button(
            row,
            text="Refresh",
            command=self._refresh_microphones,
            bg=self._PANEL,
            fg=self._TEXT,
            activebackground=self._PANEL_ACTIVE,
            activeforeground=self._TEXT,
            bd=0,
            padx=9,
            pady=5,
            font=("Courier New", 8),
        ).pack(side="right", padx=(6, 0))
        self._microphone_display = tk.StringVar(value="Windows default")
        self._microphone_menu = tk.OptionMenu(
            row,
            self._microphone_display,
            "Windows default",
            command=self._choose_microphone,
        )
        self._microphone_menu.configure(
            width=35,
            anchor="e",
            bg=self._PANEL,
            fg=self._TEXT,
            activebackground=self._PANEL_ACTIVE,
            activeforeground=self._TEXT,
            highlightthickness=0,
            bd=0,
            font=("Courier New", 8),
        )
        self._microphone_menu["menu"].configure(
            bg=self._PANEL,
            fg=self._TEXT,
            activebackground=self._PANEL_ACTIVE,
        )
        self._microphone_menu.pack(side="right")
        self._microphone_status = tk.Label(
            parent,
            text="",
            bg=self._BACKGROUND,
            fg=self._MUTED,
            justify="left",
            wraplength=540,
            font=("Trebuchet MS", 8),
        )
        self._microphone_status.pack(anchor="w", pady=(0, 8))
        self._refresh_microphones()

    def _refresh_microphones(self) -> None:
        selected = self._settings.snapshot().microphone_device
        display = "Windows default"
        try:
            devices = microphone_devices()
        except Exception as exc:
            self._microphone_choices = {"Windows default": None}
            if selected is not None:
                display = f"Unavailable: {selected}"
                self._microphone_choices[display] = selected
            self._microphone_status.configure(
                text=f"Wordwright could not read the available microphones: {exc}",
                fg=theme_for(AppState.ERROR).accent,
            )
        else:
            self._microphone_choices = {
                "Windows default": None,
                **{device.label: device.identifier for device in devices},
            }
            if selected is None:
                note = "Follows the Windows default input device, including future Windows changes."
                display = "Windows default"
            elif selected in self._microphone_choices.values():
                note = "Wordwright will use this microphone even when the Windows default is different."
                display = next(
                    label for label, identifier in self._microphone_choices.items()
                    if identifier == selected
                )
            else:
                note = (
                    "This preferred microphone is not connected. Connect it and select Refresh, "
                    "or choose another input."
                )
                display = f"Unavailable: {selected}"
                self._microphone_choices[display] = selected
            self._microphone_status.configure(text=note, fg=self._MUTED)

        menu = self._microphone_menu["menu"]
        menu.delete(0, "end")
        for label in self._microphone_choices:
            menu.add_command(
                label=label,
                command=lambda value=label: self._select_microphone_label(value),
            )
        self._microphone_display.set(display)

    def _select_microphone_label(self, label: str) -> None:
        self._microphone_display.set(label)
        self._choose_microphone(label)

    def _choose_microphone(self, label: str) -> None:
        identifier = self._microphone_choices[label]
        self._settings.update(microphone_device=identifier)
        self._microphone_status.configure(
            text=(
                "Follows the Windows default input device, including future Windows changes."
                if identifier is None
                else "Wordwright will use this microphone even when the Windows default is different."
            ),
            fg=self._MUTED,
        )
        self._on_settings_changed()

    @staticmethod
    def _key_display(key: str) -> str:
        return key.title() if key == "space" else key.upper()

    def _shortcut_row(self, parent: tk.Widget) -> None:
        current = parse_hotkey(self._settings.snapshot().hotkey)
        modifier_options = dict(MODIFIER_CHOICES)
        current_mods = next(
            (label for label, mods in modifier_options.items() if mods == current.modifiers),
            None,
        )
        if current_mods is None:
            current_mods = " + ".join(m.title() for m in current.modifiers)
            modifier_options[current_mods] = current.modifiers
        self._modifier_options = modifier_options
        self._key_options = {self._key_display(key): key for key in KEY_CHOICES}
        self._modifier_var = tk.StringVar(value=current_mods)
        self._key_var = tk.StringVar(value=self._key_display(current.key))

        row = tk.Frame(parent, bg=self._BACKGROUND)
        row.pack(fill="x", pady=4)
        tk.Label(row, text="Toggle dictation", bg=self._BACKGROUND, fg=self._TEXT, font=("Trebuchet MS", 9)).pack(side="left")
        tk.Button(
            row,
            text="Apply",
            command=self._apply_shortcut,
            bg=self._ACCENT,
            fg="#1b160b",
            activebackground="#e2bc66",
            activeforeground="#1b160b",
            bd=0,
            padx=12,
            pady=4,
            font=("Trebuchet MS", 8, "bold"),
        ).pack(side="right", padx=(8, 0))
        for variable, options, width in (
            (self._key_var, self._key_options, 6),
            (self._modifier_var, self._modifier_options, 16),
        ):
            menu = tk.OptionMenu(row, variable, *options)
            menu.configure(
                width=width,
                bg=self._PANEL,
                fg=self._TEXT,
                activebackground=self._PANEL_ACTIVE,
                activeforeground=self._TEXT,
                highlightthickness=0,
                bd=0,
                font=("Courier New", 8),
            )
            menu["menu"].configure(bg=self._PANEL, fg=self._TEXT, activebackground=self._PANEL_ACTIVE)
            menu.pack(side="right", padx=(4, 0))
            if variable is self._key_var:
                tk.Label(row, text="+", bg=self._BACKGROUND, fg=self._MUTED, font=("Courier New", 8)).pack(side="right", padx=(4, 0))
        self._shortcut_status = tk.Label(
            parent,
            text=self._shortcut_summary(),
            bg=self._BACKGROUND,
            fg=self._MUTED,
            justify="left",
            wraplength=540,
            font=("Trebuchet MS", 8),
        )
        self._shortcut_status.pack(anchor="w")

    def _shortcut_summary(self) -> str:
        return (
            f"Press {hotkey_label(self._settings.snapshot().hotkey)} once to start and again to stop. "
            "Esc cancels while recording."
        )

    def _apply_shortcut(self) -> None:
        modifiers = self._modifier_options[self._modifier_var.get()]
        key = self._key_options[self._key_var.get()]
        spec = "+".join((*modifiers, key))
        error = self._hotkey_changer(spec)
        if error:
            self._shortcut_status.configure(text=error, fg=theme_for(AppState.ERROR).accent)
            return
        self._shortcut_status.configure(text=self._shortcut_summary(), fg=self._MUTED)
        self._render_keycaps()
        self._on_settings_changed()

    def _hold_shortcut_row(self, parent: tk.Widget) -> None:
        current = parse_hold_hotkey(self._settings.snapshot().hold_hotkey)
        modifier_options = dict(MODIFIER_CHOICES)
        current_mods = next(
            (label for label, mods in modifier_options.items() if mods == current.modifiers),
            None,
        )
        if current_mods is None:
            current_mods = " + ".join(m.title() for m in current.modifiers)
            modifier_options[current_mods] = current.modifiers
        self._hold_modifier_options = modifier_options
        self._hold_key_options: dict[str, str | None] = {
            "Modifiers only": None,
            **{self._key_display(key): key for key in KEY_CHOICES},
        }
        self._hold_modifier_var = tk.StringVar(value=current_mods)
        self._hold_key_var = tk.StringVar(
            value="Modifiers only" if current.key is None else self._key_display(current.key)
        )

        row = tk.Frame(parent, bg=self._BACKGROUND)
        row.pack(fill="x", pady=(10, 4))
        tk.Label(
            row,
            text="Hold to dictate",
            bg=self._BACKGROUND,
            fg=self._TEXT,
            font=("Trebuchet MS", 9),
        ).pack(side="left")
        tk.Button(
            row,
            text="Apply",
            command=self._apply_hold_shortcut,
            bg=self._ACCENT,
            fg="#1b160b",
            activebackground="#e2bc66",
            activeforeground="#1b160b",
            bd=0,
            padx=12,
            pady=4,
            font=("Trebuchet MS", 8, "bold"),
        ).pack(side="right", padx=(8, 0))
        for variable, options, width in (
            (self._hold_key_var, self._hold_key_options, 14),
            (self._hold_modifier_var, self._hold_modifier_options, 16),
        ):
            menu = tk.OptionMenu(row, variable, *options)
            menu.configure(
                width=width,
                bg=self._PANEL,
                fg=self._TEXT,
                activebackground=self._PANEL_ACTIVE,
                activeforeground=self._TEXT,
                highlightthickness=0,
                bd=0,
                font=("Courier New", 8),
            )
            menu["menu"].configure(
                bg=self._PANEL,
                fg=self._TEXT,
                activebackground=self._PANEL_ACTIVE,
            )
            menu.pack(side="right", padx=(4, 0))
        self._hold_shortcut_status = tk.Label(
            parent,
            text=self._hold_shortcut_summary(),
            bg=self._BACKGROUND,
            fg=self._MUTED,
            justify="left",
            wraplength=540,
            font=("Trebuchet MS", 8),
        )
        self._hold_shortcut_status.pack(anchor="w")

    def _hold_shortcut_summary(self) -> str:
        return (
            f"Hold {hold_hotkey_label(self._settings.snapshot().hold_hotkey)} to record; "
            "release any held key to stop and transcribe."
        )

    def _apply_hold_shortcut(self) -> None:
        modifiers = self._hold_modifier_options[self._hold_modifier_var.get()]
        key = self._hold_key_options[self._hold_key_var.get()]
        spec = "+".join((*modifiers, *((key,) if key else ())))
        error = self._hold_hotkey_changer(spec)
        if error:
            self._hold_shortcut_status.configure(
                text=error,
                fg=theme_for(AppState.ERROR).accent,
            )
            return
        self._hold_shortcut_status.configure(
            text=self._hold_shortcut_summary(),
            fg=self._MUTED,
        )
        self._render_keycaps()
        self._on_settings_changed()

    def _section_label(self, parent: tk.Widget, text: str, top: int = 0) -> None:
        tk.Label(parent, text=text, bg=self._BACKGROUND, fg=self._ACCENT, font=("Courier New", 7, "bold")).pack(anchor="w", pady=(top, 5))

    def _check_row(
        self,
        parent: tk.Widget,
        title: str,
        note: str,
        variable: tk.BooleanVar,
        command: Callable[[], None],
        enabled: bool = True,
    ) -> None:
        row = tk.Frame(parent, bg=self._BACKGROUND)
        row.pack(fill="x", pady=4)
        copy = tk.Frame(row, bg=self._BACKGROUND)
        copy.pack(side="left", fill="x", expand=True)
        tk.Label(copy, text=title, bg=self._BACKGROUND, fg=self._TEXT, font=("Trebuchet MS", 9)).pack(anchor="w")
        tk.Label(
            copy,
            text=note,
            bg=self._BACKGROUND,
            fg=self._MUTED,
            justify="left",
            wraplength=390,
            font=("Trebuchet MS", 8),
        ).pack(anchor="w", pady=(2, 0))
        tk.Checkbutton(
            row,
            variable=variable,
            command=command,
            bg=self._BACKGROUND,
            activebackground=self._BACKGROUND,
            selectcolor=self._PANEL_ACTIVE,
            fg=self._TEXT,
            activeforeground=self._TEXT,
            bd=0,
            highlightthickness=0,
            state="normal" if enabled else "disabled",
        ).pack(side="right", padx=(12, 0))

    def _option_row(
        self,
        parent: tk.Widget,
        title: str,
        variable: tk.StringVar,
        options: dict[str, str],
        command: Callable[[], None],
        width: int = 14,
    ) -> None:
        row = tk.Frame(parent, bg=self._BACKGROUND)
        row.pack(fill="x", pady=5)
        tk.Label(row, text=title, bg=self._BACKGROUND, fg=self._TEXT, font=("Trebuchet MS", 9)).pack(side="left")
        reverse = {value: label for label, value in options.items()}
        display = tk.StringVar(value=reverse.get(variable.get(), next(iter(options))))

        def choose(label: str) -> None:
            variable.set(options[label])
            command()

        menu = tk.OptionMenu(row, display, *options, command=choose)
        menu.configure(
            width=width,
            bg=self._PANEL,
            fg=self._TEXT,
            activebackground=self._PANEL_ACTIVE,
            activeforeground=self._TEXT,
            highlightthickness=0,
            bd=0,
            font=("Courier New", 8),
        )
        menu["menu"].configure(bg=self._PANEL, fg=self._TEXT, activebackground=self._PANEL_ACTIVE)
        menu.pack(side="right")

    def _sound_row(self, parent: tk.Widget, title: str, setting_name: str) -> None:
        row = tk.Frame(parent, bg=self._BACKGROUND)
        row.pack(fill="x", pady=3)
        tk.Label(row, text=title, bg=self._BACKGROUND, fg=self._TEXT, font=("Trebuchet MS", 9)).pack(side="left")
        tk.Button(
            row,
            text="Preview",
            command=lambda: self._sounds.play_file(getattr(self._settings.snapshot(), setting_name)),
            bg=self._PANEL,
            fg=self._TEXT,
            activebackground=self._PANEL_ACTIVE,
            activeforeground=self._TEXT,
            bd=0,
            padx=10,
            pady=5,
            font=("Courier New", 8),
        ).pack(side="right", padx=(6, 0))
        tk.Button(
            row,
            text="Choose WAV…",
            command=lambda: self._choose_sound(setting_name),
            bg=self._PANEL,
            fg=self._TEXT,
            activebackground=self._PANEL_ACTIVE,
            activeforeground=self._TEXT,
            bd=0,
            padx=10,
            pady=5,
            font=("Courier New", 8),
        ).pack(side="right")

    def _choose_sound(self, setting_name: str) -> None:
        selected = filedialog.askopenfilename(
            parent=self._root,
            title="Choose a WAV sound",
            filetypes=(("WAV audio", "*.wav"),),
        )
        if selected:
            self._settings.update(**{setting_name: str(Path(selected))})
            self._on_settings_changed()

    def _save_overlay_visibility(self) -> None:
        self._settings.update(show_overlay_always=self._overlay_var.get())
        self._on_settings_changed()

    def _save_startup(self) -> None:
        enabled = self._startup_var.get()
        try:
            self._startup_registration.set_enabled(enabled)
        except (OSError, RuntimeError):
            self._startup_var.set(self._startup_registration.is_enabled())
            self._startup_status.configure(
                text="Windows could not update this startup setting. Try again or check your account permissions.",
                fg=theme_for(AppState.ERROR).accent,
            )
            return
        self._startup_status.configure(
            text=(
                "Wordwright will start in compact mode the next time you sign in."
                if enabled
                else "Wordwright will no longer start automatically."
            ),
            fg=self._MUTED,
        )

    def _save_overlay_position(self) -> None:
        self._settings.update(overlay_position=self._position_var.get())
        self._on_settings_changed()

    def _save_sounds_enabled(self) -> None:
        self._settings.update(sounds_enabled=self._sounds_var.get())
        self._on_settings_changed()

    def show_page(self, name: str) -> None:
        if name not in self._pages:
            name = "dictate"
        self._active_page = name
        self._pages[name].tkraise()
        if name == "memory":
            self._refresh_memory()
        for key, button in self._nav_buttons.items():
            active = key == name
            button.configure(
                bg=self._PANEL_ACTIVE if active else self._SIDEBAR,
                fg=self._TEXT if active else self._MUTED,
            )

    def set_model_label(self, label: str) -> None:
        self._model_card.configure(text=f"{label} · local")
        self._model_note.configure(text=self._model_explainer())

    def update_state(self, state: str) -> None:
        self._state = state
        theme = theme_for(state)
        self._status_label.configure(text=theme.launcher_copy, fg=theme.accent)
        self._status_orb.itemconfigure(self._orb_id, fill=theme.accent)
        if state == AppState.RECORDING.value:
            self._record_button.configure(text="■  Stop and transcribe", bg="#9e3c35", fg="#fff4ea", state="normal")
        elif state == AppState.IDLE.value:
            self._record_button.configure(text="●  Start dictation", bg=self._ACCENT, fg="#1b160b", state="normal")
        else:
            label = "Transcribing…" if state == AppState.TRANSCRIBING.value else "Please wait"
            self._record_button.configure(text=label, bg="#313534", fg="#88887f", state="disabled")

    def is_visible(self) -> bool:
        try:
            return self._root.state() not in {"withdrawn", "iconic"}
        except tk.TclError:
            return False

    def show(self) -> None:
        self._root.deiconify()
        self._root.lift()
        self._root.focus_force()

    def hide(self) -> None:
        self._root.withdraw()
