"""Load new code into Silva's core files WITHOUT restarting her.

Some files can't be reloaded the normal way (assistant, hearing, voice, logger, background
runner...): reloading re-runs the whole file, which throws away what it's holding while
running (the open microphone, the active voice, the assistant object itself).

Instead, this swaps the new code into the existing functions and methods ("hot swap"):
  - every function and method that changed gets the new code, in place. Anything that already
    points at it (the running assistant, a saved callback, another file's import) uses the
    new code on its very next call.
  - new functions, classes and methods are added.
  - what the file is holding (open microphone, current state, counters) is kept as it is.
  - plain settings written in CAPITALS are updated; running state (names like _ACTIVE_STT,
    _LAST_CONFIDENCE) is kept.
A loop that is in the middle of running keeps its old code until it comes round to call a
function again. Anything that can't be swapped safely is listed, and only that part waits for
a restart.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

_FUNC_ATTRS = ("__code__", "__defaults__", "__kwdefaults__", "__doc__", "__annotations__")


def _rebuild(function: types.FunctionType, module_globals: dict) -> types.FunctionType:
    """The same function, but living in the running file (so it shares its state)."""
    fresh = types.FunctionType(function.__code__, module_globals, function.__name__, function.__defaults__,
                               function.__closure__)
    fresh.__kwdefaults__ = function.__kwdefaults__
    fresh.__doc__ = function.__doc__
    fresh.__qualname__ = function.__qualname__
    fresh.__module__ = module_globals.get("__name__", function.__module__)
    try:
        fresh.__annotations__ = dict(function.__annotations__)
    except Exception:
        pass
    return fresh


def _swap_function(old: types.FunctionType, new: types.FunctionType) -> bool:
    """Put the new code into the old function object. False when it can't be done safely."""
    inner_old, inner_new = getattr(old, "__wrapped__", None), getattr(new, "__wrapped__", None)
    if isinstance(inner_old, types.FunctionType) and isinstance(inner_new, types.FunctionType):
        # decorated: the wrapper keeps pointing at its own inside function, so swap the inside too
        if not _swap_function(inner_old, inner_new):
            return False
        if old.__code__.co_freevars != new.__code__.co_freevars:
            return True  # the inside is new; the wrapper stays as it was
        wrapped_keep = old.__wrapped__
        for attr in _FUNC_ATTRS:
            setattr(old, attr, getattr(new, attr))
        old.__wrapped__ = wrapped_keep
        return True
    if old.__code__.co_freevars != new.__code__.co_freevars:
        return False  # different closures (e.g. a method started or stopped using super())
    try:
        for attr in _FUNC_ATTRS:
            setattr(old, attr, getattr(new, attr))
        return True
    except (TypeError, ValueError):
        return False


def _differs(old: types.FunctionType, new: types.FunctionType) -> bool:
    if old.__code__ != new.__code__ or old.__defaults__ != new.__defaults__:
        return True
    inner_old, inner_new = getattr(old, "__wrapped__", None), getattr(new, "__wrapped__", None)
    if isinstance(inner_old, types.FunctionType) and isinstance(inner_new, types.FunctionType):
        return _differs(inner_old, inner_new)
    return False


def _unwrap(value):
    if isinstance(value, (staticmethod, classmethod)):
        return value.__func__
    if isinstance(value, property):
        return value.fget
    return value


def _swap_class(old_cls: type, new_cls: type, module_globals: dict, notes: list[str]) -> int:
    changed = 0
    for attr, new_value in new_cls.__dict__.items():
        if attr in {"__dict__", "__weakref__", "__module__", "__qualname__", "__doc__"}:
            continue
        old_value = old_cls.__dict__.get(attr)
        new_func, old_func = _unwrap(new_value), _unwrap(old_value)
        if isinstance(old_func, types.FunctionType) and old_func.__globals__ is not module_globals:
            # This method was replaced at runtime by a function from ANOTHER file (a runtime hook).
            # Never write this file's code into it: that function would end up calling itself
            # (the endless loop when typing "wake up"). The hooks re-attach themselves after updates.
            continue
        if isinstance(new_func, types.FunctionType):
            if isinstance(old_func, types.FunctionType) and type(new_value) is type(old_value) \
                    and not isinstance(new_value, property):
                if _differs(old_func, new_func):
                    if _swap_function(old_func, new_func):
                        changed += 1
                    else:
                        notes.append(f"{old_cls.__name__}.{attr}")
                continue
            # a new method (or a staticmethod/property that changed shape): attach a rebuilt copy
            rebuilt = _rebuild(new_func, module_globals)
            if isinstance(new_value, staticmethod):
                rebuilt = staticmethod(rebuilt)
            elif isinstance(new_value, classmethod):
                rebuilt = classmethod(rebuilt)
            elif isinstance(new_value, property):
                rebuilt = property(rebuilt, new_value.fset, new_value.fdel, new_value.__doc__)
            try:
                setattr(old_cls, attr, rebuilt)
                changed += 1
            except (AttributeError, TypeError):
                notes.append(f"{old_cls.__name__}.{attr}")
        elif attr.isupper() and isinstance(new_value, (int, float, str, bool, tuple, frozenset, type(None))):
            if old_cls.__dict__.get(attr) != new_value:
                setattr(old_cls, attr, new_value)
                changed += 1
    return changed


def _is_constant(name: str, value) -> bool:
    return name.isupper() and not name.startswith("_") and isinstance(
        value, (int, float, str, bool, tuple, frozenset, type(None)))


def swap_module(name: str) -> tuple[bool, int, list[str]]:
    """Swap the newest code from disk into a loaded module.
    Returns (worked, how many things changed, parts that need a restart)."""
    module = sys.modules.get(name)
    path = Path(getattr(module, "__file__", "") or "") if module else None
    if module is None or path is None or not path.is_file():
        return False, 0, []
    source = path.read_text(encoding="utf-8")
    code = compile(source, str(path), "exec")
    old_globals = module.__dict__
    scratch = dict(old_globals)  # the new code runs here, so it can't disturb the running file
    exec(code, scratch)  # noqa: S102  (Silva's own file on this PC)
    notes: list[str] = []
    changed = 0
    for attr, new_value in scratch.items():
        if attr.startswith("__") and attr.endswith("__"):
            continue
        old_value = old_globals.get(attr, None)
        if isinstance(new_value, types.FunctionType) and getattr(new_value, "__globals__", None) is scratch:
            if isinstance(old_value, types.FunctionType) and old_value.__globals__ is old_globals:
                if _differs(old_value, new_value):
                    if _swap_function(old_value, new_value):
                        changed += 1
                    else:
                        notes.append(attr)
            else:
                old_globals[attr] = _rebuild(new_value, old_globals)
                changed += 1
        elif isinstance(new_value, type) and new_value.__module__ == name and new_value is not old_value:
            if isinstance(old_value, type):
                changed += _swap_class(old_value, new_value, old_globals, notes)
            else:
                # a brand-new class: give its methods the running file's state
                for attr_name, value in list(new_value.__dict__.items()):
                    inner = _unwrap(value)
                    if isinstance(inner, types.FunctionType) and inner.__globals__ is scratch:
                        rebuilt = _rebuild(inner, old_globals)
                        if isinstance(value, staticmethod):
                            rebuilt = staticmethod(rebuilt)
                        elif isinstance(value, classmethod):
                            rebuilt = classmethod(rebuilt)
                        elif isinstance(value, property):
                            rebuilt = property(rebuilt, value.fset, value.fdel, value.__doc__)
                        setattr(new_value, attr_name, rebuilt)
                old_globals[attr] = new_value
                changed += 1
        elif attr not in old_globals:
            old_globals[attr] = new_value  # new import, helper object or setting
            changed += 1
        elif _is_constant(attr, new_value) and old_value != new_value:
            old_globals[attr] = new_value
            changed += 1
    return True, changed, notes


# Core files that normal reloading skips: these get the hot swap instead.
SWAP_INSTEAD = (
    "silva.assistant", "silva.stt", "silva.tts", "silva.logger", "silva.com_guard", "silva.interrupt_listen",
    "silva.lights.stay_on", "silva.interrupt_monitor", "silva.background_runner", "silva.dev.live_update",
    "silva.live_mic", "silva.screen_link",  # hold an open mic stream / the open screen: never reload, swap
)


def swap_changed(names: list[str]) -> tuple[list[str], list[str]]:
    """Hot-swap the core files. Every core file is checked on each update (unchanged functions
    are left alone), so a function that was ever swapped wrongly gets its own code back.
    Returns (swapped modules, parts that need a restart)."""
    swapped: list[str] = []
    waiting: list[str] = []
    for name in list(dict.fromkeys(list(names) + list(SWAP_INSTEAD))):
        if name not in SWAP_INSTEAD or name not in sys.modules:
            continue
        try:
            ok, _count, notes = swap_module(name)
        except Exception as exc:
            waiting.append(f"{name} ({type(exc).__name__}: {exc})")
            continue
        if ok:
            swapped.append(name)
            waiting.extend(f"{name}.{note}" for note in notes)
    return swapped, waiting


def refresh_live_objects() -> None:
    """Objects made from a class that a normal reload replaced: point them at the new class."""
    try:
        import silva.console_typing as typing_module

        for stream_name in ("stdout", "stderr"):
            stream = getattr(sys, stream_name, None)
            if stream is not None and type(stream).__name__ == "_GuardedStream" and type(stream) is not typing_module._GuardedStream:
                stream.__class__ = typing_module._GuardedStream
    except Exception:
        pass
