import os, sys, time, unittest
os.environ.setdefault("BAN_KEY", "test")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import app as bancheck_app


class NotFoundTests(unittest.TestCase):
    def run_with(self, fake):
        original = bancheck_app._fetch_json
        bancheck_app._fetch_json = fake
        try:
            return bancheck_app.get_combined_data("19373612477", "test")
        finally:
            bancheck_app._fetch_json = original

    def test_unregistered_uid_message(self):
        result = self.run_with(lambda url: (_ for _ in ()).throw(RuntimeError("404")))
        self.assertEqual(result["status"], "NOT_FOUND")
        self.assertEqual(
            result["error"],
            "This 19373612477 does Not Exist In The Garena database or "
            "Has Not Fully Registered In a Region.",
        )

    def test_registered_banned_unchanged(self):
        def fake(url):
            if "infoxvisits" in url:
                return {"AccountInfo": {"AccountName": "arpit", "AccountLevel": 2,
                        "AccountRegion": "IND", "AccountLastLogin": None},
                        "SocialInfo": {"accountId": "19432709708"}}
            return {"status": "BANNED", "is_banned": True, "credits": "@saeedxdie"}
        result = self.run_with(fake)
        self.assertEqual(result["nickname"], "arpit")
        self.assertTrue(result["is_banned"])
        self.assertIsNone(result["error"])

    def test_slow_upstreams_hit_deadline(self):
        bancheck_app.UPSTREAM_TIMEOUT = 1
        def fake(url):
            time.sleep(5)
            return {}
        started = time.time()
        result = self.run_with(fake)
        self.assertLess(time.time() - started, 4)
        self.assertEqual(result["status"], "NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
