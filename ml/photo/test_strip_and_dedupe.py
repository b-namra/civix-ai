"""python -m unittest discover -s ml/photo"""

import csv
import random
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from strip_and_dedupe import run


def noise(seed):
    rng = random.Random(seed)
    small = Image.new("RGB", (16, 16))
    small.putdata([(rng.randrange(256),) * 3 for _ in range(256)])
    return small.resize((320, 320))


class StripAndDedupe(unittest.TestCase):
    def test_removes_metadata_and_skips_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            place = root / "inbox" / "Kalanki"
            place.mkdir(parents=True)
            exif = Image.Exif()
            exif[0x010F] = "PhoneMaker"
            exif[0x8825] = {1: "N", 2: (27.0, 42.0, 0.0), 3: "E", 4: (85.0, 19.0, 0.0)}
            noise(1).save(place / "IMG_20260701.jpg", exif=exif)
            noise(1).resize((200, 200)).save(place / "resent.jpg")
            noise(2).save(place / "other.png")
            self.assertTrue(dict(Image.open(place / "IMG_20260701.jpg").getexif()))

            run(root)
            run(root)  # a second run must add nothing

            clean = sorted((root / "clean").glob("*.jpg"))
            self.assertEqual(len(clean), 2)
            for path in clean:
                with Image.open(path) as image:
                    self.assertEqual(dict(image.getexif()), {})
                    self.assertNotIn("exif", image.info)
                self.assertNotIn(b"PhoneMaker", path.read_bytes())
                self.assertNotIn("2026", path.name)
            with (root / "labels.csv").open(encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([r["place"] for r in rows], ["Kalanki", "Kalanki"])


if __name__ == "__main__":
    unittest.main()
