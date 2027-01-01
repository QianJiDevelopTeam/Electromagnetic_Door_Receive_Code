"""Protocol helpers for the STC32G8K64 electromagnetic-guide firmware.

The firmware prints one ASCII line per measurement:

    角度,通道2幅度,通道1幅度\r\n

All three values are floating-point numbers and the field order matters:
angle (degrees), channel 2 amplitude, then channel 1 amplitude.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import List, Tuple


@dataclass(frozen=True)
class Sample:
    """One valid measurement in the same order as the serial frame."""

    angle: float
    ch2: float
    ch1: float


@dataclass(frozen=True)
class InvalidLine:
    """A complete line that could not be parsed."""

    text: str
    reason: str


class LineFrameParser:
    """Incremental parser that tolerates fragmented and coalesced UART reads."""

    MAX_LINE_BYTES = 256

    def __init__(self) -> None:
        self._buffer = bytearray()

    def reset(self) -> None:
        self._buffer.clear()

    @staticmethod
    def _display_text(raw: bytes) -> str:
        text = raw.decode("ascii", errors="replace")
        text = "".join(ch if 32 <= ord(ch) < 127 else " " for ch in text)
        text = " ".join(text.split())
        return text[:80] if text else "<空行>"

    @staticmethod
    def _parse_line(raw: bytes) -> Tuple[Sample | None, InvalidLine | None]:
        raw = raw.strip(b" \t\r\x00")
        if not raw:
            return None, None

        try:
            text = raw.decode("ascii")
        except UnicodeDecodeError:
            return None, InvalidLine(
                LineFrameParser._display_text(raw), "包含非 ASCII 字节"
            )

        fields = [part.strip() for part in text.split(",")]
        if len(fields) != 3:
            return None, InvalidLine(
                text, f"字段数量应为 3，实际为 {len(fields)}"
            )

        values: List[float] = []
        for field in fields:
            if not field:
                return None, InvalidLine(text, "存在空字段")
            try:
                value = float(field)
            except ValueError:
                return None, InvalidLine(text, f"无法解析数字：{field}")
            if not math.isfinite(value):
                return None, InvalidLine(text, f"不是有限数值：{field}")
            values.append(value)

        return Sample(values[0], values[1], values[2]), None

    def feed(self, data: bytes) -> Tuple[List[Sample], List[InvalidLine]]:
        """Consume raw bytes and return complete samples and rejected lines.

        A read may split one line across calls, so incomplete trailing bytes are
        retained until the next feed(). Both LF and CRLF line endings work.
        """

        samples: List[Sample] = []
        invalid: List[InvalidLine] = []
        if not data:
            return samples, invalid

        self._buffer.extend(data)
        while True:
            newline = self._buffer.find(b"\n")
            if newline < 0:
                break

            raw = bytes(self._buffer[:newline])
            del self._buffer[: newline + 1]
            if len(raw) > self.MAX_LINE_BYTES:
                invalid.append(InvalidLine(self._display_text(raw), "单行长度超限"))
                continue

            sample, error = self._parse_line(raw)
            if sample is not None:
                samples.append(sample)
            if error is not None:
                invalid.append(error)

        # A device that emits a continuous stream without LF must not grow the
        # host buffer without bound. Drop the overlong fragment and resynchronise
        # at the next LF.
        if len(self._buffer) > self.MAX_LINE_BYTES:
            invalid.append(
                InvalidLine(self._display_text(bytes(self._buffer)), "单行长度超限")
            )
            self._buffer.clear()

        return samples, invalid


def format_sample(sample: Sample) -> str:
    """Format a sample in the serial firmware's original field order."""

    return f"{sample.angle:.2f},{sample.ch2:.2f},{sample.ch1:.2f}"
