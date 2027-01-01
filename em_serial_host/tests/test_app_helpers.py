from __future__ import annotations

import csv
import math
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import em_serial_monitor as app
from serial_protocol import Sample


class AxisTests(unittest.TestCase):
    def test_nice_axis_contains_data_and_uses_round_step(self):
        for low, high in [(0.0, 0.0), (0.0, 1.0), (0.0, 12345.0), (-5.0, 800.0), (0.001, 0.123)]:
            axis_low, axis_high, step = app.nice_axis(low, high)
            self.assertGreater(step, 0)
            self.assertLessEqual(axis_low, low + 1e-12)
            self.assertGreaterEqual(axis_high, high - 1e-12)
            ticks = app.axis_ticks(axis_low, axis_high, step)
            self.assertGreaterEqual(len(ticks), 2)
            self.assertAlmostEqual(ticks[0], axis_low, places=9)
            self.assertAlmostEqual(ticks[-1], axis_high, places=9)

    def test_nice_axis_known_values(self):
        low, high, step = app.nice_axis(0.0, 800.0)
        self.assertEqual((low, high, step), (0.0, 800.0, 200.0))

    def test_decimate_preserves_endpoints(self):
        points = [(float(i), float(i * i)) for i in range(5000)]
        reduced = app._decimate(points, 700)
        self.assertLessEqual(len(reduced), 702)
        self.assertEqual(reduced[0], points[0])
        self.assertEqual(reduced[-1], points[-1])

    def test_decimate_keeps_short_series_unchanged(self):
        points = [(0.0, 1.0), (1.0, 2.0)]
        self.assertIs(app._decimate(points, 10), points)


class CsvRecorderTests(unittest.TestCase):
    def test_writes_bom_header_and_correct_column_order(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "记录.csv"
            recorder = app.CsvRecorder(path)
            recorder.write(Sample(-12.5, 100.25, 200.75), when=app.datetime(2027, 1, 1, 15, 0, 0, 123000))
            time.sleep(0.002)
            recorder.write(Sample(45.0, 300.5, 400.25))
            recorder.close()
            recorder.close()  # close is idempotent
            raw = path.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(rows[0], list(app.CsvRecorder.HEADER))
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[1][0], "2027-01-01 15:00:00.123")
            self.assertEqual(rows[1][2:], ["-12.50", "100.25", "200.75"])
            self.assertEqual(rows[2][2:], ["45.00", "300.50", "400.25"])
            self.assertGreaterEqual(float(rows[2][1]), float(rows[1][1]))


class GuiSmokeTests(unittest.TestCase):
    def test_hidden_window_accepts_samples_and_renders(self):
        self.assertEqual(app.run_gui_smoke_test(), 0)

    def test_main_self_test(self):
        self.assertEqual(app.run_self_test(), 0)


class FakeSerial:
    """Byte stream that delivers irregular chunks and then signals an error."""

    def __init__(self, payload: bytes):
        self._data = bytearray(payload)
        self._delivery = [1, 2, 5, 3, 7, 11, 4]
        self._index = 0

    @property
    def in_waiting(self) -> int:
        return len(self._data)

    def read(self, size: int) -> bytes:
        if not self._data:
            time.sleep(0.005)
            raise app.serial.SerialException("simulated unplug")
        count = min(size, self._delivery[self._index % len(self._delivery)], len(self._data))
        self._index += 1
        chunk = bytes(self._data[:count])
        del self._data[:count]
        time.sleep(0.001)
        return chunk


class ReaderThreadTests(unittest.TestCase):
    def test_reader_thread_reassembles_frames_and_reports_unplug(self):
        payload = (
            b"first boot line\r\n"
            b"12.34,100.00,200.00\r\n"
            b"-45.67,300.25,400.75\r\n"
            b"0.00,0.00,0.00\r\n"
        )
        stop = threading.Event()
        events = queue.SimpleQueue()
        worker = threading.Thread(
            target=app.EMSerialMonitorApp._reader_loop,
            args=(FakeSerial(payload), stop, events),
            daemon=True,
        )
        worker.start()
        samples = []
        invalid = []
        kinds = []
        for _ in range(200):
            kind, *payload_parts = events.get(timeout=2)
            kinds.append(kind)
            if kind == "chunk":
                samples.extend(payload_parts[0])
                invalid.extend(payload_parts[1])
            if kind == "closed":
                break
        worker.join(timeout=1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(
            samples,
            [Sample(12.34, 100.0, 200.0), Sample(-45.67, 300.25, 400.75), Sample(0.0, 0.0, 0.0)],
        )
        self.assertEqual(len(invalid), 1)
        self.assertEqual(kinds[-2:], ["error", "closed"])


if __name__ == "__main__":
    unittest.main()
