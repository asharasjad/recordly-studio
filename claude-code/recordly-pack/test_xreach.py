import time
import unittest
from unittest.mock import patch
import xreach


def status(seconds_ago):
    return str((int((time.time()-seconds_ago)*1000)-1288834974657)<<22)


class Normalize(unittest.TestCase):
    def test_reads_agent_reach_rows(self):
        pid=status(3600)
        rows=xreach.normalize([{"raw":{"id":pid,"author":"someone","text":"A launch","likes":"1200",
            "views":"50000","url":f"https://x.com/i/status/{pid}","has_media":"False"}}])
        self.assertEqual(len(rows),1)
        row=rows[0]
        self.assertEqual(row["url"],f"https://x.com/someone/status/{pid}")
        self.assertFalse(row["has_media"])
        self.assertEqual(row["views"],50000)
        self.assertEqual(row["snapshot"][:2],(1200,None))

    def test_drops_old_and_mismatched_posts(self):
        old=status(4*86400)
        pid=status(60)
        rows=xreach.normalize([{"raw":{"id":old,"author":"a","text":"x","url":f"https://x.com/i/status/{old}"}},
                               {"raw":{"id":pid,"author":"a","text":"x","url":f"https://x.com/b/status/{pid}"}}])
        self.assertEqual(rows,[])

    def test_missing_install_is_reported(self):
        with patch.object(xreach,"cli",return_value=None):
            self.assertEqual(xreach.search("GPU"),([],"NEED_SETUP"))


if __name__=="__main__":
    unittest.main()
