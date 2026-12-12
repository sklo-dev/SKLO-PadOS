# SPDX-License-Identifier: GPL-2.0-or-later
"""One GUI-thread unlock throttle for both Vault and Calendar entry points."""

class UnlockThrottle:
    def __init__(self):
        self.failures=0
        self.retry_at=0.
        self.pending=None

    def begin(self,now):
        if self.pending is not None or now<self.retry_at:
            return None
        self.pending=object()
        return self.pending

    def finish(self,token,now,status):
        if token is None or token is not self.pending:
            return
        self.pending=None
        if status=="password":
            self.failures+=1
            if self.failures>=5:
                self.retry_at=now+min(300,5*2**min(6,self.failures-5))
        elif status=="ok":
            self.failures=0
            self.retry_at=0.
