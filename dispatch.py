"""Two independent Core executions sharing one local office and one SQLite writer."""
import asyncio
import copy
from contextlib import asynccontextmanager
import json
import time


class Dispatch:
    def __init__(self, owner, available):
        if getattr(owner, "pool", None):
            raise ValueError("У офиса уже есть диспетчер.")
        # Do not call Core.__init__ a second time. Startup recovery, the event
        # channel, staff, models, library and database have exactly one owner.
        second = copy.copy(owner)
        second.r, second.completed, second.calls = {}, {}, set()
        second.gate = asyncio.Event()
        second.job = second.parking = None
        second.restoring = False
        second.temp = None
        self.lanes = (owner, second)
        self.available = available
        # A project may borrow both places while the other has no requests.
        # Only the event loop mutates these maps. Entries retain FIFO order.
        self.pending_models = {}
        self.running_models = {}
        self.stopping = False
        for lane in self.lanes:
            lane.pool = self
        other = owner.db.execute("""SELECT body FROM runs WHERE json_extract(body,'$.state')='Пауза'
                 AND id<>? ORDER BY stamp DESC LIMIT 1""",(owner.r.get("id",""),)).fetchone()
        if other:
            second.recover_pause(json.loads(other[0]))

    def _assign_models(self):
        while len(self.running_models)<2:
            ready=[f for f in self.pending_models if not f.done()]
            if not ready:
                return
            # Give an unrepresented project the next free place. Never evict
            # an in-flight call or start another model to shorten the queue.
            ticket=next((f for f in ready if self.pending_models[f] not in
                         self.running_models.values()),ready[0])
            self.running_models[ticket]=self.pending_models.pop(ticket)
            ticket.set_result(None)

    @asynccontextmanager
    async def inference(self,project,on_wait):
        ticket=asyncio.get_running_loop().create_future()
        self.pending_models[ticket]=project
        try:
            self._assign_models()
            if not ticket.done():
                on_wait()
            await ticket
            yield
        finally:
            # Cancellation can arrive before *or just after* a ticket is granted.
            self.pending_models.pop(ticket,None)
            self.running_models.pop(ticket,None)
            self._assign_models()

    def active(self):
        return [lane for lane in self.lanes if lane.occupied()]

    def by_id(self, key):
        return next((lane for lane in self.lanes if key and lane.r.get("id")==key), None)

    def foreground(self):
        return max(self.lanes,key=lambda w: (
            w.r.get("state")=="Работа", w.occupied(), w.r.get("stamp",0)))

    def root(self, row):
        key = row["id"]
        for ancestor in self.lanes[0].lineage(row.get("retry_of") or row.get("parent")):
            key = ancestor["id"]
        return key

    def available_lane(self, mode, row=None):
        running = self.active()
        if self.stopping or len(running)==len(self.lanes):
            return None
        if running:
            if any(w.r.get("releasing") for w in running):
                return None
            if row and any(self.root(row)==self.root(w.r) for w in running):
                return None
            if any(w.r.get("state")=="Работа" for w in running):
                if mode=="Autopilot" or any(w.r.get("mode")=="Autopilot" for w in running) or not self.available():
                    return None
        previous = self.by_id(row["id"]) if row else None
        if previous and previous not in running:
            return previous
        return min((w for w in self.lanes if w not in running),key=lambda w:w.r.get("stamp",0))

    def dispatch(self):
        # No await between selecting a row and persisting 'Работа'.
        if self.stopping or all(w.occupied() for w in self.lanes):
            return
        cursor = self.lanes[0].db.execute("""SELECT body FROM runs
            WHERE json_extract(body,'$.state')='В очереди'
            AND coalesce(json_extract(body,'$.codex_resume'),0)<=? ORDER BY stamp,id""",(time.time(),))
        for (raw,) in cursor.fetchall():
            row = json.loads(raw)
            lane = self.available_lane(row["mode"],row)
            if lane:
                lane.begin_queued(row)
                if all(w.occupied() for w in self.lanes):
                    break

    async def close(self):
        self.stopping = True
        await asyncio.gather(*(w.shutdown() for w in self.lanes))
