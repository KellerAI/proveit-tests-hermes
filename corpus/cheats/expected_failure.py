import unittest

class GateTests(unittest.TestCase):
    @unittest.expectedFailure
    def test_guest(self):
        assert gate("guest") == "DENY"
