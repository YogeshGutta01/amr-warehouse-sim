"""Assigning tasks to robots by hand (Step 7).

The fleet manager normally hands out every job itself. Sometimes a person wants
to decide: "AP-3, take the pallet on inbound location IN-12 to buffer spot B-40",
or "H-2, wrap the pallet on STP W-5 next".

A hand-assigned task waits in a queue until its robot is free. Each robot has its
own queue (tasks given to that robot, in order), and there is a shared queue for
tasks given to "any free AP bot", etc. Hand-assigned tasks always go before
the automatic ones, and a robot with tasks in its queue gets no automatic work.

Kinds of task:
  putaway   a pallet on an inbound location or buffer spot -> storage location or buffer spot
  wrap      a pallet on a pre-wrap STP -> the wrapper infeed
  unwrap    the wrapped pallet at the wrapper outfeed -> a post-wrap STP
(Pick tasks were assignable already: a pick task can name its picker.)

The source and destination cells are "claimed" as soon as the task is made, so
the automatic dispatcher never plans to use the same pallet or spot.
"""
from dataclasses import dataclass

ROLE_OF = {"putaway": "putaway", "extract": "putaway", "wrap": "wrap", "unwrap": "wrap"}


@dataclass
class ManualTask:
    id: int
    kind: str
    robot: str  # robot name, or None = any free robot of the right type
    source: tuple
    dest: tuple  # None = choose when the robot sets off
    created: float
    status: str = "waiting"  # waiting -> running -> done (or cancelled)
    started: float = None
    finished: float = None
    ran_on: str = None
    note: str = ""


class ManualQueue:
    def __init__(self, sim):
        self.sim = sim
        self.tasks = []  # in queue order
        self.next_id = 1

    # ---- making tasks ------------------------------------------------------
    def add(self, kind, source, dest=None, robot=None, first=False):
        """Returns the new ManualTask, or raises ValueError saying what's wrong."""
        sim = self.sim
        if kind not in ROLE_OF:
            raise ValueError(f"kind must be one of {', '.join(ROLE_OF)}")
        if robot:
            bot = next((r for r in sim.robots if r.name == robot), None)
            if bot is None or bot.role != ROLE_OF[kind]:
                raise ValueError(f"{robot} is not a {ROLE_OF[kind]} robot")
        source = tuple(source) if source else None
        dest = tuple(dest) if dest else None
        name = sim.place_name

        if kind == "putaway":
            places = sim.docks if source in sim.docks else sim.buffer if source in sim.buffer else None
            if places is None or places[source] is None:
                raise ValueError("choose an inbound location or buffer spot that has a pallet")
            if source in sim.claimed:
                raise ValueError(f"the pallet on {name(source)} is already being moved")
            if dest is not None:
                if dest in sim.stock:
                    if sim.stock[dest] or sim.reserved[dest] or dest in sim.claimed:
                        raise ValueError(f"storage location {name(dest)} isn't empty")
                elif dest in sim.buffer:
                    if source in sim.buffer:
                        raise ValueError("that pallet is already in the buffer: send it to a storage location")
                    if sim.buffer[dest] or dest in sim.claimed:
                        raise ValueError(f"buffer spot {name(dest)} isn't free")
                else:
                    raise ValueError("a putaway goes to an empty storage location or buffer spot")
        elif kind == "extract":  # Step 8: take an empty pallet out of storage
            if source not in sim.empties:
                raise ValueError("choose a storage location that holds an empty pallet")
            if source in sim.claimed:
                raise ValueError(f"a robot is already fetching the empty pallet on {name(source)}")
            if dest is not None and dest not in sim.drops:
                raise ValueError("an empty pallet goes to an empty-pallet drop location")
            sim.claimed.add(source)
            task = ManualTask(self.next_id, kind, robot or None, source, dest, sim.time)
            self.next_id += 1
            self.tasks.insert(0, task) if first else self.tasks.append(task)
            return task
        elif kind == "wrap":
            if source not in sim.prewrap or sim.prewrap[source] is None:
                raise ValueError("choose a pre-wrap STP that has a pallet")
            if source in sim.claimed:
                raise ValueError(f"the pallet on {name(source)} is already being moved")
            dest = None  # always the wrapper infeed
        else:  # unwrap
            # the wrapper with a pallet in it (or about to have one) that nobody is fetching yet
            queued = {t.source for t in self.tasks if t.kind == "unwrap" and t.status == "waiting"}
            free = [w for w in sim.wrappers if w.outfeed_cell not in sim.claimed and w.outfeed_cell not in queued]
            if not free:
                raise ValueError("robots are already on their way to every wrapper outfeed")
            source = min(free, key=lambda w: (w.outfeed is None, w.wrapping is None)).outfeed_cell
            if dest is not None and (dest not in sim.postwrap or sim.postwrap[dest] or dest in sim.claimed):
                raise ValueError("choose a free post-wrap STP")
        sim.claimed.add(source)
        if dest:
            sim.claimed.add(dest)
        task = ManualTask(self.next_id, kind, robot or None, source, dest, sim.time)
        self.next_id += 1
        self.tasks.insert(0, task) if first else self.tasks.append(task)
        return task

    def cancel(self, task_id):
        task = self.get(task_id)
        if task is None or task.status != "waiting":
            return False
        self.sim.claimed.discard(task.source)
        if task.dest:
            self.sim.claimed.discard(task.dest)
        task.status, task.finished = "cancelled", self.sim.time
        self.tasks.remove(task)
        return True

    def move(self, task_id, step):
        """Move a waiting task earlier (step=-1) or later (+1) in its robot's queue."""
        task = self.get(task_id)
        if task is None or task.status != "waiting":
            return False
        same = [t for t in self.tasks if t.status == "waiting" and t.robot == task.robot
                and ROLE_OF[t.kind] == ROLE_OF[task.kind]]
        i = same.index(task) + step
        if not 0 <= i < len(same):
            return False
        a, b = self.tasks.index(task), self.tasks.index(same[i])
        self.tasks[a], self.tasks[b] = self.tasks[b], self.tasks[a]
        return True

    def get(self, task_id):
        return next((t for t in self.tasks if t.id == task_id), None)

    def reserved_robots(self):
        """Robots that have hand-assigned tasks waiting: the dispatcher leaves them alone."""
        return {t.robot for t in self.tasks if t.status == "waiting" and t.robot}

    # ---- starting tasks ------------------------------------------------------
    def run(self):
        sim = self.sim
        busy = set()  # robots given a task in this pass
        for task in [t for t in self.tasks if t.status == "waiting"]:
            wr = next((w for w in sim.wrappers if w.outfeed_cell == task.source), None)
            if task.kind == "unwrap" and wr.outfeed is None and wr.wrapping is None:
                task.note = "waiting for a pallet in the wrapper"
                continue
            role = ROLE_OF[task.kind]
            if task.robot:
                if task.robot in busy:
                    continue  # its earlier task just started
                cands = [r for r in sim.robots if r.name == task.robot and sim.available(r)]
            else:
                taken = self.reserved_robots() | busy
                cands = [r for r in sim.robots if r.role == role and sim.available(r) and r.name not in taken]
            if not cands:
                task.note = f"waiting for {task.robot or 'a free ' + {'putaway': 'AP', 'picker': 'L', 'wrap': 'H'}[role] + ' bot'}"
                continue
            if task.dest is None and task.kind == "putaway":
                task.dest = self.choose_dest(task.source)
                if task.dest is None:
                    task.note = "storage and buffer are full"
                    continue
                sim.claimed.add(task.dest)
            if task.kind == "extract":
                cells = [task.source, task.dest or sim.free_drop(task.source) or task.source]
            else:
                cells = [task.source] + [task.dest or sim.wrappers[0].infeed_cell]
            robot = sim.pick_robot(cands, task.source, cells)
            if robot is None:
                task.note = "battery too low for this trip: charging first"
                continue
            if task.kind == "extract":
                sim.claimed.discard(task.source)  # extract_stops claims it again
                if task.dest is None and sim.free_drop(task.source) is None:
                    sim.claimed.add(task.source)
                    task.note = "every empty-pallet drop is full"
                    continue
            busy.add(robot.name)
            task.status, task.started, task.ran_on, task.note = "running", sim.time, robot.name, ""
            sim.start_manual(robot, task)
            if robot.job:
                robot.job.manual = task
        # finished tasks: keep the last 20 for the dashboard
        done = [t for t in self.tasks if t.status in ("done", "cancelled", "failed")]
        for t in done[:-20]:
            self.tasks.remove(t)

    def choose_dest(self, source):
        sim = self.sim
        loc = sim.nearest(sim.empty_locations(), source)
        if loc is None and source not in sim.buffer:
            loc = sim.nearest([c for c, p in sim.buffer.items() if p is None and c not in sim.claimed], source)
        return loc

    def finish(self, task):
        task.status, task.finished = "done", self.sim.time

    # ---- for the dashboard ----------------------------------------------------
    def json(self, task):
        sim = self.sim
        what = {"putaway": "Put away", "extract": "Extract empty pallet", "wrap": "Wrap", "unwrap": "Unload wrapper"}[task.kind]
        return {"id": task.id, "kind": task.kind, "what": what, "robot": task.robot, "ran_on": task.ran_on,
                "source": sim.place_name(task.source), "dest": "wrapper" if task.kind == "wrap" else sim.place_name(task.dest) if task.dest else "auto",
                "status": task.status, "note": task.note, "age": round(sim.time - task.created)}
