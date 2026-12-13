import unittest
from app.batch import process_batch
from app.queue import JobQueue


class PublicTests(unittest.TestCase):
    def test_batch_execution(self):
        queue = JobQueue(["one"])
        self.assertEqual(process_batch(queue), ["done:one"])
        self.assertEqual(queue.completed, ["one"])


if __name__ == "__main__":
    unittest.main()
