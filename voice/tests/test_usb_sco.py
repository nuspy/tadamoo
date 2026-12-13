"""usb_sco: SCO packets go to the radio as transfers queued one behind the other, never waiting for the one before; a full pool drops (and counts) instead of letting the
queue grow; the packet is the one the radio takes. No radio: the USB device is a stand-in that records what is submitted and finishes transfers when told to."""
import unittest

from callbridge.usb_sco import HEADER, IsoOut, sco_packet


class FakeTransfer:
    def __init__(self, frames):
        self.frames, self.status, self.closed, self.cancelled = frames, 0, False, False
        self.submitted = None

    def setIsochronous(self, endpoint, buffer, callback=None, iso_transfer_length_list=None):
        self.endpoint, self.buffer, self.callback, self.lengths = endpoint, bytes(buffer), callback, list(iso_transfer_length_list)

    def submit(self):
        self.submitted = True

    def getStatus(self):
        return self.status

    def cancel(self):
        self.cancelled = True

    def close(self):
        self.closed = True

    def finish(self, status=0):
        self.status, self.submitted = status, False
        self.callback(self)


class FakeDevice:
    def __init__(self):
        self.made = []

    def getTransfer(self, iso_packets=0):
        t = FakeTransfer(iso_packets)
        self.made.append(t)
        return t


class FakeEndpoint:
    def __init__(self, address=0x03, size=17):
        self.address, self.size = address, size

    def getAddress(self):
        return self.address

    def getMaxPacketSize(self):
        return self.size


class FakeSink:
    def __init__(self, endpoint):
        self.device, self.isochronous_out = FakeDevice(), endpoint


class SendTest(unittest.TestCase):
    def setUp(self):
        self.device = FakeDevice()
        self.out = IsoOut(self.device, 0x03, 17, pool=4)

    def test_a_packet_is_one_transfer_cut_into_frames_of_the_endpoint_size(self):
        packet = sco_packet(0x104, bytes(range(48)))
        self.assertEqual(len(packet), 51)
        self.assertTrue(self.out.send(packet))
        sent = [t for t in self.device.made if t.submitted]
        self.assertEqual(len(sent), 1)
        self.assertEqual((sent[0].endpoint, sent[0].lengths, sent[0].buffer), (0x03, [17, 17, 17], packet))

    def test_a_packet_that_does_not_fill_its_last_frame_has_a_short_one(self):
        self.out.send(sco_packet(1, bytes(60)))          # 63 bytes: three frames of 17 and one of 12
        self.assertEqual([t for t in self.device.made if t.submitted][0].lengths, [17, 17, 17, 12])

    def test_packets_are_queued_without_waiting_for_the_one_before(self):
        for i in range(3):
            self.assertTrue(self.out.send(sco_packet(1, bytes([i]) * 48)))
        self.assertEqual(self.out.in_flight, 3)
        self.assertEqual(sum(1 for t in self.device.made if t.submitted), 3)

    def test_a_full_pool_drops_the_packet_and_counts_it(self):
        for _ in range(4):
            self.assertTrue(self.out.send(sco_packet(1, bytes(48))))
        self.assertFalse(self.out.send(sco_packet(1, bytes(48))))
        self.assertEqual((self.out.sent, self.out.dropped, self.out.in_flight), (4, 1, 4))

    def test_a_finished_transfer_goes_back_to_the_pool(self):
        for _ in range(4):
            self.out.send(sco_packet(1, bytes(48)))
        next(t for t in self.device.made if t.submitted).finish()
        self.assertEqual(self.out.in_flight, 3)
        self.assertTrue(self.out.send(sco_packet(1, bytes(48))))
        self.assertEqual(self.out.errors, 0)

    def test_a_transfer_that_ends_badly_is_counted_and_still_freed(self):
        self.out.send(sco_packet(1, bytes(48)))
        next(t for t in self.device.made if t.submitted).finish(status=4)
        self.assertEqual((self.out.errors, self.out.in_flight), (1, 0))

    def test_close_cancels_the_queue_closes_the_idle_transfers_and_refuses_more(self):
        self.out.send(sco_packet(1, bytes(48)))
        busy = next(t for t in self.device.made if t.submitted)
        self.out.close()
        self.assertTrue(busy.cancelled)
        self.assertEqual(sum(t.closed for t in self.device.made), 3)           # the three that were never used
        self.assertFalse(self.out.send(sco_packet(1, bytes(48))))
        busy.finish()                                                          # the one in flight ends after the close: nothing goes back to the pool
        self.assertEqual(self.out.in_flight, 0)


class BuildTest(unittest.TestCase):
    def test_the_packet_is_handle_length_data(self):
        self.assertEqual(sco_packet(0x0104, b"\x01\x02"), bytes([0x04, 0x01, 2, 1, 2]))
        self.assertEqual(len(sco_packet(7, bytes(48))), HEADER + 48)

    def test_the_flags_of_the_handle_are_kept_clear_and_too_long_a_packet_is_refused(self):
        self.assertEqual(sco_packet(0xF104, b"")[:2], bytes([0x04, 0x01]))
        with self.assertRaises(ValueError):
            sco_packet(1, bytes(256))

    def test_it_is_made_from_the_transports_sink_and_says_what_is_missing(self):
        out = IsoOut.from_sink(FakeSink(FakeEndpoint(0x03, 17)), pool=2)
        self.assertEqual((out.endpoint, out.max_packet_size), (0x03, 17))
        with self.assertRaises(ValueError):
            IsoOut.from_sink(FakeSink(None))                                    # the transport was opened without +sco
        with self.assertRaises(ValueError):
            IsoOut.from_sink(FakeSink(FakeEndpoint(0x03, 0)))                   # the alternate setting 0 has no bandwidth


if __name__ == "__main__":
    unittest.main()
