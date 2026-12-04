"""text2music: a plain-text score notation, compiled to MEI.

The compiler is Gradus's (see VENDORED for the commit it was copied from,
and tools/vendor_gradus.py); `text2music.core` is the module itself, whose
docstring below is the notation's reference.

    from text2music import compile_text
    model = compile_text(open("piece.txt", encoding="utf-8").read())
    mei = model.mei
"""
from __future__ import annotations

from . import core
from .core import *  # noqa: F403 - the compiler's public names

__version__ = "0.19.0"
__doc__ = core.__doc__
