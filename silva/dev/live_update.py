"""Live feature updates while Silva is running."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from functools import wraps

from silva.config import load_config, save_config
from silva.dev.paths import (
    APPLIED_UPDATE_FILE,
    PENDING_UPDATE_FILE,
    PROGRESS_FILE,
    RELOAD_FLAG_FILE,
    ensure_dev_dir,
)
from silva.dev.speech_training import load_speech_training

_UPDATE_LOCK = threading.RLock()


def _update_locked(func):
    @wraps(func)
    def wrapped(*args, **kwargs):
        with _UPDATE_LOCK:
            return func(*args, **kwargs)

    return wrapped


# While apply_code_to_running_assistant() runs, the inner apply stops at 96%
# and the outer flow writes the real 100% when everything is finished.
_HOLD_DONE = {"on": False}
_RELOAD_RANGE = {"lo": 0, "hi": 0}


def _final_held() -> bool:
    # kept on sys (not in this module) because the update reloads this very file midway
    return bool(getattr(__import__("sys"), "_silva_update_hold_final", False))


def hold_final(on: bool) -> None:
    """While on, the bar stops at 98% ("Checking that everything works"): the voice update
    runs its after-update checks first and then calls finish_progress for the real 100%."""
    setattr(__import__("sys"), "_silva_update_hold_final", bool(on))


def finish_progress(*, error: str = "") -> None:
    hold_final(False)
    _write_progress("Update failed" if error else "Update finished", 100, done=True, error=error)


def _write_progress(step: str, percent: int, *, done: bool = False, error: str = "") -> None:
    ensure_dev_dir()
    if _HOLD_DONE["on"] and done and not error:
        done, percent, step = False, min(int(percent), 96), "Finishing up"
    if _final_held() and done and not error:
        done, percent, step = False, min(int(percent), 98), "Checking that everything works"
    PROGRESS_FILE.write_text(
        json.dumps(
            {
                "step": step,
                "percent": max(0, min(100, int(percent))),
                "done": done,
                "error": error,
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    try:
        from silva.console_typing import mark_update_progress

        mark_update_progress(done)  # Silva stays quiet while the bar is up
    except Exception:
        pass
    if not done:
        try:
            from silva.gui.update_progress_popup import ensure_popup

            ensure_popup()  # shows the progress bar window (once per update)
        except Exception:
            pass


def read_progress() -> dict:
    if not PROGRESS_FILE.exists():
        return {"percent": 0, "step": "Idle", "done": True, "error": ""}
    try:
        data = json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"percent": 0, "step": "Idle", "done": True}
    except (json.JSONDecodeError, OSError):
        return {"percent": 0, "step": "Idle", "done": True}


_SKIP_RELOAD = frozenset(
    {
        "silva.assistant",
        "silva.tts",
        "silva.stt",
        "silva.__main__",
        "silva.dev.live_update",
        "silva.logger",
        "silva.com_guard",
        "silva.interrupt_listen",
        "silva.lights.stay_on",
        "silva.gui.display_host",
        "silva.gui.background_mode",
        "silva.gui.profile_panel",
        "silva.interrupt_monitor",
        "silva.background_runner",
        "silva.live_mic",
        "silva.screen_link",
    }
)

_FRESH_GUI_MODULES: dict[str, object] = {}


def skip_live_reload(name: str) -> bool:
    """Tk GUI modules must not importlib.reload — that GCs widgets off the Tcl thread."""
    if name in _SKIP_RELOAD:
        return True
    if name == "silva.gui" or name.startswith("silva.gui."):
        return True
    return False


def module_name_from_rel(rel: str) -> str:
    posix = rel.replace("\\", "/").removesuffix(".py")
    if posix.endswith("/__init__"):
        posix = posix[: -len("/__init__")]
    return "silva." + posix.replace("/", ".")


def _restore_module_snapshot(module, snapshot: dict) -> None:
    """Put a reloaded module back the way it was if reload raised."""
    current = module.__dict__
    for key in list(current):
        if key not in snapshot:
            current.pop(key, None)
    for key, value in snapshot.items():
        current[key] = value


def _reload_one(name: str) -> tuple[bool, str]:
    import importlib
    import sys

    snapshot: dict = {}
    try:
        if name not in sys.modules:
            importlib.import_module(name)
        module = sys.modules[name]
        snapshot = dict(module.__dict__)
        importlib.reload(module)
        return True, ""
    except Exception as exc:
        if type(exc).__name__ == "TclError" or "tcl" in str(exc).lower():
            return False, f"{name}: Tcl error ({exc})"
        # A half-reloaded module is worse than the old code: put the
        # module back the way it was so the assistant keeps running.
        try:
            module = sys.modules.get(name)
            if module is not None and snapshot:
                _restore_module_snapshot(module, snapshot)
        except Exception:
            pass
        return False, f"{name}: {exc}"


def _module_reload_sort_key(name: str) -> tuple[int, int, int, str]:
    if name == "silva.dev.paths":
        return (0, 0, 0, name)
    if name == "silva.users.tiers":
        return (1, 0, 0, name)
    return (2, name.count("."), 0 if name.endswith("_phrases") else 1, name)


def _reload_module_names(names: list[str]) -> list[str]:
    from silva.logger import log_info

    reloaded: list[str] = []
    failures: list[str] = []
    failure_seen: set[str] = set()
    unique: list[str] = []
    skipped_gui: list[str] = []
    seen: set[str] = set()
    for name in names:
        if name in seen:
            continue
        seen.add(name)
        if skip_live_reload(name):
            if name == "silva.gui" or name.startswith("silva.gui."):
                skipped_gui.append(name)
            continue
        unique.append(name)
    # Parents first; phrase matchers before handlers so live imports do not fail mid-reload.
    unique.sort(key=_module_reload_sort_key)
    pending = list(unique)
    total = max(1, len(pending))
    done_count = 0
    for _pass in range(2):
        leftover: list[str] = []
        for name in pending:
            if _RELOAD_RANGE["hi"] > _RELOAD_RANGE["lo"]:
                lo, hi = _RELOAD_RANGE["lo"], _RELOAD_RANGE["hi"]
                short = name.rsplit(".", 1)[-1].replace("_", " ")
                _write_progress(f"Loading {short}", lo + (hi - lo) * done_count // total)
            done_count = min(total, done_count + 1)
            ok, failure = _reload_one(name)
            if ok:
                if name not in reloaded:
                    reloaded.append(name)
            else:
                leftover.append(name)
                if failure not in failure_seen:
                    failure_seen.add(failure)
                    failures.append(failure)
        pending = leftover
        if not pending:
            break
    if skipped_gui:
        log_info(
            "Live update left GUI windows alone to avoid a Tcl crash: "
            + ", ".join(skipped_gui[:12])
        )
    if reloaded:
        log_info("Live-reloaded: " + ", ".join(reloaded[:24]))
    if failures:
        from silva.logger import log_error

        log_error(
            "Live reload could not load " + " | ".join(failures[:12]),
            console=False,
        )
    return reloaded


def _gui_file_path(name: str):
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    rel = name.split(".", 1)[1].replace(".", "/") + ".py"
    return root / rel


def load_gui_module_from_disk(name: str):
    """Read a GUI module from disk without replacing the live Tk classes.

    Call this only from the Tk thread, when a window is actually opening.
    """
    import importlib.util
    import sys

    path = _gui_file_path(name)
    if not path.is_file():
        return sys.modules.get(name)
    mtime = path.stat().st_mtime
    cached = _FRESH_GUI_MODULES.get(name)
    if cached is not None and getattr(cached, "_silva_gui_mtime", None) == mtime:
        return cached
    alias = f"{name}__fresh"
    spec = importlib.util.spec_from_file_location(alias, path)
    if spec is None or spec.loader is None:
        return sys.modules.get(name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[alias] = module
    spec.loader.exec_module(module)
    module._silva_gui_mtime = mtime
    _FRESH_GUI_MODULES[name] = module
    return module


def reload_changed_modules(rels: list[str]) -> list[str]:
    """Hot-load code edits into the running process. Core runtime modules (assistant, hearing,
    voice...) can't be reloaded the normal way, so they get a hot swap instead: new code goes
    into the running functions and nothing they hold is lost. No restart needed."""
    names = [module_name_from_rel(rel) for rel in rels]
    reloaded = _reload_module_names(names)
    try:
        import importlib

        hot_swap = importlib.import_module("silva.dev.hot_swap")
        importlib.reload(hot_swap)
        swapped, waiting = hot_swap.swap_changed(names)
        hot_swap.refresh_live_objects()
        from silva.logger import log_info

        if swapped:
            log_info("Hot-swapped into the running Silva (no restart): " + ", ".join(swapped))
        if waiting:
            log_info("These parts couldn't be swapped live and wait for the next restart: " + ", ".join(waiting[:12]))
        reloaded += [name for name in swapped if name not in reloaded]
    except Exception as exc:
        from silva.logger import log_error

        log_error("Hot swap of core files skipped", exc=exc, console=False)
    try:  # small separate programs (graph windows, home hub, subtitles, light sync, watchdog)
        import importlib

        helpers = importlib.import_module("silva.dev.helper_restart")
        importlib.reload(helpers)
        import threading

        threading.Thread(target=helpers.restart_changed_helpers, args=(list(rels),), name="silva-helper-restart",
                         daemon=True).start()
    except Exception:
        pass
    return reloaded


def reload_loaded_silva_modules() -> list[str]:
    """Reload every already-imported Silva module except the live runtime cores."""
    import sys

    names = [name for name in list(sys.modules) if name == "silva" or name.startswith("silva.")]
    return _reload_module_names(names)


@_update_locked
def queue_live_update(
    *,
    features: list[str] | None = None,
    changelog: list[str] | None = None,
) -> None:
    ensure_dev_dir()
    payload = {
        "requested_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "speech_training": load_speech_training(),
        "universal_features": features or load_config().get("universal_features", []),
        "changelog": [str(item) for item in (changelog or [])],
    }
    PENDING_UPDATE_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    RELOAD_FLAG_FILE.write_text(str(time.time()), encoding="utf-8")
    _write_progress("Update queued", 10, done=False)


@_update_locked
def apply_pending_update() -> tuple[bool, str]:
    """Called from the running assistant to apply a queued update."""
    ensure_dev_dir()
    if not PENDING_UPDATE_FILE.exists():
        _write_progress("Nothing to update", 100, done=True)
        return False, "No pending update."

    try:
        pending = json.loads(PENDING_UPDATE_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        _write_progress("Failed", 100, done=True, error=str(exc))
        return False, str(exc)

    changelog = [
        str(item).strip()
        for item in (pending.get("changelog") or [])
        if str(item).strip()
    ]

    try:
        _write_progress("Loading settings", 15, done=False)
        config = load_config()

        _write_progress("Applying speech training", 22, done=False)
        training = pending.get("speech_training")
        if isinstance(training, dict):
            from silva.dev.paths import SPEECH_TRAINING_FILE

            SPEECH_TRAINING_FILE.write_text(json.dumps(training, indent=2), encoding="utf-8")

        _write_progress("Updating features", 28, done=False)
        features = pending.get("universal_features")
        if isinstance(features, list) and features:
            config["universal_features"] = features
            save_config(config)

        _write_progress("Finding the changed code", 32, done=False)
        from silva.dev.update_scanner import (
            code_file_hashes,
            compute_code_fingerprint,
            diff_code_files,
            load_bundled_manifest,
        )

        previous_files = {}
        if APPLIED_UPDATE_FILE.exists():
            try:
                previous = json.loads(APPLIED_UPDATE_FILE.read_text(encoding="utf-8"))
                if isinstance(previous.get("files"), dict):
                    previous_files = previous["files"]
            except (OSError, json.JSONDecodeError):
                previous_files = {}
        diff = diff_code_files(previous_files)
        to_reload = list(diff["added"]) + list(diff["modified"])
        if to_reload:
            _write_progress("Checking the new code (Ultron protocol)", 33, done=False)
            try:  # a changed file that doesn't load is put back from her last save before it goes in
                from silva import ultron

                to_reload = ultron.guard_update(to_reload)
            except Exception:
                pass
        import sys

        reloaded: list[str] = []
        _write_progress("Loading the new code", 35, done=False)
        _RELOAD_RANGE.update(lo=35, hi=75)
        try:
            if to_reload:
                reloaded = reload_changed_modules(to_reload)
            elif "silva.assistant" in sys.modules:
                reloaded = reload_loaded_silva_modules()
        except Exception as exc:
            from silva.logger import log_error

            log_error("Live reload did not finish; code is still saved on disk", exc=exc)
            reloaded = []
        finally:
            _RELOAD_RANGE.update(lo=0, hi=0)
        _write_progress("Connecting the new code", 78, done=False)
        try:
            from silva.dev.runtime_hooks import safe_install_runtime_hooks

            # Hooks force-reload command modules so skip-reload cores pick them up.
            safe_install_runtime_hooks(force=True)
        except Exception as exc:
            from silva.logger import log_error

            log_error("Live runtime hooks did not install after update", exc=exc)
        _write_progress("Refreshing Silva's memory", 86, done=False)
        try:
            from silva.cache.refresh import refresh_all_caches

            refresh_all_caches(force=True)
        except Exception:
            pass

        _write_progress("Saving the update record", 92, done=False)
        bundled = load_bundled_manifest()
        try:
            from silva.dev.auto_update import remember_code_story

            if to_reload:
                remember_code_story(
                    files=to_reload,
                    version=str(bundled.get("version") or ""),
                    changelog=changelog,
                )
        except Exception:
            pass
        try:
            from silva.dev.whats_new_script import record_apply_delta

            if to_reload:
                record_apply_delta(
                    files=to_reload,
                    version=str(bundled.get("version") or ""),
                    changelog=changelog,
                )
        except Exception:
            pass
        try:
            hashes = code_file_hashes()
        except Exception:
            hashes = {}
        # Only stamp files whose modules actually reloaded; a file whose
        # reload failed must stay in the applied-file list so the next
        # update sees it again instead of skipping it forever.
        applied_files = dict(hashes)
        for rel in to_reload:
            module_name = module_name_from_rel(rel)
            if module_name not in reloaded:
                applied_files.pop(rel, None)
        APPLIED_UPDATE_FILE.write_text(
            json.dumps(
                {
                    "applied_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "features": features,
                    "fingerprint": bundled.get("fingerprint") or compute_code_fingerprint(),
                    "files": applied_files,
                    "speech_training": training if isinstance(training, dict) else load_speech_training(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        PENDING_UPDATE_FILE.unlink(missing_ok=True)
        RELOAD_FLAG_FILE.unlink(missing_ok=True)
        _write_progress("Update complete", 100, done=True)
        detail = "The update applied while Silva kept running."
        if reloaded:
            detail += f" Reloaded {len(reloaded)} module(s)."
        from silva.logger import log_info

        log_info(detail)
        try:
            from silva.commands.recipe_audit import note_recipe_audit

            note_recipe_audit()
        except Exception:
            pass
        return True, detail
    except Exception as exc:
        _write_progress("Update failed", 100, done=True, error=str(exc))
        return False, str(exc)


@_update_locked
def apply_code_to_running_assistant() -> tuple[bool, str]:
    """Queue and apply folder code into this process, then stamp it as live."""
    from silva.dev.panel_update import scan_panel_changes
    from silva.dev.update_scanner import (
        load_bundled_manifest,
        mark_update_applied,
        publish_update_manifest,
    )
    from silva.config import load_config

    _write_progress("Looking for changed files", 2, done=False)
    scan = scan_panel_changes()
    _write_progress("Writing the list of changes", 6, done=False)
    features = list(load_config().get("universal_features", []))
    changelog: list[str] = []
    if scan.has_changes:
        from silva.dev.auto_update import changelog_for_scan

        manifest = publish_update_manifest(
            features=features,
            changelog=changelog_for_scan(scan),
        )
        changelog = [str(item) for item in (manifest.get("changelog") or [])]
    elif load_bundled_manifest().get("changelog"):
        changelog = [str(item) for item in (load_bundled_manifest().get("changelog") or [])]
    queue_live_update(features=features, changelog=changelog)
    _HOLD_DONE["on"] = True
    try:
        ok, message = apply_pending_update()
    finally:
        _HOLD_DONE["on"] = False
    if not ok:
        _write_progress("Update stopped", 100, done=True, error=message)
    if ok:
        _write_progress("Turning on the new features", 97, done=False)
        try:
            mark_update_applied()
        except Exception as exc:
            from silva.logger import log_error

            log_error("Could not stamp the applied update", exc=exc)
        try:
            from silva.conversation.conversation_speech import mark_self_start_quiet_period

            mark_self_start_quiet_period()
        except Exception:
            pass
        try:
            from silva.dev.runtime_hooks import safe_install_runtime_hooks

            safe_install_runtime_hooks(force=True)
        except Exception as exc:
            from silva.logger import log_error

            log_error("Live runtime hooks did not install after apply", exc=exc)
        extra = " New features and patches are active in this session."
        if not message.endswith("."):
            message += "."
        message += extra
        _write_progress("Update complete", 100, done=True)
    return ok, message


def reload_flag_pending(last_applied: float) -> bool:
    if not RELOAD_FLAG_FILE.exists():
        return False
    try:
        value = float(RELOAD_FLAG_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        value = RELOAD_FLAG_FILE.stat().st_mtime
    return value > last_applied
