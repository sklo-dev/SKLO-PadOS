# SPDX-License-Identifier: GPL-2.0-or-later
"""Serialized worker-only use of the existing VaultStore and CalDAV cache."""
from datetime import datetime
import base64
import re
import time
from urllib.parse import quote
from caldav_client import Client, Budget, CalDAVError, endpoint, clean_label
from caldav_cache import Cache, MAX_ACCOUNTS, MAX_SELECTED, COLOR, PROVIDERS
from caldav_events import parse_resources, BrokenResource
from vault_store import VaultStore, VaultError, WrongPassword

class UnlockError(CalDAVError):
    pass


ICLOUD="https://caldav.icloud.com/"
DAY=86400


def safe_label(value, account, fallback="Календар"):
    if not isinstance(value,str):return fallback
    # Never cache an echoed account field, including common encoded forms.
    folded=value.casefold()
    for secret in (account["login"],account["secret"],account["url"],
                   base64.b64encode((account["login"]+":"+account["secret"]).encode()).decode()):
        if secret and (secret.casefold() in folded
                       or quote(secret,safe="").casefold() in folded):
            return "[приховано]"
    return clean_label(value,fallback)


class Service:
    def __init__(self, home, *, vault=None, send=None, wall=time.time):
        self.vault=vault if vault is not None else VaultStore(home)
        self.cache=Cache(home)
        self.send=send
        self.wall=wall

    def lock(self):
        self.vault.lock()

    def view(self):
        return self.cache.view()

    def accounts(self):
        if self.vault.db is None:
            raise CalDAVError("Розблокуйте Паролі й ключі для синхронізації")
        return self.vault.caldav_accounts()

    def unlock(self,password,allowed):
        try:
            self.vault.unlock(password)
            if not allowed():
                raise CalDAVError("Синхронізацію призупинено")
            accounts=self.accounts()
            index=self.cache.index()
            # Do not expose cache belonging to a removed vault entry.
            known={a["id"]:a for a in index}
            index=[known.get(a["id"],dict(id=a["id"],provider=a["provider"],calendars=[])) for a in accounts]
            self.cache.save_index(index)
            return self.vault.load_idle()
        except WrongPassword:
            self.lock()
            raise UnlockError("Не вдалося розблокувати Паролі й ключі") from None
        except BaseException:
            self.lock()
            raise

    def client(self,account,budget):
        args=(account["url"],account["login"],account["secret"],budget)
        return Client(*args,label_filter=lambda value:safe_label(value,account),
                      **({"send":self.send} if self.send else {}))

    def catalog(self,account,previous,budget):
        calendars=self.client(account,budget).discover()
        old={c["id"]:c for c in previous}
        public=[]
        for c in calendars:
            p=old.get(c["id"])
            public.append(dict(id=c["id"],name=c["name"],
                               color=p["color"] if p else c["color"],selected=p["selected"] if p else False))
        return calendars,public

    def add(self,provider,url,login,secret,allowed):
        if provider not in PROVIDERS:
            raise CalDAVError("Невідомий провайдер")
        url=endpoint(url or (ICLOUD if provider=="icloud" else ""))
        if provider=="icloud":
            from urllib.parse import urlsplit
            host=urlsplit(url).hostname
            if (host!="caldav.icloud.com" and not re.fullmatch(r"p[0-9]{1,6}-caldav\.icloud\.com",host)):
                raise CalDAVError("Для iCloud потрібен хост CalDAV Apple")
        accounts=self.accounts()
        if len(accounts)>=MAX_ACCOUNTS:
            raise CalDAVError("Межа: 8 облікових записів")
        if any(a["url"]==url and a["login"]==login for a in accounts):
            raise CalDAVError("Такий обліковий запис уже додано")
        account=dict(provider=provider,url=url,login=login,secret=secret)
        budget=Budget(allowed)
        _,catalog=self.catalog(account,[],budget)
        budget.remaining()
        index=self.cache.index()
        ident=self.vault.add_caldav_account(provider,url,login,secret)
        index.append(dict(id=ident,provider=provider,calendars=catalog))
        try:self.cache.save_index(index)
        except (OSError,ValueError,TypeError):
            raise CalDAVError("Запис KDBX збережено, але кеш каталогу недоступний; повторіть оновлення") from None

    def choose(self,account,cal,selected,color):
        if account not in {a["id"] for a in self.accounts()}:
            raise CalDAVError("Обліковий запис недоступний")
        if type(selected) is not bool or not COLOR.fullmatch(color):
            raise CalDAVError("Некоректний вибір календаря")
        index=self.cache.index()
        row=next((c for a in index if a["id"]==account for c in a["calendars"] if c["id"]==cal),None)
        if row is None:
            raise CalDAVError("Календар недоступний")
        row.update(selected=selected,color=color)
        if sum(c["selected"] for a in index for c in a["calendars"])>MAX_SELECTED:
            raise CalDAVError("Межа: 8 вибраних календарів")
        self.cache.save_index(index)
        if not selected:
            self.cache.remove_snapshot(account,cal)

    def remove(self,ident):
        if ident not in {a["id"] for a in self.accounts()}:
            raise CalDAVError("Обліковий запис недоступний")
        index=self.cache.index()
        self.cache.remove_account(ident)
        self.cache.save_index([a for a in index if a["id"]!=ident])
        try:self.vault.delete_caldav_account(ident)
        except Exception:
            # Keep the account selectable if the encrypted transaction failed.
            self.cache.save_index(index)
            raise CalDAVError("Кеш очищено, запис KDBX не підтверджено; перевірте сховище") from None

    def sync(self,zone,allowed):
        if zone is None:
            raise CalDAVError("Часовий пояс недоступний")
        accounts=self.accounts()
        budget=Budget(allowed)
        index=self.cache.index()
        failures=0
        first_error=""
        updated=0
        now=int(self.wall())
        for account in accounts:
            budget.remaining()
            old=next((a for a in index if a["id"]==account["id"]),None)
            previous=old["calendars"] if old is not None else []
            try:
                raw,public=self.catalog(account,previous,budget)
                removed={c["id"] for c in previous}-{c["id"] for c in public}
                new=dict(id=account["id"],provider=account["provider"],calendars=public)
                candidate=[new if a["id"]==account["id"] else a for a in index]
                if old is None:
                    candidate.append(new)
                budget.remaining()
                self.cache.save_index(candidate)
                index=candidate
                for ident in removed:
                    self.cache.remove_snapshot(account["id"],ident)
                selected={c["id"] for c in public if c["selected"]}
                client=self.client(account,budget)
                for c in raw:
                    if c["id"] not in selected:
                        continue
                    budget.remaining()
                    try:
                        resources=client.report(c["url"],now-30*DAY,now+365*DAY)
                        rows,counts=parse_resources(resources,now-30*DAY,now+365*DAY,zone,budget,
                            label_filter=lambda value:safe_label(value,account,"Без назви"))
                        if counts.total and counts.broken==counts.total:
                            previous_snapshot=self.cache.snapshot(account["id"],c["id"])
                            if previous_snapshot and previous_snapshot["rows"]:
                                raise BrokenResource()
                        budget.remaining()
                        self.cache.save_snapshot(account["id"],c["id"],dict(updated=int(self.wall()),
                            skipped=counts.broken+counts.unsupported,broken=counts.broken,
                            unsupported=counts.unsupported,rows=rows))
                        updated+=1
                    except (CalDAVError,OSError,ValueError,TypeError,KeyError,RecursionError) as e:
                        budget.remaining()
                        failures+=1
                        if not first_error:
                            first_error=str(e) if isinstance(e,CalDAVError) else "Помилка кешу або подій"
            except (CalDAVError,OSError,ValueError,TypeError,KeyError,RecursionError) as e:
                budget.remaining()
                failures+=1
                if not first_error:
                    first_error=str(e) if isinstance(e,CalDAVError) else "Помилка кешу або подій"
        if failures:
            return f"Оновлено: {updated}; недоступно: {failures}. Збережено попередні дані. {first_error}"
        return f"Оновлено календарів: {updated}"
