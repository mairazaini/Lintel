import unittest

from lintel.geo import city_of, parse_year, point_in_ring, rarity
from lintel.photos import rank, search_terms


class GeoTests(unittest.TestCase):
    def test_parse_year(self):
        self.assertEqual(parse_year("1887"), 1887)
        self.assertEqual(parse_year("~1900"), 1900)
        self.assertEqual(parse_year("1880..1890"), 1880)
        self.assertEqual(parse_year("+1887-00-00T00:00:00Z"), 1887)
        self.assertEqual(parse_year("C19"), 1850)
        self.assertEqual(parse_year("1961-12-31T00:00:00+02:00"), 1961)
        self.assertIsNone(parse_year("unknown"))
        self.assertIsNone(parse_year(None))

    def test_point_in_ring(self):
        sq = [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]
        self.assertTrue(point_in_ring(0.5, 0.5, sq))
        self.assertFalse(point_in_ring(1.5, 0.5, sq))

    def test_city(self):
        self.assertEqual(city_of(60.1699, 24.9384), "helsinki")
        self.assertEqual(city_of(3.1488, 101.6942), "kuala_lumpur")
        self.assertIsNone(city_of(40.73, -74.0))

    def test_rarity(self):
        self.assertEqual(rarity(1820)[1], "Legendary")
        self.assertEqual(rarity(1887)[1], "Epic")
        self.assertEqual(rarity(1887, heritage=True)[1], "Legendary")
        self.assertEqual(rarity(1930)[1], "Rare")
        self.assertEqual(rarity(2001)[1], "Common")
        self.assertEqual(rarity(None)[1], "Common")


class PhotoTermTests(unittest.TestCase):
    def test_helsinki_terms_cover_finnish_and_swedish(self):
        f = {"city": "helsinki", "names": {"name": "Ateneum", "name:sv": "Ateneum"},
             "address": "Kaivokatu 2", "address_sv": "Brunnsgatan 2"}
        qs = [t[0] for t in search_terms(f)]
        self.assertIn("Ateneum", qs)
        self.assertIn("Kaivokatu 2", qs)
        self.assertIn("Brunnsgatan 2", qs)
        self.assertIn("Kaivokatu", qs)
        self.assertIn("Brunnsgatan", qs)
        self.assertEqual(qs.count("Ateneum"), 1)        # deduplicated

    def test_kl_adds_colonial_street_names(self):
        f = {"city": "kuala_lumpur", "names": {"name": "Bangunan Sultan Abdul Samad"},
             "address": "Jalan Raja Laut 12"}
        qs = [t[0] for t in search_terms(f)]
        self.assertIn("Shaw Road", qs)

    def test_rank_dedupes_and_prefers_building_matches(self):
        photos = [
            {"src": "a", "link": "x", "score": 1.2, "year": 1910, "match": "street"},
            {"src": "b", "link": "y", "score": 3.0, "year": 1950, "match": "building"},
            {"src": "a2", "link": "x", "score": 1.2, "year": 1910, "match": "street"},
        ]
        out = rank(photos)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["match"], "building")



class CollectionTests(unittest.TestCase):
    def test_rank_keeps_higher_scored_duplicate(self):
        photos = [
            {"src": "a", "link": "rec1", "score": 2.0, "archive": "Finna", "match": "street"},
            {"src": "a", "link": "rec1", "score": 3.6, "archive": "Simo Rista · Finna", "match": "building"},
        ]
        out = rank(photos)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["archive"], "Simo Rista · Finna")

    def test_cap_per_archive_mixes_sources(self):
        from lintel.photos import cap_per_archive
        ranked = [{"archive": "Rista"}] * 20 + [{"archive": "Finna"}] * 5
        out = cap_per_archive(ranked, 15, per_archive=12)
        self.assertEqual(sum(p["archive"] == "Finna" for p in out), 3)
        self.assertEqual(len(out), 15)

    def test_helsinki_has_simo_rista(self):
        from lintel.photos import COLLECTIONS
        self.assertTrue(any(c["name"] == "Simo Rista" for c in COLLECTIONS["helsinki"]))


if __name__ == "__main__":
    unittest.main()


class PastVuTests(unittest.TestCase):
    def test_name_match_marks_building(self):
        from unittest import mock
        from lintel import photos
        fake = {"result": {"photos": [
            {"cid": 1, "file": "a/b/c.jpg", "title": "Kaivokatu 2-4", "geo": [60.1700, 24.9440], "year": 1894},
            {"cid": 2, "file": "d/e/f.jpg", "title": "Torikauppaa", "geo": [60.1702, 24.9441], "year": 1927, "dir": "ne"},
            {"cid": 3, "file": "g/h/i.jpg", "title": "New", "geo": [60.1700, 24.9440], "year": 2005},
        ]}}
        with mock.patch.object(photos.cache, "cached", lambda k, a, fn: fake):
            out = photos.pastvu_near(60.1700, 24.9441, ["Kaivokatu 2", "Ateneum"])
        self.assertEqual([p["match"] for p in out], ["building", "nearby"])   # 2005 photo dropped
        self.assertEqual(out[0]["link"], "https://pastvu.com/p/1")
        self.assertIn("north-east", out[1]["credit"])


class DedupeTests(unittest.TestCase):
    def test_repeated_heritage_shown_once(self):
        from lintel.facts import dedupe
        self.assertEqual(
            dedupe(["building protected by city plan", "Building protected by city plan ", "interior protected by city plan"]),
            ["building protected by city plan", "interior protected by city plan"])


class OrderTests(unittest.TestCase):
    def test_photos_oldest_first_undated_last(self):
        from lintel.photos import chronological
        out = chronological([{"year": 1970}, {"year": None}, {"year": 1894}, {"year": 1913}])
        self.assertEqual([p["year"] for p in out], [1894, 1913, 1970, None])
