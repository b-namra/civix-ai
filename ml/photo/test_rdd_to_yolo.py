"""Focused tests for rdd_to_yolo. Run: timeout 60 python -m unittest test_rdd_to_yolo"""

import tempfile
import unittest
from pathlib import Path

import rdd_to_yolo as r

XML = """<annotation><size><width>600</width><height>400</height></size>
<object><name>D40</name><bndbox><xmin>100</xmin><ymin>100</ymin><xmax>200</xmax><ymax>300</ymax></bndbox></object>
<object><name>D44</name><bndbox><xmin>1</xmin><ymin>1</ymin><xmax>50</xmax><ymax>50</ymax></bndbox></object>
<object><name>D00</name><bndbox><xmin>590</xmin><ymin>0</ymin><xmax>700</xmax><ymax>10</ymax></bndbox></object>
</annotation>"""


class ConvertTest(unittest.TestCase):
    def test_box_is_normalised_unknown_class_dropped_and_clipped(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "a.xml"
            path.write_text(XML)
            lines, dropped = r.convert_xml(path)
        self.assertEqual(dropped, 1)  # D44 is not one of our four classes
        pothole = lines[0].split()
        self.assertEqual(pothole[0], "3")
        self.assertAlmostEqual(float(pothole[1]), 150 / 600, places=5)
        self.assertAlmostEqual(float(pothole[4]), 200 / 400, places=5)
        crack = lines[1].split()  # box sticking out of the photo is clipped to its edge
        self.assertAlmostEqual(float(crack[1]) + float(crack[3]) / 2, 1.0, places=5)

    def test_split_is_by_blocks_not_single_photos(self):
        block = {r.is_val("India", f"India_{n:06d}.jpg") for n in range(100, 150)}
        self.assertEqual(len(block), 1)  # 50 consecutive photos always land together
        share = sum(r.is_val("India", f"India_{n:06d}.jpg") for n in range(0, 20000)) / 20000
        self.assertTrue(0.10 < share < 0.20)


if __name__ == "__main__":
    unittest.main()
