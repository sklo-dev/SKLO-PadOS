# SPDX-License-Identifier: GPL-2.0-or-later
"""Versioned, bounded keyboard layout data; no Qt, no personal data."""
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
LANGUAGES=("uk","en","de","ru")
LOCKED=frozenset(("password","pin-alpha"))
PURPOSES=frozenset(("text","multiline","password","url","email","search","path","number",
                    "integer","signed","pin","passkey","pin-alpha","date","time","datetime","terminal"))
SPECIAL=frozenset(("Esc","Tab","Ctrl","Alt","←","↑","↓","→","PageUp","PageDown","Home","End","Insert","Delete",
                   *(f"F{i}" for i in range(1,13))))
MAX_KEYS=12

def load_layouts(path=None):
    raw=Path(path or HERE/"keyboard-layouts.json").read_bytes()
    if len(raw)>32768:raise ValueError("Завеликі розкладки")
    def unique(pairs):
        result={}
        for k,v in pairs:
            if k in result:raise ValueError("Повторений ключ розкладки")
            result[k]=v
        return result
    data=json.loads(raw,object_pairs_hook=unique)
    validate(data)
    return data

def normalize_languages(values):
    if (type(values) is not list or not 1<=len(values)<=len(LANGUAGES)
            or any(type(v) is not str or v not in LANGUAGES for v in values)
            or len(set(values))!=len(values)):
        raise ValueError("Оберіть хоча б одну доступну мову")
    return [v for v in LANGUAGES if v in values]

def active_language(data,purpose,language,enabled):
    if purpose in LOCKED:return "en"
    enabled=normalize_languages(enabled)
    if language in enabled:return language
    return "en" if purpose=="terminal" and "en" in enabled else enabled[0]

def next_language(data,purpose,language,enabled):
    if purpose in LOCKED:return "en"
    enabled=normalize_languages(enabled)
    current=active_language(data,purpose,language,enabled)
    return enabled[(enabled.index(current)+1)%len(enabled)]

def validate(data):
    def require(ok):
        if not ok:raise ValueError("Некоректна схема розкладок 029в")
    require(type(data) is dict and set(data)=={"version","languages","layers","purposes","terminalKeys","domains",
                                             "defaultLanguages","languageLabels","terminalFn","terminalSymbols"})
    require(type(data["version"]) is int and data["version"]==2)
    require(normalize_languages(data["defaultLanguages"])==data["defaultLanguages"])
    require(data["languageLabels"]==dict(uk="УК",en="EN",de="DE",ru="РУ"))
    for section,keys in (("languages",set(LANGUAGES)),("layers",{"123","#+="})):
        group=data[section]
        require(type(group) is dict and set(group)==keys)
        for group_rows in group.values():
            require(type(group_rows) is list and len(group_rows)==3)
            require(all(type(row) is str and 0<len(row)<=MAX_KEYS and row.isprintable() for row in group_rows))
    require(data["languages"]["uk"][0]=="йцукенгшщзхї")
    require(set("абвгґдеєжзиіїйклмнопрстуфхцчшщьюяʼ")==set("".join(data["languages"]["uk"])))
    require(set("abcdefghijklmnopqrstuvwxyz")==set("".join(data["languages"]["en"])))
    require(set("abcdefghijklmnopqrstuvwxyzäöü")==set("".join(data["languages"]["de"])))
    require(set("абвгдежзийклмнопрстуфхцчшщыьэюя")==set("".join(data["languages"]["ru"])))
    group=data["purposes"]
    require(type(group) is dict and set(group)==PURPOSES)
    for name,p in group.items():
        require(type(p) is dict and {"extra","enter"}<=set(p)<={"extra","enter","numeric","terminal"})
        require(type(p["enter"]) is str and p["enter"] in ("Готово","Далі","Перейти","Шукати","↵"))
        require(type(p["extra"]) is list and len(p["extra"])<=8)
        require(all(type(k) is str and (k=="$domain" and name=="url" or len(k)==1 and (k.isprintable() or k==" ")) for k in p["extra"]))
        require(all(type(p[k]) is bool for k in ("numeric","terminal") if k in p))
        require(bool(p.get("terminal"))==(name=="terminal"))
        require(bool(p.get("numeric"))==(name in ("number","integer","signed","pin","passkey","date","time","datetime")))
    require(data["terminalKeys"]==["Esc","Tab","Ctrl","Alt"])
    require(data["terminalFn"]==[[f"F{i}" for i in range(1,13)],["←","↑","↓","→","PageUp","PageDown","Home","End","Insert","Delete"]])
    require(type(data["terminalSymbols"]) is list and len(data["terminalSymbols"])==3)
    require(all(type(row) is str and 0<len(row)<=12 and row.isprintable() for row in data["terminalSymbols"]))
    require(set("|~/-_\\[]{}<>#%^*+=$&@!?'\"\x60.,:;()")<=set("".join(data["terminalSymbols"])))
    require(data["domains"]==[".ua",".de",".com",".org"])
    return data

def key(action,value="",weight=1,alternatives=(),inset=0):
    return {"action":action,"value":value,"weight":weight,"alternatives":list(alternatives),"inset":inset}

def rows(data,purpose,language,layer,enabled=None):
    if purpose not in PURPOSES:purpose="text"
    enabled=normalize_languages(data["defaultLanguages"] if enabled is None else enabled)
    language=active_language(data,purpose,language,enabled)
    if layer not in ("letters","123","#+=","fn"):layer="letters"
    if layer=="fn" and purpose!="terminal":layer="letters"
    if purpose=="terminal" and layer!="fn":layer="letters"
    spec=data["purposes"][purpose]
    def chars(text):
        extra={"ru":{"е":("ё",),"ь":("ъ",)},"de":{"s":("ß",)}}.get(language,{}) if layer=="letters" else {}
        return [key("text",v,alternatives=extra.get(v,())) for v in text]
    if spec.get("numeric"):
        result=[chars(r) for r in ("123","456","789")]
        result.append([key("text",v) for v in spec["extra"]]+[key("text","0"),key("backspace")])
        result.append(([key("pinAlpha","АБВ")] if purpose=="pin" else [])+[key("hide"),key("enter",weight=3)])
        return result
    result=[]
    terminal=purpose=="terminal"
    if terminal:
        result.append([key("modifier" if v in ("Ctrl","Alt") else "special",v) for v in data["terminalKeys"]]+[key("layer","letters" if layer=="fn" else "fn")])
    if terminal and layer=="fn":
        result.extend([key("special",v) for v in row] for row in data["terminalFn"])
        result.extend(chars(row) for row in data["terminalSymbols"])
    else:
        if terminal:result.append(chars("1234567890"))
        letter_rows=data["languages"][language] if layer=="letters" else data["layers"][layer]
        result.append(chars(letter_rows[0]))
        second=chars(letter_rows[1])
        if language=="en" and layer=="letters":
            for k in second:k["inset"]=.5
        result.append(second)
        weight=1.5 if language=="en" and layer=="letters" else 1
        result.append(([key("shift",weight=weight)] if layer=="letters" else [])+chars(letter_rows[2])+[key("backspace",weight=weight)])
    punctuation=purpose in ("text","multiline","search")
    extras=[key("domain",".ua") if v=="$domain" else key("text",v) for v in spec["extra"] if not (punctuation and v in (",","."))]
    if extras:result.append(extras)
    bottom=[] if terminal else [key("layer","123" if layer=="letters" else "#+=" if layer=="123" else "letters",1.3)]
    if purpose=="pin-alpha":bottom.insert(0,key("pinDigits","PIN",1.3))
    if purpose not in LOCKED and len(enabled)>1:bottom.append(key("language",weight=1.3))
    if terminal and layer=="fn":bottom.append(key("backspace"))
    if punctuation and layer=="letters":bottom.append(key("text",","))
    bottom.append(key("text"," ",4))
    if punctuation and layer=="letters":bottom.append(key("text","."))
    bottom.extend([key("enter",weight=2),key("hide")])
    result.append(bottom)
    return result

def repeat_interval(count):
    return max(40,100-min(max(0,count),30)*2)
