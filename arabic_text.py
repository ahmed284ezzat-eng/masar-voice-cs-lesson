"""Arabic on screen.

Tk 8.6 does not join Arabic letters and does not lay them out right to left, so
plain Arabic in a label shows up as disconnected letters in the wrong order.
arabic-reshaper turns the letters into their joined forms and python-bidi puts
them in visual order, which Tk then draws correctly.

Both packages are small and pure Python, and they are in requirements.txt.
If they are missing, or you pass --no-shape-text, the text is shown as it is:
correct for a screen reader, sometimes ugly on screen.
"""

_state = {"enabled": True}
_cache = {}


def configure(enabled=True):
    _state["enabled"] = bool(enabled)


def enabled():
    return _state["enabled"]


def shape(text):
    text = "" if text is None else str(text)
    if not _state["enabled"] or not text:
        return text
    if text in _cache:
        return _cache[text]
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
    except Exception:
        _state["enabled"] = False
        return text
    try:
        shaped = get_display(arabic_reshaper.reshape(text))
    except Exception:
        return text
    if len(_cache) < 4000:
        _cache[text] = shaped
    return shaped
