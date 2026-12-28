"""Background thread that owns the mouse, so the UI never waits on the radio."""
import datetime
import os
import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .protocol import (CMD_DONGLE_VERSION, Asleep, Battery, Disconnected, Mouse, MouseError,
                       Settings, connect, find_nodes)
from .simulator import SimulatedMouse

NO_MOUSE, NO_PERMISSION, ASLEEP, READY, FAILED = "none", "permission", "asleep", "ready", "failed"
BACKUP_DIR = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "em11-config"
BATTERY_INTERVAL = 60


@dataclass(frozen=True)
class State:
    status: str
    detail: str = ""
    connection: str = ""
    settings: Settings | None = None
    battery: Battery | None = None
    buttons: tuple = ()
    firmware: str | None = None
    receiver: str | None = None


class Worker(threading.Thread):
    def __init__(self, on_state, demo=False):
        super().__init__(daemon=True)
        self.on_state, self.demo = on_state, demo
        self.jobs = queue.Queue()
        self.mouse = None
        self.ready = False
        self.info = {}
        self.stopping = threading.Event()

    def submit(self, fn, done=None):
        """Run fn(mouse) on the thread, then done(result, error) on the thread."""
        self.jobs.put((fn, done))

    def stop(self):
        self.stopping.set()

    # everything below runs on the thread

    def run(self):
        while not self.stopping.is_set():
            try:
                if self.mouse is None:
                    self._connect()
                elif not self.ready:
                    self._wake()
                else:
                    self._step()
            except Disconnected:
                self._drop()
            except Asleep:
                self._sleep()
            except MouseError as e:
                self._drop()
                self._fail_jobs(e)
                self.on_state(State(FAILED, str(e)))
                self.stopping.wait(2)
        self._finish_jobs()
        if self.mouse:
            self.mouse.io.close()

    def _finish_jobs(self):
        """Changes made just before closing the window still have to reach the mouse."""
        while self.ready and not self.jobs.empty():
            fn, _ = self.jobs.get_nowait()
            try:
                fn(self.mouse)
            except (Disconnected, Asleep) as e:
                print(f"em11-config: change not saved: {e}")
                return
            except (MouseError, ValueError, OSError) as e:
                print(f"em11-config: change not saved: {e}")

    def _drop(self):
        if self.mouse:
            self.mouse.io.close()
        self.mouse, self.ready, self.info = None, False, {}

    def _sleep(self):
        self.ready = False
        self.on_state(State(ASLEEP, connection=self.info.get("connection", "")))

    def _fail_jobs(self, error):
        while not self.jobs.empty():
            _, done = self.jobs.get_nowait()
            if done:
                done(None, error)

    def _connect(self):
        if self.demo:
            self.mouse = Mouse(SimulatedMouse())
            self.mouse.identify()
            self.info = {"connection": "Demo"}
            return
        nodes = find_nodes()
        usable = [n for n in nodes if n.readable]
        if not usable:
            self._fail_jobs(Disconnected("No mouse connected"))
            self.on_state(State(NO_PERMISSION if nodes else NO_MOUSE))
            self.stopping.wait(1.5)
            return
        self.mouse, node = connect(usable)
        self.info = {"connection": self._connection(node)}

    def _connection(self, node):
        if node.bus == 5:
            return "Bluetooth"
        return "USB cable" if self.mouse.link in (2, 3) else "USB receiver"

    def _wake(self):
        if not self.mouse.online():
            self._fail_jobs(Asleep("The mouse is asleep. Move it and try again"))
            self._sleep()
            self.stopping.wait(1.5)
            return
        self.mouse.load()
        self.info.update(battery=self._battery(), firmware=self.mouse.version(),
                         buttons=tuple(self.mouse.buttons))
        if self.info["connection"] == "USB receiver":
            self.info["receiver"] = self.mouse.version(CMD_DONGLE_VERSION)
        self._first_backup()
        self.next_battery = time.monotonic() + BATTERY_INTERVAL
        self.ready = True
        self._publish()

    def _battery(self):
        try:
            return self.mouse.battery()
        except Disconnected:
            raise
        except MouseError:
            return None

    def _publish(self):
        self.on_state(State(READY, settings=self.mouse.settings(), **self.info))

    def _step(self):
        try:
            fn, done = self.jobs.get(timeout=0.05)
        except queue.Empty:
            if self.mouse.poll(0.05):  # DPI button pressed, settings changed elsewhere
                self.mouse.load()
                self._publish()
            elif time.monotonic() > self.next_battery:
                self.next_battery = time.monotonic() + BATTERY_INTERVAL
                self.info["battery"] = self._battery()
                self._publish()
            return
        result = error = None
        try:
            result = fn(self.mouse)
        except (MouseError, ValueError, OSError) as e:
            error = e
        if done:
            done(result, error)
        if isinstance(error, (Disconnected, Asleep)):
            raise error
        self._publish()

    def _first_backup(self):
        """Keep the settings as they were before this app ever touched the mouse."""
        path = BACKUP_DIR / "original-settings.bin"
        if self.demo or path.exists():
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(self.mouse.export_bin())
        except OSError as e:
            print(f"em11-config: could not save {path}: {e}")


def backup_name():
    return f"em11-settings-{datetime.date.today():%Y-%m-%d}.bin"
