import threading
import unittest

from em11.protocol import MouseError
from em11.worker import READY, Worker


class Closing(unittest.TestCase):
    def test_pending_changes_are_written_before_the_thread_ends(self):
        ready = threading.Event()
        worker = Worker(lambda state: state.status == READY and ready.set(), demo=True)
        worker.start()
        self.assertTrue(ready.wait(5))
        gate = threading.Event()
        worker.submit(lambda m: gate.wait(5))

        def broken(mouse):
            raise MouseError("expected in this test")
        worker.submit(broken)
        worker.submit(lambda m: m.set_dpi(5, 5000))
        worker.stop()
        gate.set()
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(worker.mouse.settings().dpis[5], 5000)


if __name__ == "__main__":
    unittest.main()
