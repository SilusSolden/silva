"""Keep Windows audio objects from closing Silva during garbage collection.

Speaking runs a command check. That allocates, the collector frees an old
audio pointer, and Release access-violates. The destructor drops the Python
wrapper and does not call Release.
"""

from __future__ import annotations

_INSTALLED = False


def install_com_guard() -> None:
    global _INSTALLED
    if _INSTALLED:
        return
    try:
        from comtypes._post_coinit import unknwn
        from comtypes._post_coinit.unknwn import _compointer_base
    except Exception:
        return
    if getattr(_compointer_base, "_silva_guard", False):
        _INSTALLED = True
        return

    def _del(self, _debug=None):
        return

    _compointer_base.__del__ = _del
    _compointer_base._silva_guard = True
    meta = getattr(unknwn, "_cominterface_meta", None)
    if meta is not None:
        meta._com_shutting_down = True
    _INSTALLED = True
