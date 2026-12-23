"""One block per returned planet. No game or coordinate access."""
from ctypes import byref, c_int, c_void_p, cast, sizeof, create_string_buffer
from struct import Struct

from ..integrations.calibration_progress import compute_driver

HEADER = Struct("<Qiiii")
RULE = Struct("<QQii")
LANES = 64
STRIDE = HEADER.size + LANES * RULE.size

# PTX is JIT-compiled by the installed driver. Each lane tests a masked
# predicate, saves the match for the breakdown and adds its signed weight.
_PROGRAM = b"""
.version 7.0
.target sm_75
.address_size 64
.visible .entry score_batch(.param .u64 rows) {
    .reg .b64 %rd<8>;
    .reg .b32 %r<12>;
    .reg .pred %p<3>;
    ld.param.u64 %rd0, [rows];
    mov.u32 %r0, %ctaid.x;
    mov.u32 %r1, %tid.x;
    mul.wide.u32 %rd1, %r0, 1560;
    add.u64 %rd1, %rd0, %rd1;
    mul.wide.u32 %rd2, %r1, 24;
    add.u64 %rd2, %rd1, %rd2;
    ld.global.u64 %rd3, [%rd1];
    ld.global.u64 %rd4, [%rd2+24];
    ld.global.u64 %rd5, [%rd2+32];
    ld.global.s32 %r2, [%rd2+40];
    and.b64 %rd6, %rd3, %rd4;
    setp.eq.u64 %p0, %rd6, %rd5;
    selp.u32 %r3, 1, 0, %p0;
    st.global.u32 [%rd2+44], %r3;
    selp.s32 %r4, %r2, 0, %p0;
    atom.global.add.s32 %r5, [%rd1+16], %r4;
    bar.sync 0;
    setp.ne.u32 %p1, %r1, 0;
    @%p1 ret;
    ld.global.s32 %r6, [%rd1+16];
    ld.global.s32 %r7, [%rd1+12];
    setp.ge.s32 %p2, %r6, %r7;
    selp.u32 %r8, 1, 0, %p2;
    st.global.u32 [%rd1+20], %r8;
    ret;
}
"""


class RuleDevice:
    """Owned by the survey worker; release even on partial initialization."""

    def __init__(self, ordinal):
        self.driver = compute_driver()
        self.context, self.module = c_void_p(), c_void_p()
        self.buffer, self.function = c_void_p(), c_void_p()
        try:
            dev = c_int()
            self._call("cuInit", 0)
            self._call("cuDeviceGet", byref(dev), ordinal)
            self._call("cuCtxCreate_v2", byref(self.context), 4, dev)
            self._call("cuModuleLoadData", byref(self.module), _PROGRAM)
            self._call("cuModuleGetFunction", byref(self.function), self.module, b"score_batch")
            self._call("cuMemAlloc_v2", byref(self.buffer), 8 * STRIDE)
            self.args = (c_void_p * 1)(cast(byref(self.buffer), c_void_p))
        except Exception:
            self.close()
            raise

    def _call(self, name, *args):
        result = getattr(self.driver, name)(*args)
        if result:
            raise OSError(name, result)

    def execute(self, rows):
        if not 1 <= len(rows) <= 8:
            raise ValueError("Invalid batch size")
        buf = create_string_buffer(len(rows) * STRIDE)
        for index, (flags, minimum, base, rules) in enumerate(rows):
            start = index * STRIDE
            if len(rules) > LANES or abs(base) + sum(abs(r[2]) for r in rules) >= 2**31:
                raise OverflowError()
            HEADER.pack_into(buf, start, flags, base, minimum, base, -1)
            for lane, rule in enumerate(rules, 1):
                RULE.pack_into(buf, start + lane * RULE.size, *rule, -1)
        self._call("cuMemcpyHtoD_v2", self.buffer, buf, sizeof(buf))
        self._call("cuLaunchKernel", self.function, len(rows), 1, 1, LANES, 1, 1,
                   0, None, self.args, None)
        self._call("cuMemcpyDtoH_v2", buf, self.buffer, sizeof(buf))
        result = []
        for index, (_, _, _, rules) in enumerate(rows):
            start = index * STRIDE
            score, passed = HEADER.unpack_from(buf, start)[-2:]
            matches = [RULE.unpack_from(buf, start + lane * RULE.size)[-1]
                       for lane in range(1, len(rules) + 1)]
            if passed not in (0, 1) or any(v not in (0, 1) for v in matches):
                raise RuntimeError("Incomplete rule batch")
            result.append((score, passed, matches))
        return result

    def close(self):
        if self.context:
            try:
                self.driver.cuCtxDestroy_v2(self.context)
            finally:
                self.context = None
