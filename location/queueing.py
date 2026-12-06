# SPDX-License-Identifier: GPL-2.0-or-later
"""Two bounded workers shared by GeoJS and tiles; no queued stale tasks."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor


class RequestQueue:
    def __init__(self, executor=None):
        self.executor=executor if executor is not None else ThreadPoolExecutor(max_workers=2)
        self.pending=deque()
        self.active={}
        self.generation=0
        self.closed=False

    def replace(self, jobs):
        self.generation+=1
        priorities=[job for job in self.pending if job[0] is None]
        self.pending=deque(priorities+[(self.generation,key,fn) for key,fn in jobs])
        # Already running requests cannot be interrupted in urllib; suppress
        # their stale results and never enqueue more than two active futures.
        for future,(generation,key) in list(self.active.items()):
            if generation is not None:
                future.cancel()
        self.pump()

    def priority(self,key,fn):
        self.pending.appendleft((None,key,fn))
        self.pump()

    def pump(self):
        while not self.closed and len(self.active)<2 and self.pending:
            generation,key,fn=self.pending.popleft()
            future=self.executor.submit(fn)
            self.active[future]=(generation,key)

    def collect(self):
        result=[]
        for future,(generation,key) in list(self.active.items()):
            if not future.done():
                continue
            del self.active[future]
            if future.cancelled() or generation not in (None,self.generation):
                continue
            try:
                result.append((key,future.result(),False))
            except Exception:
                # Exceptions may embed URLs, response data or CLI arguments.
                result.append((key,None,True))
        self.pump()
        return result

    def close(self):
        self.closed=True
        self.pending.clear()
        for future in self.active:
            future.cancel()
        self.executor.shutdown(wait=False,cancel_futures=True)
