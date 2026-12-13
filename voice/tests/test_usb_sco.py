"""usb_sco: SCO packets go to the radio as transfers queued one behind the other, never waiting for the one before; a full pool drops (and counts) instead of letting the
queue grow; the packet is the one the radio takes. No radio: the USB device is a stand-in that records what is submitted and finishes transfers when told to."""
import unittest

from callbridge.usb_sco import HEADER, IsoOut, Pacer, sco_packet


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


class FakeClock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class PacerTest(unittest.TestCase):
    def make(self, lead=6):
        self.clock, self.packets = FakeClock(), []
        self.pacer = Pacer(lambda: self.packets.append(1), samples=24, lead=lead, rate=8000, clock=self.clock)

    def run_for(self, seconds, step=0.004, radio_ahead=0.0):
        """Ticks every `step` s; the radio delivers its samples in batches of 128 ms, at a rate `radio_ahead` (fraction) faster than the local clock."""
        end, next_batch, total, given = self.clock.t + seconds, self.clock.t + 0.128, 0.0, 0
        while self.clock.t < end:
            self.clock.t += step
            self.pacer.tick()
            if self.clock.t >= next_batch:
                total += 0.128 * 8000 * (1 + radio_ahead)
                self.pacer.on_received(int(total) - given)
                given = int(total)
                next_batch += 0.128

    def test_the_lead_goes_out_at_the_start_and_then_one_packet_every_three_ms(self):
        self.make()
        self.pacer.start()
        self.assertEqual(len(self.packets), 6)
        self.clock.t += 0.030
        self.pacer.tick()
        self.assertEqual(len(self.packets), 6 + 10)

    def test_a_late_tick_catches_up_with_the_packets_that_came_due(self):
        self.make()
        self.pacer.start()
        self.clock.t += 0.012
        self.assertEqual(self.pacer.tick(), 4)

    def test_started_to_wait_sends_nothing_until_the_radio_delivers_its_first_batch(self):
        self.make()
        self.pacer.start(wait=True)
        self.clock.t += 1.0
        self.assertEqual((self.pacer.tick(), len(self.packets)), (0, 0))
        self.pacer.on_received(1024)                       # the first batch only starts the clock
        self.assertEqual((len(self.packets), self.pacer.received), (6, 0))
        self.clock.t += 0.030
        self.pacer.tick()
        self.assertEqual(len(self.packets), 6 + 10)

    def test_far_ahead_of_the_radio_it_pauses_until_the_radio_has_caught_up(self):
        self.make()
        self.pacer.start()
        for _ in range(200):                                # 0.8 s with no word from the radio: we run ahead by about 270 ms of audio
            self.clock.t += 0.004
            self.pacer.tick()
        self.assertGreater(self.pacer.sent, 250)
        for _ in range(6):
            self.pacer.on_received(0)                        # the radio has delivered nothing of it
        self.assertEqual(self.pacer.tick(), 0)
        self.clock.t += 0.100
        self.assertEqual(self.pacer.tick(), 0)

    def test_nothing_goes_before_start(self):
        self.make()
        self.clock.t += 1.0
        self.assertEqual(self.pacer.tick(), 0)

    def test_the_radio_arriving_in_bursts_does_not_make_the_output_bursty(self):
        self.make()
        self.pacer.start()
        biggest = 0
        for _ in range(500):
            self.clock.t += 0.004
            biggest = max(biggest, self.pacer.tick())
            if _ % 32 == 31:
                self.pacer.on_received(1024)
        self.assertLessEqual(biggest, 3)

    def test_a_radio_clock_that_runs_fast_pulls_the_local_clock_up_but_within_the_limit(self):
        self.make()
        self.pacer.start()
        self.run_for(60.0, radio_ahead=0.0005)
        self.assertGreater(self.pacer.adjust, 0.0)
        self.assertLessEqual(self.pacer.adjust, Pacer.MAX_ADJUST)
        ahead = (self.pacer.sent - 6) * 24 - self.pacer.received
        self.assertLess(abs(ahead), 8000 * 0.2)               # within 200 ms of the radio after a minute

    def test_a_radio_clock_that_runs_slow_pulls_it_down(self):
        self.make()
        self.pacer.start()
        self.run_for(60.0, radio_ahead=-0.0005)
        self.assertLess(self.pacer.adjust, 0.0)

    def test_the_correction_never_passes_the_limit_even_with_a_silent_radio(self):
        self.make()
        self.pacer.start()
        for _ in range(2000):
            self.clock.t += 0.004
            self.pacer.tick()
        self.pacer.on_received(0)
        self.assertGreaterEqual(self.pacer.adjust, -Pacer.MAX_ADJUST)
        self.assertLessEqual(self.pacer.adjust, Pacer.MAX_ADJUST)


if __name__ == "__main__":
    unittest.main()
