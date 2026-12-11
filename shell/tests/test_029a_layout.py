# SPDX-License-Identifier: GPL-2.0-or-later
"""029a: data, geometry, semantic layer selection; no Qt or services."""
from copy import deepcopy
from pathlib import Path
import string
import tempfile
import unittest
from keyboard_layout import (load_layouts,validate,rows,repeat_interval,PURPOSES,LANGUAGES,
                             active_language,next_language,normalize_languages)

class LayoutTests(unittest.TestCase):
    def setUp(self):self.data=load_layouts()
    def flat(self,purpose,language="uk",layer="letters"):
        return [k for row in rows(self.data,purpose,language,layer,list(LANGUAGES)) for k in row]
    def text(self,purpose,language="uk",layer="letters"):
        return {k["value"] for k in self.flat(purpose,language,layer) if k["action"]=="text"}
    def test_schema_version_and_alphabets(self):
        self.assertEqual(self.data["version"],2)
        expected={"uk":["йцукенгшщзхї","фівапролджєʼ","ячсмитьбюґ"],
                  "en":["qwertyuiop","asdfghjkl","zxcvbnm"],
                  "de":["qwertzuiopü","asdfghjklöä","yxcvbnm"],
                  "ru":["йцукенгшщзх","фывапролджэ","ячсмитьбю"]}
        for lang,wanted in expected.items():
            layout=rows(self.data,"text",lang,"letters",list(LANGUAGES))
            self.assertEqual(["".join(k["value"] for k in row if k["action"]=="text") for row in layout[:3]],wanted)
        self.assertEqual(self.data["defaultLanguages"],["uk","en"])
        self.assertEqual(self.data["languageLabels"],dict(uk="УК",en="EN",de="DE",ru="РУ"))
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
        self.assertEqual([k["value"] for k in terminal if k["action"]=="special"],["Esc","Tab"])
        self.assertTrue(set(string.digits)<=self.text("terminal"))
        fn=self.flat("terminal",layer="fn")
        self.assertEqual([k["value"] for k in fn if k["action"]=="special"],["Esc","Tab"]+[f"F{i}" for i in range(1,13)]+["←","↑","↓","→","PageUp","PageDown","Home","End","Insert","Delete"])
        self.assertTrue(set("|~/-_\\[]{}<>#%^*+=$&@!?'\"\x60")<=self.text("terminal",layer="fn"))
        self.assertEqual([k["value"] for k in fn if k["action"]=="layer"],["letters"])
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
    def test_punctuation_and_space(self):
        for purpose in ("text","multiline","search"):
            bottom=rows(self.data,purpose,"uk","letters")[-1]
            self.assertEqual([k["action"] for k in bottom],["layer","language","text","text","text","enter","hide"])
            self.assertEqual([k["value"] for k in bottom if k["action"]=="text"],[","," ","."])
            space=next(k for k in bottom if k["value"]==" ")
            self.assertEqual(space["alternatives"],[])
            self.assertGreaterEqual(space["weight"],4)
            self.assertTrue(set(",.")<=self.text(purpose))
            self.assertTrue(set(",.")<=self.text(purpose,layer="123"))
    def test_language_cycle_and_lock(self):
        enabled=["uk","de","ru"]
        self.assertEqual(normalize_languages(["ru","uk","de"]),enabled)
        self.assertEqual([next_language(self.data,"text",v,enabled) for v in enabled],["de","ru","uk"])
        self.assertEqual(active_language(self.data,"text","en",enabled),"uk")
        self.assertEqual(active_language(self.data,"terminal","en",enabled),"uk")
        for purpose in ("password","pin-alpha"):
            self.assertEqual(active_language(self.data,purpose,"ru",enabled),"en")
            self.assertEqual(next_language(self.data,purpose,"en",enabled),"en")
            for lang in LANGUAGES:
                layout=rows(self.data,purpose,lang,"letters",enabled)
                self.assertEqual(layout,rows(self.data,purpose,"en","letters",enabled))
                self.assertFalse(any(k["action"]=="language" for row in layout for k in row))
        self.assertFalse(any(k["action"]=="language" for row in rows(self.data,"text","de","letters",["de"]) for k in row))
        for value in ([],["en","en"],["bad"],"en",None):
            with self.assertRaises(ValueError):normalize_languages(value)
    def test_english_geometry_and_missing_letters(self):
        a=rows(self.data,"text","en","letters")
        self.assertEqual(a[1][0]["inset"],.5)
        self.assertEqual(a[2][0]["weight"],1.5)
        self.assertEqual(a[2][-1]["weight"],1.5)
        for lang,letter,alternative in (("ru","е","ё"),("ru","ь","ъ"),("de","s","ß")):
            key=next(k for k in self.flat("text",lang) if k["value"]==letter)
            self.assertIn(alternative,key["alternatives"])
    def test_all_layouts_touch_geometry(self):
        for purpose in PURPOSES:
            for language in LANGUAGES:
                for layer in ("letters","123","#+=","fn"):
                    layout=rows(self.data,purpose,language,layer,list(LANGUAGES))
                    self.assertLessEqual(len(layout),7)
                    for row in layout:
                        self.assertLessEqual(len(row),12)
                        inset=row[0]["inset"]
                        usable=768-20-5*(len(row)-1+bool(inset))
                        for k in row:
                            self.assertGreaterEqual(usable*k["weight"]/(sum(v["weight"] for v in row)+2*inset),44)
                    self.assertEqual(sum(k["action"]=="backspace" for row in layout for k in row),1)
                    self.assertEqual(sum(k["action"]=="hide" for row in layout for k in row),1)
    def test_three_pages_and_language_key(self):
        for layer,next_layer in (("letters","123"),("123","#+="),("#+=","letters")):
            flat=self.flat("text","uk",layer)
            self.assertEqual([k["value"] for k in flat if k["action"]=="layer"],[next_layer])
            self.assertEqual(sum(k["action"]=="language" for k in flat),1)
        self.assertTrue(any(k["action"]=="shift" for k in self.flat("text")))
    def test_schema_rejects_bad_data(self):
        for mutate in (lambda d:d.update(version=3),lambda d:d["languages"]["uk"].__setitem__(0,"wrong"),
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
