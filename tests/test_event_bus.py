import unittest

from fr24_collector.core.events import DomainEvent, EventBus


class EventBusTests(unittest.TestCase):
    def test_subscribe_publish_unsubscribe(self):
        bus = EventBus()
        received = []
        unsubscribe = bus.subscribe("FlightUpdated", received.append)
        event = DomainEvent("FlightUpdated", entity_id="123")
        self.assertEqual(bus.publish(event), [])
        self.assertEqual(received, [event])
        unsubscribe()
        bus.publish(DomainEvent("FlightUpdated"))
        self.assertEqual(len(received), 1)

    def test_subscriber_failure_does_not_block_others(self):
        bus = EventBus()
        received = []
        bus.subscribe("X", lambda event: (_ for _ in ()).throw(RuntimeError("broken")))
        bus.subscribe("X", received.append)
        errors = bus.publish(DomainEvent("X"))
        self.assertEqual(len(errors), 1)
        self.assertEqual(len(received), 1)

    def test_wildcard_subscriber(self):
        bus = EventBus()
        received = []
        bus.subscribe("*", received.append)
        bus.publish(DomainEvent("Anything"))
        self.assertEqual(len(received), 1)


if __name__ == "__main__":
    unittest.main()
