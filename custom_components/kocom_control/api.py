"""코콤 단지 서버 TCP 15000 클라이언트 (상시 소켓 + ALIVE + devType/devIdx 매칭)."""
import asyncio
import hashlib
import logging
import struct

_LOGGER = logging.getLogger(__name__)

HEADER_KEY = 0x12345678
MSG_BIND = 0x01100000
MSG_ALIVE = 0x01100001
MSG_CONTROL = 0x01100002


def _header(msg_type_full: int, body_len: int) -> bytes:
    return struct.pack("<7I", HEADER_KEY, msg_type_full, body_len, 0, 0, 0, 0)


def _pad(data: bytes, size: int) -> bytes:
    return data[:size].ljust(size, b"\x00")


def _bind_body(user_id: str, password: str, phone: str = "") -> bytes:
    body = struct.pack("<II", 0, 0)
    body += _pad(b"", 16)
    body += _pad(hashlib.md5(user_id.encode()).hexdigest().encode(), 40)
    body += _pad(hashlib.md5(password.encode()).hexdigest().encode(), 40)
    body += struct.pack("<I", 1)
    body += _pad(b"", 256)
    body += _pad(phone.encode(), 16)
    return body


class KocomClient:
    """단일 상시 TCP 연결 유지. 끊어진 경우에만 재접속 + BIND."""

    def __init__(self, ip: str, user_id: str, password: str, phone: str = ""):
        self.ip = ip
        self.user_id = user_id
        self.password = password
        self.phone = phone
        self._lock = asyncio.Lock()
        self._reader = None
        self._writer = None
        self._last_states = {}
        self.paused = False

    async def close(self):
        async with self._lock:
            await self._close_locked()

    async def set_paused(self, paused: bool):
        """일시정지: True면 소켓을 닫고 폴링/제어를 건너뛴다(마지막 상태 유지)."""
        async with self._lock:
            self.paused = bool(paused)
            if self.paused:
                await self._close_locked()

    async def _close_locked(self):
        if self._writer is not None:
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:
                pass
        self._reader = None
        self._writer = None

    async def _recv_packet(self, timeout: float = 3.0):
        if self._reader is None:
            return None
        try:
            hdr = await asyncio.wait_for(self._reader.readexactly(28), timeout=timeout)
            magic, msg_type, body_len = struct.unpack("<3I", hdr[:12])
            if magic != HEADER_KEY or body_len > 65536:
                _LOGGER.warning("Invalid header magic=0x%x len=%d", magic, body_len)
                await self._close_locked()
                return None
            body = b""
            if body_len > 0:
                body = await asyncio.wait_for(self._reader.readexactly(body_len), timeout=timeout)
            return msg_type, body
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError, OSError):
            return None

    async def _drain_extra(self, wait_s: float = 0.15):
        while True:
            pkt = await self._recv_packet(timeout=wait_s)
            if pkt is None:
                break

    async def _ensure_connected_locked(self):
        if self._writer is not None and not self._writer.is_closing():
            return
        await self._close_locked()
        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self.ip, 15000), timeout=8.0
        )
        body = _bind_body(self.user_id, self.password, self.phone)
        self._writer.write(_header(MSG_BIND, len(body)) + body)
        await self._writer.drain()
        resp = await self._recv_packet(timeout=5.0)
        if resp is None:
            await self._close_locked()
            raise ConnectionError("BIND response timeout")
        # 서버가 BIND 직후 추가 패킷을 흘릴 수 있어 짧게 비움
        await self._drain_extra(0.2)

    @staticmethod
    def _control_packet(body32: bytes) -> bytes:
        return _header(MSG_CONTROL, 32) + body32

    @classmethod
    def _info_packet(cls, dev_type: int, dev_idx: int) -> bytes:
        body = bytearray(32)
        body[12] = dev_type
        body[13] = dev_idx
        struct.pack_into("<I", body, 24, 4)
        return cls._control_packet(bytes(body))

    @classmethod
    def _power_packet(cls, ch: int, dev_type: int, dev_idx: int, on_off: bool) -> bytes:
        body = bytearray(32)
        body[12] = dev_type
        body[13] = dev_idx
        body[14] = 0x01
        struct.pack_into("<I", body, 24, 4)
        if dev_type in (1, 3, 6, 8):
            mask = 1 << ((ch - 1) % 8)
            if 0 <= ch < 8:
                body[16] = mask
                body[17] = mask if on_off else 0
            elif 8 <= ch < 16:
                body[18] = mask
                body[19] = mask if on_off else 0
        elif dev_type in (2, 4, 7):
            body[15] = 1 if on_off else 0
        return cls._control_packet(bytes(body))

    @classmethod
    def _mode_packet(cls, dev_type: int, dev_idx: int, mode: int) -> bytes:
        body = bytearray(32)
        body[12] = dev_type
        body[13] = dev_idx
        body[14] = 0x02
        body[15] = mode & 0xFF
        struct.pack_into("<I", body, 24, 4)
        return cls._control_packet(bytes(body))

    @classmethod
    def _temp_packet(cls, dev_type: int, dev_idx: int, temp: int) -> bytes:
        body = bytearray(32)
        body[12] = dev_type
        body[13] = dev_idx
        body[14] = 0x10
        body[19] = int(temp) & 0xFF
        struct.pack_into("<I", body, 24, 4)
        return cls._control_packet(bytes(body))

    async def _send_and_collect(self, pkt: bytes, expected_key=None, timeout: float = 2.0):
        """재접속 1회 허용하며 패킷 전송 후 응답 수신."""
        if self.paused:
            _LOGGER.debug("Kocom paused; skipping packet send")
            return None
        for attempt in range(2):
            try:
                await self._ensure_connected_locked()
                self._writer.write(pkt)
                await self._writer.drain()
                deadline = asyncio.get_event_loop().time() + timeout
                while True:
                    rem = deadline - asyncio.get_event_loop().time()
                    if rem <= 0:
                        return None
                    resp = await self._recv_packet(timeout=rem)
                    if resp is None:
                        if self._writer is None:
                            raise ConnectionError("Socket closed")
                        return None
                    msg_type, body = resp
                    if expected_key is None:
                        return body
                    if len(body) > 19 and body[11] != 0xFF and (body[12], body[13]) == expected_key:
                        return body
            except Exception as err:
                _LOGGER.debug("Kocom send attempt %d failed: %s", attempt + 1, err)
                await self._close_locked()
                if attempt == 1:
                    raise
        return None

    async def fetch_states(self, devices):
        """devices: [(dev_type, dev_idx)] -> {(dev_type, dev_idx): body bytes}"""
        async with self._lock:
            states = dict(self._last_states)
            if self.paused:
                return states
            await self._ensure_connected_locked()
            # ALIVE 전송으로 세션 유지
            try:
                self._writer.write(_header(MSG_ALIVE, 0))
                await self._writer.drain()
                await self._drain_extra(0.1)
            except Exception:
                await self._close_locked()
                await self._ensure_connected_locked()

            for dt, di in devices:
                body = await self._send_and_collect(
                    self._info_packet(dt, di), expected_key=(dt, di), timeout=1.8
                )
                if body is not None:
                    states[(dt, di)] = body
                await asyncio.sleep(0.1)
            self._last_states = states
            return states

    async def set_power(self, ch: int, dev_type: int, dev_idx: int, on_off: bool):
        async with self._lock:
            body = await self._send_and_collect(
                self._power_packet(ch, dev_type, dev_idx, on_off),
                expected_key=(dev_type, dev_idx),
                timeout=1.5,
            )
            if body is not None:
                self._last_states[(dev_type, dev_idx)] = body
            return body

    async def set_mode(self, dev_type: int, dev_idx: int, mode: int):
        async with self._lock:
            body = await self._send_and_collect(
                self._mode_packet(dev_type, dev_idx, mode),
                expected_key=(dev_type, dev_idx),
                timeout=1.5,
            )
            if body is not None:
                self._last_states[(dev_type, dev_idx)] = body
            return body

    async def set_temp(self, dev_type: int, dev_idx: int, temp: int):
        async with self._lock:
            body = await self._send_and_collect(
                self._temp_packet(dev_type, dev_idx, temp),
                expected_key=(dev_type, dev_idx),
                timeout=1.5,
            )
            if body is not None:
                self._last_states[(dev_type, dev_idx)] = body
            return body

MSG_VISIT = 0x01100041  # EXMSG 65
MSG_VISIT_ACK = 0x01100042  # EXMSG 66


def _euc(raw: bytes) -> str:
    return raw.split(b"\x00")[0].decode("euc-kr", errors="ignore").strip()


async def _fetch_visit(self, page: int = 1):
    """방문자 목록 조회. 반환: (index, [파일명...]) 또는 None."""
    async with self._lock:
        if self.paused:
            return None
        body = struct.pack("<ii", page, 50)
        pkt = _header(MSG_VISIT, len(body)) + body
        for attempt in range(2):
            try:
                await self._ensure_connected_locked()
                self._writer.write(pkt)
                await self._writer.drain()
                deadline = asyncio.get_event_loop().time() + 4.0
                while True:
                    rem = deadline - asyncio.get_event_loop().time()
                    if rem <= 0:
                        return None
                    resp = await self._recv_packet(timeout=rem)
                    if resp is None:
                        return None
                    msg_type, ack = resp
                    if msg_type == MSG_VISIT_ACK and len(ack) >= 96:
                        index = _euc(ack[16:56])
                        count = struct.unpack_from("<i", ack, 8)[0]
                        files = []
                        for i in range(min(count, 50)):
                            off = 56 + i * 40
                            if off + 40 <= len(ack):
                                name = _euc(ack[off:off + 40])
                                if name:
                                    files.append(name)
                        return index, files
            except Exception as err:
                _LOGGER.debug("Kocom visit attempt %d failed: %s", attempt + 1, err)
                await self._close_locked()
                if attempt == 1:
                    return None
    return None


KocomClient.fetch_visit = _fetch_visit
