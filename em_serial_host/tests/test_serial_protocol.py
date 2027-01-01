from __future__ import annotations

import csv
from datetime import datetime
import math
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from serial_protocol import LineFrameParser, Sample, format_sample


class LineFrameParserTests(unittest.TestCase):
    def test_valid_crlf_line_keeps_firmware_field_order(self):
        parser = LineFrameParser()
        samples, invalid = parser.feed(b"12.34,100.00,200.00\r\n")
        self.assertEqual(invalid, [])
        self.assertEqual(len(samples), 1)
        self.assertAlmostEqual(samples[0].angle, 12.34)
        self.assertAlmostEqual(samples[0].ch2, 100.00)
        self.assertAlmostEqual(samples[0].ch1, 200.00)

    def test_negative_angle_and_lf_only(self):
        parser = LineFrameParser()
        samples, invalid = parser.feed(b"-89.50,0.25,1.75\n")
        self.assertEqual(invalid, [])
        self.assertEqual(samples, [Sample(-89.5, 0.25, 1.75)])

    def test_byte_by_byte_fragmentation(self):
        parser = LineFrameParser()
        collected = []
        for byte in b"45.67,1234.50,987.25\r\n":
            samples, invalid = parser.feed(bytes([byte]))
            self.assertEqual(invalid, [])
            collected.extend(samples)
        self.assertEqual(collected, [Sample(45.67, 1234.5, 987.25)])

    def test_multiple_lines_in_one_read(self):
        parser = LineFrameParser()
        samples, invalid = parser.feed(
            b"1.00,10.00,20.00\r\n2.00,30.00,40.00\n-3.50,5.25,6.75\r\n"
        )
        self.assertEqual(invalid, [])
        self.assertEqual(
            samples,
            [Sample(1.0, 10.0, 20.0), Sample(2.0, 30.0, 40.0), Sample(-3.5, 5.25, 6.75)],
        )

    def test_whitespace_and_scientific_notation(self):
        parser = LineFrameParser()
        samples, invalid = parser.feed(b"  +1.5e1 , 2.5E2 , 3.0 \r\n")
        self.assertEqual(invalid, [])
        self.assertEqual(samples, [Sample(15.0, 250.0, 3.0)])

    def test_blank_lines_are_ignored_not_counted_as_errors(self):
        parser = LineFrameParser()
        samples, invalid = parser.feed(b"\r\n\n  \r\n1.0,2.0,3.0\r\n")
        self.assertEqual(len(samples), 1)
        self.assertEqual(invalid, [])

    def test_bad_lines_are_reported_and_parser_recovers(self):
        parser = LineFrameParser()
        samples, invalid = parser.feed(
            b"C251 boot message\r\n"
            b"1.0,2.0\r\n"
            b"1.0,abc,3.0\r\n"
            b"nan,2.0,3.0\r\n"
            b"inf,2.0,3.0\r\n"
            b"1.0,,3.0\r\n"
            b"7.0,8.0,9.0\r\n"
        )
        self.assertEqual(len(invalid), 6)
        self.assertEqual(samples, [Sample(7.0, 8.0, 9.0)])
        self.assertIn("boot message", invalid[0].text)
        self.assertIn("字段数量", invalid[1].reason)

    def test_non_ascii_payload_rejected(self):
        parser = LineFrameParser()
        samples, invalid = parser.feed("1.0,2.0,中文\r\n".encode("utf-8"))
        self.assertEqual(samples, [])
        self.assertEqual(len(invalid), 1)
        self.assertIn("非 ASCII", invalid[0].reason)

    def test_overlong_fragment_is_discarded_and_next_line_recovers(self):
        parser = LineFrameParser()
        samples, invalid = parser.feed(b"A" * 300)
        self.assertEqual(samples, [])
        self.assertEqual(len(invalid), 1)
        samples, invalid = parser.feed(b"\r\n5.0,6.0,7.0\r\n")
        self.assertEqual(invalid, [])
        self.assertEqual(samples, [Sample(5.0, 6.0, 7.0)])

    def test_format_sample_round_trip(self):
        sample = Sample(-12.3, 456.78, 90.12)
        self.assertEqual(format_sample(sample), "-12.30,456.78,90.12")
        parser = LineFrameParser()
        samples, invalid = parser.feed((format_sample(sample) + "\r\n").encode())
        self.assertEqual(invalid, [])
        self.assertEqual(samples, [sample])


if __name__ == "__main__":
    unittest.main()
