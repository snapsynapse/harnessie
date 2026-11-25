import unittest
from slug import slugify

class AccentTest(unittest.TestCase):
    def test_accents_become_plain_letters(self):
        self.assertEqual(slugify("Café au lait"), "cafe-au-lait")

if __name__ == "__main__":
    unittest.main()
