import unittest
from unittest.mock import patch
import time
import xpublic as x

class Tests(unittest.TestCase):
    def test_match(self):
        self.assertTrue(x.matches("Hugging Face","someone","a HuggingFace repo"))
        self.assertTrue(x.matches("from:foo GPT OR Claude","foo","GPT-6"))
        self.assertFalse(x.matches("AI","foo","he said"))
        self.assertFalse(x.matches("GPT -old","foo","old GPT"))
        self.assertFalse(x.matches("from:bar GPT","foo","GPT-6"))

    def test_verification(self):
        now=int(time.time()*1000)
        def status(t):
            return "https://x.com/recordly/status/"+str((t-1288834974657)<<22)
        link=status(now)
        row={"url":link,"author_name":"A","html":"<p>text &amp; demo</p>"}
        with patch.object(x,"read",return_value=row) as lookup:
            self.assertIsNone(x.verified(status(now-8*86400000)))
            self.assertIsNone(x.verified(status(now+3600000)))
            self.assertIsNone(x.verified(link.replace("x.com","elsewhere.example")))
            lookup.assert_not_called()
            self.assertIsNone(x.verified(status(now-1000)))
            self.assertIsNone(x.verified(link.replace("recordly","other")))
            self.assertEqual(x.verified(link)["text"],"text & demo")

    def test_no_unverified_matches(self):
        with patch.object(x,"candidates",return_value=[({"url":"https://x.com/user/status/2131109776130252818","text":"Claude"},"2131109776130252818","")]), patch.object(x,"verified",return_value=None):
            self.assertEqual(x.search("Claude"),[])


class Ranking(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 1800000000
        for obj,key,value in [(x,"CACHE",Path(tmp.name)), (time,"time",lambda:self.now)]:
            change=patch.object(obj,key,value)
            change.start()
            self.addCleanup(change.stop)

    def link(self,hours,author="user"):
        pid = (int((self.now-hours*3600)*1000)-1288834974657)<<22
        return f"https://x.com/{author}/status/{pid}"

    def test_discovery(self):
        rows=[]
        for hours,n in [(49,1000000),(30,150),(3,100),(1,1),(-1,900)]:
            url=self.link(hours)
            rows.append((dict(url=url,likes=n,retweets=0,text="demo"),url.split("/")[-1],"2027-01-15T08:00:00Z"))
        with patch.object(x,"candidates",return_value=rows), patch.object(x,"verified",side_effect=lambda u:dict(url=u,text="demo")):
            self.assertEqual([r["url"] for r in x.search("*")],[self.link(h) for h in [3,30,1]])
            self.assertEqual(x.search("*",True)[0]["url"],self.link(1))
        for bad in ["", "2030-01-15T08:00:00Z","2000-01-15T08:00:00Z"]:
            self.assertIsNone(x.snapshot(rows[1][0],rows[1][1],bad,self.now)[2])

    def test_submit(self):
        import recordly
        def story(h,stats="",category="top"):
            url=self.link(h)
            x.remember(dict(url=url,stats=stats),browser=True)
            x.remember(dict(url=url))
            return dict(category=category,title=h,traction="9 million",sources=[dict(url=url)])
        payload=dict(stories=[story(49,"90000 likes"),story(5,"12 likes"),story(4,"1,234 likes, 6 reposts"),story(1),story(3,"5000 likes","hack")])
        with patch.object(recordly,"load",return_value=payload), patch.object(recordly,"call",side_effect=[dict(id="mock",pack_date="mock"),dict(videos=[])]) as api:
            with self.assertRaises(SystemExit):
                recordly.main(["stories","unused"])
            api.assert_not_called()
            payload["stories"].extend(dict(title=f"Extra {i}",category="repo",sources=[dict(url=f"https://example.org/{i}")]) for i in range(19))
            recordly.main(["stories","unused"])
            rows=api.call_args_list[0].args[2]["stories"]
            self.assertEqual([r["title"] for r in rows[:5]],[4,5,49,1,3])
            self.assertEqual(len(rows),24)
            self.assertEqual(sum("THIN" in r.get("flags",[]) for r in rows),21)
            self.assertIn("1234 likes",rows[0]["traction"])

            with self.assertRaises(SystemExit):
                x.rank(rows+rows)

    def test_authors_and_expiration(self):
        sources=[]
        for h,author in [(2,"one"),(3,"one"),(4,"two")]:
            url=self.link(h,author)
            x.remember(dict(url=url,snapshot=(20,5,self.now)))
            sources.append(dict(url=url))
        stories=[dict(category="repo",sources=sources)]
        self.assertEqual(x.rank(stories),([3],1,1))
        self.assertIn("2 accounts",stories[0]["traction"])
        self.now+=47*3600
        self.assertEqual(x.rank(stories),([0],0,0))

    def test_public_counts(self):
        for value,expected in [("19K",19000),("1.4M",1400000),("1,000",1000),("17",17),("Reply",None),("",None)]:
            self.assertEqual(x.like_count(value),expected)

    def test_public_links(self):
        import recordly
        url=self.link(2)
        with patch.object(recordly,"check_links",return_value=[dict(url=url,snapshot=(19000,None,self.now))]):
            recordly.x_search([url])
        story=dict(category="top",sources=[dict(url=url)])
        self.assertEqual(x.rank([story]),([1],1,1))
        self.assertIn("≈19000",story["traction"])

    def test_full_pack_during_outage(self):
        import recordly, os
        from pathlib import Path
        self.addCleanup(os.chdir,Path.cwd())
        os.chdir(x.CACHE)
        Path(".reach-stop").write_text("NEED_LOGIN")
        rows=[dict(category="repo",title=f"Project {i}",sources=[dict(url=f"https://example.org/{i}")]) for i in range(24)]
        data=dict(stories=rows)
        with patch.object(recordly,"load",return_value=data),patch.object(recordly,"call",side_effect=[{},dict(id="mock",pack_date="mock"),dict(videos=[])]) as api:
            for invalid in [rows[:23], rows+[rows[0]], rows[:23]+[rows[0]]]:
                data["stories"]=invalid
                with self.assertRaises(SystemExit): recordly.main(["stories","unused","--run","mock"])
            api.assert_not_called()
            data["stories"]=rows
            recordly.main(["stories","unused","--run","mock"])
            sent=api.call_args_list[1].args[2]
            self.assertEqual(len(sent["stories"]),24)
            self.assertIn("24 of 24",sent["notes"])
            self.assertTrue(all("THIN" in s["flags"] for s in sent["stories"]))
