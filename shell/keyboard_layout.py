# SPDX-License-Identifier: GPL-2.0-or-later
"""Versioned, bounded keyboard layout data; no Qt, no personal data."""
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
PURPOSES=frozenset(("text","multiline","password","url","email","search","path","number",
                    "integer","signed","pin","passkey","pin-alpha","date","time","datetime","terminal"))
SPECIAL=frozenset(("Esc","Tab","Ctrl","Alt","←","↑","↓","→"))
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

def validate(data):
    def require(ok):
        if not ok:raise ValueError("Некоректна схема розкладок 029а")
    require(type(data) is dict and set(data)=={"version","languages","layers","purposes","terminalKeys","domains"})
    require(type(data["version"]) is int and data["version"]==1)
    for section,keys in (("languages",{"uk","en"}),("layers",{"123","#+="})):
        group=data[section]
        require(type(group) is dict and set(group)==keys)
        for rows in group.values():
            require(type(rows) is list and len(rows)==3)
            require(all(type(row) is str and 0<len(row)<=MAX_KEYS and row.isprintable() for row in rows))
    require(data["languages"]["uk"][0]=="йцукенгшщзхї")
    require(set("абвгґдеєжзиіїйклмнопрстуфхцчшщьюя")<=set("".join(data["languages"]["uk"])))
    require(set("abcdefghijklmnopqrstuvwxyz")==set("".join(data["languages"]["en"])))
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
    require(data["terminalKeys"]==["Esc","Tab","Ctrl","Alt","←","↑","↓","→"])
    require(data["domains"]==[".ua",".de",".com",".org"])
    return data

def key(action,value="",weight=1):
    return {"action":action,"value":value,"weight":weight}

def rows(data,purpose,language,layer):
    if purpose not in PURPOSES:purpose="text"
    if language not in ("uk","en"):language="uk"
    if layer not in ("letters","123","#+="):layer="letters"
    spec=data["purposes"][purpose]
    def chars(text):return [key("text",v) for v in text]
    if spec.get("numeric"):
        result=[chars(r) for r in ("123","456","789")]
        result.append([key("text",v) for v in spec["extra"]]+[key("text","0"),key("backspace")])
        result.append(([key("pinAlpha","АБВ")] if purpose=="pin" else [])+[key("hide"),key("enter",weight=3)])
        return result
    result=[]
    if spec.get("terminal"):
        result.append([key("modifier" if v in ("Ctrl","Alt") else "special",v) for v in data["terminalKeys"]])
    letter_rows=data["languages"][language] if layer=="letters" else data["layers"][layer]
    result.extend(chars(row) for row in letter_rows[:2])
    result.append(([key("shift")] if layer=="letters" else [])+chars(letter_rows[2])+[key("backspace")])
    punctuation=purpose in ("text","multiline","search")
    extras=[key("domain",".ua") if v=="$domain" else key("text",v)
            for v in spec["extra"] if not (punctuation and v in (",","."))]
    if extras:result.append(extras)
    result.append([key("layer","123" if layer=="letters" else "#+=" if layer=="123" else "letters",1.3),
                   key("language",weight=1.3)]+([key("text",",")] if punctuation else [])+
                  [key("text"," ",4)]+([key("text",".")] if punctuation else [])+
                  [key("hide"),key("enter",weight=2)])
    if purpose=="pin-alpha":result[-1].insert(0,key("pinDigits","PIN",1.3))
    return result

def repeat_interval(count):
    return max(40,100-min(max(0,count),30)*2)
