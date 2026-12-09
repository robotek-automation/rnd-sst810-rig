"""Minimal Modbus/TCP client: FC1/2 bits, FC3/4 registers, FC6/16 writes, REAL words."""
import socket
import struct


class ModbusError(IOError):
    pass


class ModbusTCP:
    """One socket, used by one thread (the machine worker): no locking here."""

    def __init__(self, host, port, timeout=1.0, unit=1):
        self.host, self.port, self.timeout, self.unit = host, port, timeout, unit
        self.sock = None
        self.tid = 0

    @property
    def connected(self):
        return self.sock is not None

    def connect(self):
        self.close()
        s = socket.create_connection((self.host, self.port), timeout=self.timeout)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock = s

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None

    def _recv(self, n):
        buf = b""
        while len(buf) < n:
            c = self.sock.recv(n - len(buf))
            if not c:
                raise ConnectionError("closed by the peer")
            buf += c
        return buf

    def _txn(self, fc, payload):
        if not self.sock:
            raise ConnectionError("not connected")
        self.tid = (self.tid + 1) & 0xFFFF
        pdu = bytes([fc]) + payload
        try:
            self.sock.sendall(struct.pack(">HHHB", self.tid, 0, len(pdu) + 1, self.unit) + pdu)
            while True:
                hdr = self._recv(7)
                tid, _, ln, _ = struct.unpack(">HHHB", hdr)
                body = self._recv(ln - 1)
                if tid == self.tid:
                    break          # an answer to an earlier, timed-out request is skipped
        except (OSError, ConnectionError):
            self.close()           # a broken stream is not reused
            raise
        if body[0] & 0x80:
            # an exception is a completed "no": the link stays up
            raise ModbusError("modbus exception fc=%d code=%d" % (body[0] & 0x7F, body[1]))
        return body

    # ---- reads
    def read_holding(self, addr, count):
        b = self._txn(0x03, struct.pack(">HH", addr, count))
        return list(struct.unpack(">%dH" % count, b[2:2 + 2 * count]))

    def read_input_regs(self, addr, count):
        b = self._txn(0x04, struct.pack(">HH", addr, count))
        return list(struct.unpack(">%dH" % count, b[2:2 + 2 * count]))

    def _bits(self, fc, addr, count):
        b = self._txn(fc, struct.pack(">HH", addr, count))
        data = b[2:]
        return [bool(data[i // 8] >> (i % 8) & 1) for i in range(count)]

    def read_coils(self, addr, count):
        return self._bits(0x01, addr, count)

    def read_discrete_inputs(self, addr, count):
        return self._bits(0x02, addr, count)

    # ---- writes
    def write_reg(self, addr, value):
        self._txn(0x06, struct.pack(">HH", addr, value & 0xFFFF))

    def write_regs(self, addr, values):
        vals = [v & 0xFFFF for v in values]
        self._txn(0x10, struct.pack(">HHB", addr, len(vals), 2 * len(vals)) + struct.pack(">%dH" % len(vals), *vals))


def real_to_words(value):
    """REAL -> [low word, high word] (the order of the PLC and robocnc)."""
    lo, hi = struct.unpack("<HH", struct.pack("<f", float(value)))
    return [lo, hi]


def words_to_real(lo, hi):
    return struct.unpack("<f", struct.pack("<HH", lo & 0xFFFF, hi & 0xFFFF))[0]


def s16(w):
    return w - 0x10000 if w & 0x8000 else w
