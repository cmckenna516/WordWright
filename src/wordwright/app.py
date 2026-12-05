from __future__ import annotations

import logging
from typing import Callable

from .audio import AudioRecorder, resolve_microphone
from .config import AppConfig
from .controller import AppController
from .hardware import HardwareProfile, ModelPlan, detect_hardware, resolve
from .hotkeys import (
    create_hotkeys,
    hold_hotkey_label,
    hotkey_label,
    parse_hold_hotkey,
    parse_hotkey,
)
from .memory import TranscriptMemory
from .state import AppState
from .output import TextInserter
from .settings import SettingsStore
from .status import TrayStatus
from .transcription import LocalTranscriber

LOGGER = logging.getLogger(__name__)


def plan_from_config(config: AppConfig, choice: str, profile: HardwareProfile) -> ModelPlan:
    """Command-line overrides win; otherwise use the Settings choice."""

    if config.model is None:
        return resolve(choice, profile)
    device = config.device or ("cuda" if profile.cuda_ready else "cpu")
    compute_type = config.compute_type or ("float16" if device == "cuda" else "int8")
    fallback = ModelPlan(config.model, "cpu", "int8", "CPU fallback")
    return ModelPlan(
        config.model, device, compute_type, "Command-line override",
        fallback=fallback if device == "cuda" else None,
    )


def _fallback(plan: ModelPlan) -> tuple[str, str, int] | None:
    if plan.fallback is None:
        return None
    return plan.fallback.model, plan.fallback.compute_type, plan.fallback.beam_size


def build_app(
    config: AppConfig,
    settings: SettingsStore | None = None,
    profile: HardwareProfile | None = None,
    start_minimized: bool = False,
    show_requested: Callable[[], bool] | None = None,
) -> tuple[AppController, TrayStatus]:
    settings = settings or SettingsStore()
    profile = profile or detect_hardware()
    plan = plan_from_config(config, settings.snapshot().model_choice, profile)
    LOGGER.info("Speech model: %s (%s)", plan.label, plan.reason)

    status = TrayStatus(
        settings,
        start_minimized=start_minimized,
        show_requested=show_requested,
    )
    recorder = AudioRecorder(
        sample_rate=config.sample_rate,
        device=config.microphone,
        device_provider=(
            None
            if config.microphone is not None
            else lambda: resolve_microphone(settings.snapshot().microphone_device)
        ),
    )
    transcriber = LocalTranscriber(
        model_name=plan.model,
        device=plan.device,
        compute_type=plan.compute_type,
        download_root=config.model_directory,
        vocabulary_provider=lambda: settings.snapshot().vocabulary,
        cpu_fallback=_fallback(plan),
        cpu_threads=profile.cpu_threads,
        beam_size=plan.beam_size,
    )

    inserter = TextInserter(typing_delay_seconds=config.typing_delay_seconds)
    memory = TranscriptMemory()

    def save_transcript(
        text: str, audio_seconds: float, processing_seconds: float
    ) -> object | None:
        destination = settings.snapshot().memory_folder
        if destination is None:
            return None
        return memory.save(
            destination,
            text,
            audio_seconds,
            processing_seconds,
            model=transcriber.active_label,
        )

    controller = AppController(
        config=config,
        recorder=recorder,
        transcriber=transcriber,
        inserter=inserter,
        status=status,
        hotkey_label=lambda: (
            f"{hotkey_label(settings.snapshot().hotkey)} to toggle, or hold "
            f"{hold_hotkey_label(settings.snapshot().hold_hotkey)}"
        ),
        save_transcript=save_transcript,
    )
    hotkey = create_hotkeys(
        toggle_spec=settings.snapshot().hotkey,
        hold_spec=settings.snapshot().hold_hotkey,
        on_toggle=controller.handle_hotkey,
        on_hold_start=controller.handle_hold_start,
        on_hold_stop=controller.handle_hold_stop,
        on_cancel=controller.cancel_recording,
    )
    controller.attach_hotkey(hotkey)

    def change_hotkey(spec: str) -> str | None:
        """Apply a new shortcut from Settings. Returns an error message or None."""

        try:
            new = parse_hotkey(spec)
        except ValueError as exc:
            return str(exc)
        if controller.state in {AppState.RECORDING, AppState.TRANSCRIBING}:
            return "Finish the current dictation before changing the shortcut."
        error = hotkey.set_hotkey(new.spec)
        if error:
            return error
        settings.update(hotkey=new.spec)
        return None

    def change_hold_hotkey(spec: str) -> str | None:
        """Apply a new press-and-hold shortcut from Settings."""

        try:
            new = parse_hold_hotkey(spec)
        except ValueError as exc:
            return str(exc)
        if controller.state in {AppState.RECORDING, AppState.TRANSCRIBING}:
            return "Finish the current dictation before changing the shortcut."
        error = hotkey.set_hold_hotkey(new.spec)
        if error:
            return error
        settings.update(hold_hotkey=new.spec)
        return None

    def apply_model_setting() -> None:
        new_plan = resolve(settings.snapshot().model_choice, profile)
        LOGGER.info("Switching speech model: %s (%s)", new_plan.label, new_plan.reason)
        controller.reload_model(
            lambda: transcriber.configure(
                new_plan.model,
                new_plan.device,
                new_plan.compute_type,
                _fallback(new_plan),
                new_plan.beam_size,
            )
        )

    status.set_quit_callback(controller.shutdown)
    status.set_toggle_callback(controller.handle_hotkey)
    status.set_model_change_callback(apply_model_setting)
    status.set_hotkey_changer(change_hotkey)
    status.set_hold_hotkey_changer(change_hold_hotkey)
    status.set_model_explainer(
        lambda: _describe_choice(settings.snapshot().model_choice, profile)
    )
    return controller, status


def _describe_choice(choice: str, profile: HardwareProfile) -> str:
    plan = resolve(choice, profile)
    note = f"This PC: {profile.describe()}. Uses {plan.label} — {plan.reason}."
    if plan.model.startswith("parakeet"):
        note += " Parakeet does not use the word list above."
    return note
