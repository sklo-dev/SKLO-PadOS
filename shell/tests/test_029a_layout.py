# SPDX-License-Identifier: GPL-2.0-or-later
"""029a: data, geometry, semantic layer selection; no Qt or services."""
from copy import deepcopy
from pathlib import Path
import string
import tempfile
import unittest
from keyboard_layout import load_layouts,validate,rows,repeat_interval,PURPOSES

class LayoutTests(unittest.TestCase):
    def setUp(self):self.data=load_layouts()
    def flat(self,purpose,language="uk",layer="letters"):
        return [k for row in rows(self.data,purpose,language,layer) for k in row]
    def text(self,purpose,language="uk",layer="letters"):
        return {k["value"] for k in self.flat(purpose,language,layer) if k["action"]=="text"}
    def test_schema_version_and_alphabets(self):
        self.assertEqual(self.data["version"],1)
        self.assertEqual("".join(k["value"] for k in rows(self.data,"text","uk","letters")[0]),"йцукенгшщзхї")
        self.assertTrue(set("ґєії")<=self.text("text"))
        self.assertTrue(set(string.ascii_lowercase)<=self.text("text","en"))
    def test_numeric_purposes_ignore_letter_layer(self):
        for purpose in ("number","integer","signed","date","time","datetime","pin","passkey"):
            with self.subTest(purpose=purpose):
                self.assertEqual(rows(self.data,purpose,"uk","letters"),rows(self.data,purpose,"en","#+="))
                self.assertTrue(set(string.digits)<=self.text(purpose))
                self.assertFalse(any(k["action"]=="language" for k in self.flat(purpose)))
        self.assertEqual(self.text("pin"),set(string.digits))
        self.assertEqual(self.text("passkey"),set(string.digits))
        self.assertTrue(set("-,.")<=self.text("number"))
        self.assertTrue(":" in self.text("time"))
        self.assertTrue(set("-: ")<=self.text("datetime"))
        self.assertTrue(any(k["action"]=="pinAlpha" for k in self.flat("pin")))
        self.assertFalse(any(k["action"]=="pinAlpha" for k in self.flat("passkey")))
        self.assertTrue(any(k["action"]=="pinDigits" for k in self.flat("pin-alpha")))
    def test_terminal_semantic_keys(self):
        terminal=self.flat("terminal")
        self.assertEqual([k["value"] for k in terminal if k["action"]=="modifier"],["Ctrl","Alt"])
        self.assertEqual([k["value"] for k in terminal if k["action"]=="special"],["Esc","Tab","←","↑","↓","→"])
        self.assertTrue(set("|~/-")<=self.text("terminal"))
        self.assertFalse(any(k["action"]=="special" for k in self.flat("text")))
    def test_url_email_and_domain_options(self):
        self.assertTrue(set("/.:")<=self.text("url"))
        self.assertEqual([k["value"] for k in self.flat("url") if k["action"]=="domain"],[".ua"])
        self.assertEqual(self.data["domains"],[".ua",".de",".com",".org"])
        self.assertTrue(set("@.")<=self.text("email"))
        self.assertFalse(any(k["action"]=="domain" for k in self.flat("password")))
    def test_password_has_all_printable_ascii(self):
        values=set().union(*(self.text("password","en",layer) for layer in ("letters","123","#+=")))
        self.assertTrue(set(string.ascii_lowercase+string.digits+string.punctuation+" ")<=values,
                        sorted(set(string.punctuation)-values))
    def test_comma_and_period_next_to_space(self):
        for purpose in ("text","multiline","search"):
            bottom=rows(self.data,purpose,"uk","letters")[-1]
            i=next(i for i,k in enumerate(bottom) if k["value"]==" ")
            self.assertEqual((bottom[i-1]["value"],bottom[i+1]["value"]),(",","."))
    def test_all_layouts_touch_geometry(self):
        for purpose in PURPOSES:
            for language in ("uk","en"):
                for layer in ("letters","123","#+="):
                    layout=rows(self.data,purpose,language,layer)
                    self.assertLessEqual(len(layout),6)
                    for row in layout:
                        self.assertLessEqual(len(row),12)
                        usable=768-20-5*(len(row)-1)
                        for k in row:
                            self.assertGreaterEqual(usable*k["weight"]/sum(v["weight"] for v in row),44)
                    self.assertEqual(sum(k["action"]=="backspace" for row in layout for k in row),1)
                    self.assertEqual(sum(k["action"]=="hide" for row in layout for k in row),1)
    def test_three_pages_and_language_key(self):
        for layer,next_layer in (("letters","123"),("123","#+="),("#+=","letters")):
            flat=self.flat("text","uk",layer)
            self.assertEqual([k["value"] for k in flat if k["action"]=="layer"],[next_layer])
            self.assertEqual(sum(k["action"]=="language" for k in flat),1)
        self.assertTrue(any(k["action"]=="shift" for k in self.flat("text")))
    def test_schema_rejects_bad_data(self):
        for mutate in (lambda d:d.update(version=2),lambda d:d["languages"]["uk"].__setitem__(0,"wrong"),
                       lambda d:d["layers"]["123"].__setitem__(0,"1234567890123"),
                       lambda d:d["purposes"]["pin"].update(numeric=False),
                       lambda d:d["purposes"]["text"].update(extra=["\n"]),
                       lambda d:d.update(domains=[".invalid"]),
                       lambda d:d["purposes"].pop("password")):
            with self.subTest(mutate=mutate):
                d=deepcopy(self.data);mutate(d)
                with self.assertRaises(ValueError):validate(d)
    def test_reject_duplicate_and_oversized_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"layout.json"
            for raw in (b'{"version":1,"version":2}',b" "*32769):
                path.write_bytes(raw)
                with self.assertRaises(ValueError):load_layouts(path)
    def test_repeat_acceleration_and_limits(self):
        intervals=[repeat_interval(i) for i in range(100)]
        self.assertEqual(intervals[0],100)
        self.assertEqual(intervals[-1],40)
        self.assertEqual(intervals,sorted(intervals,reverse=True))
        self.assertEqual(repeat_interval(-5),100)
    def test_unknown_purpose_falls_back_to_text(self):
        self.assertEqual(rows(self.data,"unknown","bad","bad"),rows(self.data,"text","uk","letters"))

if __name__=="__main__":unittest.main()
