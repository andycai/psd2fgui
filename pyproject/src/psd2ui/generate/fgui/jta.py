"""The `.jta` frame-animation resource, written byte for byte.

A `.jta` is what a FairyGUI `<jta>` display object draws.  The layout below is
read from two independent implementations and confirmed against three files the
editor itself wrote (all 5529 bytes of ``assets/Chat/emoji/dhq.jta`` are consumed
by the walk below, and the frame rects matching the file's 24x24 canvas):

* the runtime decoder, ``Assets/Plugins/FairyGUI/Runtime/UI/UIPackage.cs``
  (``LoadMovieClip``), which is what a published package is read by;
* the TypeScript reimplementation,
  ``OpenFairyGUI/packages/core/src/utils/jta-parser.ts`` (``parseJta``), which
  also records the version history (100/101 carry the bounds *after* the
  textures; 102 carries them in the header).

Everything is big-endian.  The layout::

    uint16 markLength          (5)
    bytes  "yytou"
    int32  version             (102)
    int8   fps                 (0 means 24)
    3 bytes reserved
    int32  bounds origin x,y   -- version >= 102 only, two int16 worth of space
    uint16 bounds width
    uint16 bounds height
    uint8  speed               (1 = play every frame once)
    uint8  repeatDelay         (in frames)
    int8   swing               (1 = ping-pong)
    int16  frameCount
    frameCount x { int16 delay, int16 rectX, int16 rectY, int16 rectW, int16 rectH,
                   int16 textureIndex }
    int16  textureCount
    textureCount x { int32 length, bytes png-or-jpg }

``delay`` and ``repeatDelay`` are in *frames*, not milliseconds: the runtime
multiplies by ``1000 / fps`` when it builds the timeline.  Writing milliseconds
here is how a 24fps animation plays 24 times too slowly.

Version 102 is what the installed editor writes, so this module writes it and
only it; a reader that needs the older layouts has the version field.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

MARK = "yytou"
VERSION = 102

#: fps written when the caller does not state one.  The format's own default.
DEFAULT_FPS = 24

#: One frame: where its picture sits inside the animation's canvas, how long it
#: holds (in frames), and which texture it draws.
@dataclass(frozen=True)
class Frame:
    texture: int
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    delay: int = 1


@dataclass(frozen=True)
class Movie:
    """One animation: its canvas, its pace, and its frames."""

    size: tuple[int, int]
    frames: tuple[Frame, ...] = ()
    textures: tuple[bytes, ...] = field(default=())
    fps: int = DEFAULT_FPS
    speed: int = 1
    repeat_delay: int = 0
    swing: bool = False


def _int16(value: int, label: str) -> bytes:
    if not -32768 <= value <= 32767:
        raise ValueError(f"{label} {value} does not fit the format's int16")
    return struct.pack(">h", value)


def _uint16(value: int, label: str) -> bytes:
    if not 0 <= value <= 0xFFFF:
        raise ValueError(f"{label} {value} does not fit the format's uint16")
    return struct.pack(">H", value)


def encode(movie: Movie) -> bytes:
    """The bytes of *movie*.

    A movie with no frame is refused: the editor would open it as an animation
    that never draws, which reads as a broken design rather than as a build that
    had nothing to put there.
    """
    if not movie.frames:
        raise ValueError("a .jta needs at least one frame")
    if not 1 <= movie.fps <= 120:
        raise ValueError(f"fps {movie.fps} is outside 1..120")
    if not 0 <= movie.speed <= 255:
        raise ValueError(f"speed {movie.speed} does not fit the format's uint8")
    for index, frame in enumerate(movie.frames):
        if not 0 <= frame.texture < len(movie.textures):
            raise ValueError(
                f"frame {index} names texture {frame.texture}, "
                f"but the movie carries {len(movie.textures)}"
            )

    out = bytearray()
    mark = MARK.encode("ascii")
    out += _uint16(len(mark), "mark length")
    out += mark
    out += struct.pack(">i", VERSION)
    out += struct.pack(">b", movie.fps if movie.fps != DEFAULT_FPS else 0)
    out += b"\x00\x00\x00"  # reserved
    # Bounds origin: the editor writes 0,0 and positions each frame by its own
    # rect, which is what this writer does too.
    out += struct.pack(">i", 0)
    out += _uint16(movie.size[0], "bounds width")
    out += _uint16(movie.size[1], "bounds height")
    out += struct.pack(">B", movie.speed)
    out += struct.pack(">B", movie.repeat_delay)
    out += struct.pack(">b", 1 if movie.swing else 0)
    out += _int16(len(movie.frames), "frame count")
    for index, frame in enumerate(movie.frames):
        x, y, width, height = frame.rect
        out += _int16(frame.delay, f"frame {index} delay")
        out += _int16(x, f"frame {index} rect x")
        out += _int16(y, f"frame {index} rect y")
        out += _int16(width, f"frame {index} rect width")
        out += _int16(height, f"frame {index} rect height")
        out += _int16(frame.texture, f"frame {index} texture index")
    out += _int16(len(movie.textures), "texture count")
    for texture in movie.textures:
        out += struct.pack(">i", len(texture))
        out += texture
    return bytes(out)


def image_size(png: bytes) -> tuple[int, int]:
    """The pixel size declared by a PNG's IHDR chunk.

    Read from the bytes rather than from the asset record: the .jta stores the
    picture itself, and a frame rect that disagrees with the texture it draws is
    the editor scaling one frame of an otherwise pixel-exact animation.
    """
    if png[:8] != b"\x89PNG\r\n\x1a\n" or png[12:16] != b"IHDR":
        raise ValueError("not a PNG")
    width, height = struct.unpack(">II", png[16:24])
    return (width, height)
