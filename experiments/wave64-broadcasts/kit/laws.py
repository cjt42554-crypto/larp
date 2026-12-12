#!/usr/bin/env python3
"""Check algebraic implications over all 32-bit words, plus synchronization schedules.
No solver is linked into the translator. Uses the system Z3 SMT-LIB interface.
"""

from collections import deque
import ctypes as ct
import ctypes.util
import sys


def prove():
    # The leader is correct by induction. Variables u, v are its values. x and y
    # are the original results in any lane. b,c and h,k are bases here and there.
    base = "(set-logic QF_BV)\n" + "".join(
        f"(declare-const {n} (_ BitVec 32))\n" for n in "uvxybchk"
    )
    cases = []

    def check(label, facts, goal, satisfiable=False):
        cases.append((label, facts, goal, "sat" if satisfiable else "unsat"))

    def binary(op, x, y):
        if op in ("bvshl", "bvlshr"):
            y = f"(bvand {y} #x0000001f)"
        return f"({op} {x} {y})"

    def shifted(x, b, u, h):
        return f"(= {x} (bvadd {b} (bvsub {u} {h})))"

    plus = lambda x, y: binary("bvadd", x, y)
    minus = lambda x, y: binary("bvsub", x, y)
    wave = "(= y v)"
    offset = shifted("x", "b", "u", "h")
    for op in ("bvadd", "bvsub", "bvmul", "bvand", "bvor", "bvxor", "bvshl", "bvlshr"):
        check(
            "shared-" + op, ["(= x u)", wave], f"(= {binary(op, 'x', 'y')} {binary(op, 'u', 'v')})"
        )
    for label, expr in (
        ("shared-not", lambda x: f"(bvnot {x})"),
        (
            "shared-reverse",
            lambda x: (
                f"(concat {' '.join('((_ extract ' + str(i) + ' ' + str(i) + ') ' + x + ')' for i in range(32))})"
            ),
        ),
    ):
        check(label, ["(= x u)"], f"(= {expr('x')} {expr('u')})")
    for key, rule in (("exact", ["(= x b)", "(= u h)"]), ("shifted", [offset])):
        for op in ("bvadd", "bvsub"):
            check(
                key + "-" + op,
                rule + [wave],
                shifted(binary(op, "x", "y"), "b", binary(op, "u", "v"), "h"),
            )
        check(
            "reverse-" + key + "-add",
            rule + [wave],
            shifted(plus("y", "x"), "b", plus("v", "u"), "h"),
        )
    # Nonlocal nonlinearity, noncommutativity and using the wrong reaching base
    # must all have witnesses. A solver saying unsat here is a harness failure.
    check(
        "reject-reverse-sub",
        [offset, wave],
        shifted(minus("y", "x"), "b", minus("v", "u"), "h"),
        True,
    )
    check("reject-lane-xor", [offset, wave], shifted("(bvxor x y)", "b", "(bvxor u v)", "h"), True)
    check("reject-base-overwrite", [offset], shifted("x", "c", "u", "k"), True)
    check("reject-head-only", [], shifted("x", "b", "u", "h"), True)
    text = "(set-option :timeout 3000)\n" + base
    for _, facts, goal, _ in cases:
        text += (
            "(push 1)\n"
            + "".join(f"(assert {f})\n" for f in facts)
            + f"(assert (not {goal}))\n(check-sat)\n(pop 1)\n"
        )
    evaluated = text.replace(
        "(check-sat)",
        "(check-sat-using (then simplify solve-eqs (using-params simplify :som true) bit-blast sat))",
    )
    if "--smt" in sys.argv:
        print(evaluated, end="")
        return
    name = ct.util.find_library("z3")
    if not name:
        raise RuntimeError("Install libz3 or use --smt with a standalone solver.")
    lib = ct.CDLL(name)
    ptr = ct.c_void_p

    def call(fun, ret, *args):
        f = getattr(lib, "Z3_" + fun)
        f.argtypes = list(args)
        f.restype = ret
        return f

    print("Z3", call("get_full_version", ct.c_char_p)().decode())
    config = call("mk_config", ptr)()
    ctx = call("mk_context", ptr, ptr)(config)
    call("del_config", None, ptr)(config)
    try:
        results = (
            call("eval_smtlib2_string", ct.c_char_p, ptr, ct.c_char_p)(ctx, evaluated.encode())
            .decode()
            .split()
        )
    finally:
        call("del_context", None, ptr)(ctx)
    for (label, _, _, want), got in zip(cases, results, strict=True):
        assert got == want, (label, want, got)
        print(label, got)


def schedules(slots, rounds=8, readers=3):
    # One writer and several readers. The writer also consumes the publication.
    # Each reader waits at the rendezvous, then reads. Each writer step is
    # write -> rendezvous -> read. The writer may immediately start another step.
    start = (0, 0, (-1,) * slots, (0,) * (1 + readers))
    todo = deque([start])
    seen = {start}
    end = 0
    while todo:
        epoch, written, values, count = todo.popleft()
        moves = []
        if epoch < rounds and not written and count[0] == epoch:
            a = list(values)
            a[epoch % slots] = epoch
            moves.append((epoch, 1, tuple(a), count))
        if written and all(x == epoch for x in count):
            moves.append((epoch + 1, 0, values, count))
        for lane, x in enumerate(count):
            if x == epoch:
                continue
            assert x + 1 == epoch
            if values[x % slots] != x:
                return False, (epoch, lane, x, values)
            a = list(count)
            a[lane] += 1
            moves.append((epoch, written, values, tuple(a)))
        if not moves:
            assert epoch == rounds and min(count) == rounds
            end += 1
        for state in moves:
            if state not in seen:
                seen.add(state)
                todo.append(state)
    assert end > 0
    return True, len(seen)


if __name__ == "__main__":
    prove()
    if "--smt" not in sys.argv:
        for n in (1, 2):
            ok, data = schedules(n)
            assert ok == (n == 2)
            print("slots", n, "states" if ok else "counterexample", data)
