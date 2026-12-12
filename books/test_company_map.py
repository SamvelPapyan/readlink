from urllib.parse import parse_qs, urlsplit

from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from .company_views import contact_map


class CompanyMapTests(SimpleTestCase):
    @override_settings(CONTACT_MAP_LATITUDE="40.1772", CONTACT_MAP_LONGITUDE="44.5035")
    def test_contact_renders_map_for_configured_coordinates(self):
        response = self.client.get(reverse("contact"))
        self.assertContains(response, "<iframe")
        self.assertContains(response, "export/embed.html")
        src = urlsplit(contact_map()["embed"])
        self.assertEqual(src.netloc, "www.openstreetmap.org")
        query = parse_qs(src.query)
        self.assertEqual(query["marker"], ["40.177200,44.503500"])
        west, south, east, north = map(float, query["bbox"][0].split(","))
        self.assertTrue(west < 44.5035 < east and south < 40.1772 < north)

    @override_settings(CONTACT_MAP_LATITUDE="nan", CONTACT_MAP_LONGITUDE="44.5035")
    def test_invalid_coordinates_do_not_publish_a_map(self):
        response = self.client.get(reverse("contact"))
        self.assertNotContains(response, "<iframe")
        self.assertContains(response, "Քարտեզի տեղադրությունը դեռ հրապարակված չէ։")
