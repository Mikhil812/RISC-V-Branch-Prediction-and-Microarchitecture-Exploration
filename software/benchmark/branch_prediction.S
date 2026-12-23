
.include "software/instruction-tests/test-macros.S"

.section .init, "ax"
.align 2
.global entry

entry:
    li      s0, 20          # Outer loop: 20 iterations
    li      s1, 0           # Successful forward-branch counter
    li      s2, 0           # Successful not-taken counter

outer_loop:
    # Inner loop: branch taken 3 times, then not taken.
    li      t0, 0
    li      t1, 4

inner_loop:
    addi    t0, t0, 1
    blt     t0, t1, inner_loop

    # Forward branch: always taken.
    beq     zero, zero, forward_taken
    addi    s1, s1, 100     # Must be skipped

forward_taken:
    addi    s1, s1, 1

    # Forward branch: always not taken.
    bne     zero, zero, forward_not_taken
    addi    s2, s2, 1

forward_not_taken:
    # Outer backward branch.
    addi    s0, s0, -1
    bne     s0, zero, outer_loop

    # Verify execution.
    CHECK_EQ s1, 20, 601
    CHECK_EQ s2, 20, 602

    TEST_PASS
