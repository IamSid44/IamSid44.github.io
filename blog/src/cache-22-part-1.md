---
title: Teaching sand to keep its promises
slug: cache-22-part-1
date: 2026-11-17
description: Where Cache-22 starts, and how a golden-model checker, a five-stage RV64I pipeline and precise exceptions were built on top of a course project.
series: Cache-22: building a processor, one headache at a time
part: 1
og_image: img/system.png
draft: false
---

## Welcome aboard

Somewhere inside your phone, a lump of very carefully arranged sand is doing an absurd number of tiny chores every second. It adds numbers, reads memory, decides where to go next, and makes a quiet promise: *whatever clever tricks I pull inside, the answer will be exactly what your program asked for.*

This series is about building one of those lumps of sand in simulation, and teaching it to keep that promise while it gets faster. The processor is called **Cache-22**.

It starts from a course project built in two steps. First, a single-cycle (sequential) 64-bit RISC-V core was built; it was then pipelined into five stages. Both versions support eight instructions. This series builds on top of that pipeline and extracts performance from it, one step at a time: verification infrastructure, the full RV64I instruction set, precise exceptions, caches, branch prediction, prefetching, and finally out-of-order and superscalar execution. By the end of Part 3, the core executes instructions out of order, up to two per cycle, behind two levels of cache.

We'll go one phase at a time.

<div class="callout callout-credit" markdown>

**Standing on the shoulders of giants.** Almost every idea in this series comes from Prof. Onur Mutlu's *Digital Design and Computer Architecture* (DDCA) lectures at ETH Zürich, Spring 2025. I watched each lecture before starting its phase, and the design follows them closely. The [course page](https://safari.ethz.ch/ddca/spring2025/doku.php?id=start), the [lecture playlist](https://www.youtube.com/playlist?list=PL5Q2soXY2Zi9Eo29LMgKVcaydS7V1zZW3) and [the channel](https://www.youtube.com/@OnurMutluLectures) are free, and they are the real course. Two textbooks filled the gaps: Patterson and Hennessy's *Computer Organization and Design: The Hardware/Software Interface, RISC-V Edition*, and Harris and Harris's *Digital Design and Computer Architecture, RISC-V Edition*.

</div>

![The whole machine: a core connected to a branch predictor, instruction and data caches, an optional second-level cache and memory, with a commit trace and cache logs written for the checks](img/system.svg)
*The complete system at the end of the series: the core, the branch predictor, the instruction and data caches, an optional second-level cache and main memory, together with the commit trace and cache event logs used for checking. Part 1 covers the core and the checks around it.*

One note before we start: everything in this series runs in simulation, and every result is a count of **clock cycles** from a run that also produced the correct answer.

## The plan

The project grew in eleven phases. Each one adds a single extension to the core or its memory system:

| Phase | What it adds | Covered in |
| ---: | --- | --- |
| 0 | Verification infrastructure: an assembler, a golden model, commit-trace comparison and random programs | Part 1 |
| 1 | The full RV64I instruction set on a new five-stage pipeline | Part 1 |
| 2 | Precise exceptions | Part 1 |
| 3 | Realistic memory latency, then instruction and data caches | [Part 2](../cache-22-part-2/) |
| 4 | Branch prediction | [Part 2](../cache-22-part-2/) |
| 5 | Prefetching | [Part 2](../cache-22-part-2/) |
| 6 | Out-of-order execution | [Part 2](../cache-22-part-2/) |
| 7 | Two instructions per cycle (superscalar) | [Part 2](../cache-22-part-2/) |
| 8 | Cache policies as parameters | [Part 3](../cache-22-part-3/) |
| 9 | A second cache level | [Part 3](../cache-22-part-3/) |
| 10 | Sweeps over every cache parameter | [Part 3](../cache-22-part-3/) |

## A few terms

- An **instruction** is one step of a program as the processor runs it: add two numbers, read memory, jump somewhere if two values are equal.
- A **bit** is a single 0 or 1; a **byte** is 8 bits. A **64-bit** processor works on numbers 64 bits wide.
- **Registers** are the processor's tiny, very fast storage: 32 of them here, each holding a 64-bit number. Think sticky notes on your desk. **Memory** is the filing cabinet across the room, read with **loads** and written with **stores**.
- The **program counter (pc)** is the address of the instruction being run: your finger on the current line of the recipe.
- The processor marches to a **clock**. Each tick is a **cycle**, and state only changes at a tick.
- **IPC (instructions per cycle)** is how many instructions finish per cycle on average. Same program, higher IPC, fewer cycles.
- **RISC-V** is an openly specified instruction set, a public contract for what every instruction means. Cache-22 implements **RV64I**, its 64-bit base: arithmetic, logic, shifts, loads, stores, branches and jumps.
- **RTL** is the hardware description itself, the SystemVerilog that describes the circuit. A **testbench** is the simulation harness wrapped around it: it loads a program, runs the clock and records what happens.
- A **kernel** is one of 21 small benchmark programs in the repo, each written so that one component visibly changes its cycle count.

## Where we start: the course project

Cache-22 began as a [course project](https://github.com/IamSid44/RISC-V-Processor) written in Verilog. It contains two cores that share the same building blocks.

**The sequential core** completes one whole instruction in each clock cycle. Its datapath is the classic single-cycle design: a 64-bit program counter, an instruction memory, a register file of 32 registers of 64 bits, a control unit that decodes the opcode, an immediate generator, an ALU with its own ALU-control block, a data memory, and the multiplexers that select the ALU's second operand, the value written back and the next pc. Two carry-lookahead adders compute pc + 4 and the branch target.

**The pipelined core** splits that datapath into five stages (fetch, decode, execute, memory, write back, described in Phase 1 below), with a pipeline register between each pair of stages, and handles the hazards that pipelining introduces:

- A **forwarding unit** routes a result from the EX/MEM or the MEM/WB pipeline register back to the ALU inputs. When both hold a value for the same register, EX/MEM takes priority, because it holds the younger instruction. Register `x0` is never forwarded.
- A second forwarding path, from MEM/WB to the data memory's write port, lets a store write a value loaded by the instruction directly ahead of it without waiting.
- A **hazard detection unit** stalls for one cycle when an instruction needs the result of the load directly ahead of it: it holds the pc and the IF/ID register and inserts a bubble into the next stage.
- **Branches are resolved in the execute stage.** Fetch continues sequentially, and a taken branch flushes the IF/ID and ID/EX registers.

Both cores support the same eight instructions: `add`, `sub`, `and`, `or`, `addi`, `ld`, `sd` and `beq`. The instruction memory is an array of bytes, from which four consecutive bytes form an instruction; the data memory is an array of 64-bit words. The test programs include a Fibonacci table, vector addition, the sum of the first N integers and a linear search, plus a set of programs that each exercise one pipeline hazard.

These are the fundamentals on which the rest of this series builds. For readers who want them in depth, the two textbooks in the credit box above cover this material thoroughly: chapter 4 of Patterson and Hennessy (the processor), and chapter 7 of Harris and Harris, which walks from a single-cycle core to a pipelined one.

Before changing anything, the first job was a small Python reference model of the two cores, and all their test programs were run on both the model and the hardware; they agreed in 31 out of 31 cases. Writing the model meant stating precisely what the hardware does, and that showed several design choices that differ from the standard RISC-V specification. Cache-22 targets standard RV64I, so its new core handles each of them differently; they are listed in a deep dive in Phase 1.

The first phase therefore adds no processor feature. It builds the means to check one.

## Phase 0: build the referee before the player

### The problem

Reading printed register values works for a short test. It does not scale to a processor full of clever shortcuts (the caches and prediction of Part 2) running thousands of programs, and it only catches the mistakes you already expect.

### The idea: a golden model and a commit trace

Write a second, much simpler implementation of the instruction set, and demand that the two agree on *everything*.

That reference is the **golden model**: a deliberately simple Python program that runs one instruction at a time, with no pipeline, no caches and no cleverness, so it's easy to trust. For every instruction it finishes, it writes one line to a **commit trace**: this pc, this instruction, this register got this value, this memory got this value. The hardware testbench writes the same file from the processor. A run passes only if the two traces are **identical, line for line**. (From Phase 8 on, memory must also hold exactly the same bytes at the end.)

A few real lines from `fib.S`, a test that fills a table with Fibonacci numbers. The full trace has 386 lines; only four are shown here, and `...` marks where instructions were skipped:

```text
C 0000000000000004 0a840413 x8=00000000000000a8
...
C 0000000000000020 005eb023 m[00000000000000a8,8]=0000000000000000
...
C 0000000000000034 ffc3c2e3
C 0000000000000018 00339e93 x29=0000000000000008
```

`C` means the instruction completed; then come the pc and the instruction. The first line puts the table's address into register `x8`. The second stores 8 bytes of zero there: fib(0). The third is a branch, which writes nothing, so the line ends early. The last two lines are consecutive, and you can tell the branch was taken only because the next pc jumps back to `0x18`, the top of the loop, instead of continuing at `0x38`.

<div class="callout callout-tip" markdown>

**Analogy.** Think of a cooking contest judged against the recipe. The judge doesn't care how many cooks you had or in what order they chopped the onions, only that every step happened, in order, and the plate is identical. Every speed trick in Parts 2 and 3 (caches, branch prediction, out-of-order execution) is a question of "how many cooks". The commit trace is the recipe.

</div>

This is the most important decision in the project. However complex the processor gets inside, it's held to the same file. A new feature never needs a new definition of "correct", only tests that stress it.

![How every run is checked: a program runs on the golden model and the RTL; commit traces and final memory must be identical, plus a cache model, checks inside the RTL, and a mutation check that plants bugs](img/verification.svg)
*The checking flow at the end of the project. Each program runs on the golden model and on the RTL; the two commit traces and final memory images must be identical, a cache model checks each cache's event log, and a mutation check plants bugs in the RTL to confirm the tests detect them. Part 1 introduces the golden model and the trace comparison; the remaining checks are described in Part 3.*

### The tricky bit: the right kind of random

Hand-written tests only find the bugs someone thought of, so a **random program generator** turns a **seed** (just a starting number) into a program of about 300 instructions (about 1,300 executed). It arrived together with the new core in Phase 1, but it belongs with the referee. Two requirements pull in different directions.

First, every program must be **valid**: it has to run to completion on the golden model, inside known memory, without faulting. The generator guarantees this by construction:

- **Addresses stay inside a data region and are aligned.** Loads and stores use a base register that points at a 512-byte scratch region, with an offset that is a multiple of the access size. Addresses computed from data values are masked into the region and aligned the same way, and data pointers are loaded from a read-only table that only points into it.
- **Every program terminates.** Branches and jumps in the body only skip forward. The two exceptions are the branch at the bottom of each loop, which counts a reserved register down from a small number (3 to 10), and the return from a small leaf function, which goes back to just after its call. The program ends with a store to the halt address.

Second, every program must **stress the pipeline**. Truly random instructions rarely depend on one another, and close dependencies are exactly what a pipeline gets wrong. So the generator is steered:

- **A small register pool.** Only eight working registers, and about half of all source operands are taken from the three most recently written ones. Most instructions therefore read a value produced one, two or three instructions earlier: exactly the distances that forwarding must cover.
- **Clustered patterns rather than single instructions.** The generator picks from a weighted table of short constructs: a load followed immediately by a use of the loaded value (as an operand, store data, an address or a branch operand); a store followed by a load of the same bytes, at the same or a different width; two writes to one register followed by a read; a branch on a value computed by the previous instruction; back-to-back branches; and `jalr` jumps whose target is computed one instruction earlier.
- **Instructions that must be discarded.** Taken branches and jumps are followed by stores and register writes that would visibly corrupt state if the pipeline failed to squash them.
- **Edge values.** Constants and immediates are drawn often from boundary cases such as 0, -1 and the largest and smallest 12-bit, 32-bit and 64-bit values.
- **Optional fault injection.** With `--traps`, the generator also installs a trap handler and mixes in faults: deliberately misaligned loads and stores, accesses outside memory, illegal instruction words, `ecall` and `ebreak`, invalid CSR accesses and misaligned jump targets. This mode is used from Phase 2 on.

The same seed always gives the same program, so any failure can be replayed exactly, and a seed that exposes a bug is kept as a permanent test.

### Testing the tests: a preview

A test suite that always passes proves nothing unless it *can* fail. So, starting in Phase 1, the **mutation check** plants one small, realistic bug in the processor (a forwarding path removed, a condition flipped), runs the tests, checks that something fails, and restores the code. Then the next bug. Any bug that slips through is a hole in the tests, filled before moving on. The list ended at 198 planted bugs, all caught. How the 52 that change no program's result are caught is covered in [Part 3](../cache-22-part-3/).

## Phase 1: the assembly line

### The problem

A single-cycle core does *everything* for one instruction between two clock ticks: fetch, decode, compute, touch memory, write the result. The clock must be slow enough for the slowest instruction, so every instruction pays for the slowest one, and most of the hardware sits idle most of the time.

### The idea: pipelining

Picture a car factory. One worker building a whole car is slow. Put five stations on an assembly line, each doing one step and passing the car on at every tick, and five cars are in progress at once. In the best case, a finished car rolls off every tick.

A **pipeline** does this with instructions. The work is split into five **stages**, with **pipeline registers** between them holding each instruction's state:

| Stage | What it does |
| --- | --- |
| **IF**, fetch | Read the instruction at the pc |
| **ID**, decode | Work out what it is; read its source registers |
| **EX**, execute | Compute in the **ALU** (arithmetic-logic unit): a sum, an address, or whether a branch is taken |
| **MEM**, memory | Loads and stores read or write memory |
| **WB**, write back | Write the result into the destination register |

Now the clock only waits for the slowest *stage*. Phase 1 builds this as a new core, written in SystemVerilog, that supports the whole of RV64I: every instruction is fully decoded, memory is byte-addressed and little-endian, and loads and stores of 1, 2, 4 and 8 bytes are supported.

<details markdown="1">
<summary>Deep dive: design choices of the original core and what changed</summary>

The course cores were built for eight instructions and their own test programs, and several of their choices follow from that scope. Cache-22 targets standard RV64I, so the new core makes different ones:

| Original core | Cache-22 |
| --- | --- |
| Branch target computed as pc + 2 × imm (the immediate already includes the low zero bit and is shifted again); the test programs are written to match | pc + imm, as the specification defines |
| Instruction bytes assembled big-endian | Little-endian |
| Data memory of 1,024 separate 64-bit words, indexed by the low address bits | Byte-addressed memory with 1-, 2-, 4- and 8-byte accesses |
| `funct3` decoded only for R-type; with one instruction per opcode elsewhere, the opcode was enough | Every field decoded for every instruction |
| Unknown opcodes behave as no-ops | Illegal-instruction exception (Phase 2) |
| Register file written on the falling clock edge, so a value written in a cycle can be read in the same cycle | Rising-edge only, with an internal write-to-read bypass |
| The testbench stops when it fetches an all-zero word | The program halts itself with a store to a memory-mapped register |

</details>

![The in-order core: five stages with forwarding back to EX, a redirect from EX that squashes two instructions, and a trap in MEM that squashes three](img/core_inorder.svg)
*Block diagram of the in-order core: the five stages, the forwarding paths back to EX, the redirect from EX that squashes the two younger instructions, and the trap path from MEM that squashes three. The branch predictor and caches shown are added in Part 2.*

A cycle-count simulation does not measure clock speed, so the faster clock is outside what this project can quantify. What it *can* measure is the other side of the bargain: cycles lost when instructions get in each other's way.

<details markdown="1">
<summary>Deep dive: the critical path, qualitatively</summary>

Nothing in this project was synthesised, so there are no timing numbers here; this is only a description of which logic is chained together in one cycle.

The longest chain sits in EX. Each source operand first passes through a forwarding multiplexer that chooses between the value read in ID, the result in EX/MEM and the value in MEM/WB. The selected operands then feed three things in parallel: the ALU, the branch comparator (equal, signed less-than, unsigned less-than), and the target adder, which for `jalr` adds the immediate to the forwarded register value. The comparison and the target decide the real next pc, which is compared with the pc fetch already moved on to; a mismatch drives the next-pc multiplexer and the squash signals of IF/ID and ID/EX, all before the next clock edge. Forwarding, comparison, target selection and next-pc selection in a single stage is the classic long path of a five-stage design, and it is the reason many designs resolve branches later or predict them.

</details>

### The tricky bit: hazards

When stations depend on each other, the line has trouble. These troubles are **hazards**.

**"I need a result that isn't in the register yet."** In `add x1, x2, x3` then `sub x4, x1, x5`, the `sub` reads `x1` in ID long before the `add` writes it in WB. The fix is **forwarding**: the result already exists *inside* the pipeline, so route it straight back to EX. The worker downstream hands the part back up the line instead of sending it via the warehouse. Cost: zero cycles.

<details markdown="1">
<summary>Deep dive: every forwarding path, and which one wins</summary>

An operand can reach EX in three ways besides the register file's stored value:

| Producer is... | It's in | Value comes from |
| --- | --- | --- |
| 1 instruction ahead | MEM | the ALU result in the EX/MEM register |
| 2 instructions ahead | WB | the write-back value (ALU result or loaded data) in the MEM/WB register |
| 3 instructions ahead | WB, while the consumer is in ID | the register file passes the value being written straight to its read port |

The forwarded value is used everywhere an operand is: the ALU inputs, the branch comparison, the `jalr` target and the data of a store.

If MEM and WB both hold a value for the same register, **MEM wins**: it holds the *younger* instruction (the one fetched later), whose value is the one the program means. `li t1, 1; li t1, 2; add t2, t1, t1` must give 4. Register `x0` is never forwarded: every match requires a destination other than `x0`, and the register file always reads `x0` as zero. "Forwarding priority reversed" is one of the planted bugs, and it gets caught.

</details>

**"The result doesn't exist yet at all."** A load gets its value only at the *end* of MEM. If the very next instruction needs it, forwarding can't help: the bread isn't out of the oven yet. The user waits one cycle in ID. This is the **load-use stall**, and an in-order pipeline can't avoid it.

<details markdown="1">
<summary>Deep dive: the load path and the load-use stall</summary>

A load computes its address in EX, reads memory in MEM, and its data is ready only at the end of MEM, when it is captured in the MEM/WB register. An instruction directly behind it would need that data at the start of its own EX, which is the same cycle the load spends in MEM: one cycle too early.

The check happens in ID. If the instruction in EX is a load (or a CSR read, whose value also appears only in MEM), its destination is not `x0`, and the instruction in ID reads that register as either source, the `stall` signal fires for one cycle. During that cycle:

- the pc and the IF/ID register hold their values, so the dependent instruction stays in ID and fetch does not advance;
- the ID/EX register is cleared, which sends a bubble into EX;
- the load moves on to MEM.

One cycle later the load is in WB, and the dependent instruction takes its value through the MEM/WB forwarding path. In Cache-22 this includes a store whose data comes from the load: store data is read in EX like any other operand, so that case also waits one cycle.

</details>

Here it is in the real simulation. Each row is a clock edge showing which pc is in each stage; `-` is an empty slot, a **bubble**. The load `ld t1, 0(s0)` is at `0x9c` and its user `addi t2, t1, 1` at `0xa0`:

```text
edge |    IF    ID    EX   MEM    WB | stall redirect flush
  41 |    a0    9c    98    94    90 |   0      0      0
  42 |    a4    a0    9c    98    94 |   1      0      0
  43 |    a4    a0     -    9c    98 |   0      0      0
  44 |    a8    a4    a0     -    9c |   0      0      0
  45 |    ac    a8    a4    a0     - |   0      0      0
```

At edge 42 the load is in EX and its user in ID, so `stall` fires. At 43 the user is *still* in ID and a bubble sits in EX. At 44 the load is in WB and the `addi` grabs its value by forwarding. The bubble drifts down and leaves the pipeline at 45.

**"Wait, we weren't supposed to go that way."** In Phase 1, fetch always continues at pc + 4, whatever the instruction. In effect, this is **static predict-not-taken**: every branch is assumed not taken. Whether a branch is actually taken, and where a jump goes, is known only in EX. By then fetch has already pulled in the next two instructions. If the branch is taken, or the instruction is a jump, both are on the wrong path and get thrown away (**flushed**). Cost: two cycles on every taken branch and every jump; a branch that is not taken costs nothing.

<details markdown="1">
<summary>Deep dive: branch handling in Phase 1</summary>

In EX, the core computes the real next pc of every instruction. For a branch, the comparator decides the condition from the forwarded operands, and the target is pc + imm. For `jal`, the target is pc + imm; for `jalr`, it is the forwarded `rs1` + imm with bit 0 cleared. Jumps are always taken.

Fetch has already moved on to pc + 4. If the real next pc differs, EX raises `redirect`: the pc is loaded with the correct target, and the two younger instructions, in IF/ID and ID/EX, are squashed. They have changed nothing, because no stage before MEM changes state.

| Instruction in EX | Real next pc | Cycles lost |
| --- | --- | ---: |
| Branch, not taken | pc + 4 | 0 |
| Branch, taken | pc + imm | 2 |
| `jal` / `jalr` | its target | 2 |

If a trap is taken in MEM in the same cycle, it wins over the redirect, because it belongs to an older instruction. In Part 2, a branch predictor replaces the fixed pc + 4 guess; the same comparison in EX then catches its mistakes.

</details>

### What we measured: one formula explains every cycle

The Phase 1 measurements use the in-order core with an ideal memory that answers in the same cycle, and with fetch following the predict-not-taken rule above. Under those conditions, every kernel's cycle count is given exactly by:

```text
cycles = instructions + 2 x (taken branches and jumps that commit) + load-use stalls + 4
```

Each term has one cause. With nothing in the way, one instruction completes per cycle. Each taken branch or jump costs the two squashed slots behind it, and each load-use stall costs one bubble. The final 4 is the time to fill the five-stage pipeline: the first instruction completes in cycle 5, so a straight-line program takes exactly its instruction count plus 4 cycles.

For `array_sum`, a kernel that sums an array, the run has 46,116 instructions, 4,606 committed taken branches and jumps, and no load-use stalls: 46,116 + 2 x 4,606 + 0 + 4 = **55,332** cycles, which equals the simulated count. The core's own redirect counter reports 4,607, because it also counts the final jump after the halting store: that jump reaches EX and redirects fetch, but the run ends when the store commits, so the jump itself never commits.

Across the kernels, IPC ranges from 0.5 to 0.9. **Control flow accounts for the largest loss**: `calls`, which consists of function calls and returns, spends 48% of its cycles on squashed instructions. **Load-use stalls account for less**, at most 13% of cycles (`stride_walk`).

The pipeline was checked against the golden model throughout: `hazards.S`, a directed test with 18 checks covering each forwarding path, stall and flush, and 1,000 random programs (1.28 million instructions) all produced identical traces, and the mutation check caught all 14 bugs planted at this stage.

Three limitations remain: the core cannot yet handle an instruction that *can't* run (next), memory answers instantly (no real memory does), and every taken branch costs two cycles.

## Phase 2: precise exceptions

### The problem

Sometimes an instruction can't do what it says: the word isn't a valid instruction, a load points where there's no memory, a jump lands on an address that isn't a multiple of 4, or the program asks for help on purpose with `ecall`. A processor must stop right there and hand control to a **trap handler**, code at a known address that can inspect the problem, fix or skip it, and return. That event is an **exception**; taking it is **trapping**.

On a pipeline that's harder than it sounds: five instructions are in flight, each at a different step.

### The idea: a ticket and a toll booth

An exception is **precise** when the handler sees a clean cut: every instruction *before* the faulting one has finished, and neither it nor anything *after* it has changed anything (the definition from DDCA lecture 13). Without a clean cut, the handler can't know the program's state or resume it.

Cache-22's rule fits in one sentence: **an exception is never acted on where it's found.** A stage that finds a problem writes it on a **ticket** that travels with the instruction, and disarms the instruction so it can't write a register, store, or branch. The trap is taken when the instruction reaches one fixed checkpoint, a **toll booth** on the line. Every car past the booth has paid and left; no car behind it has done anything that can't be undone.

At the booth, the processor records three facts in **control and status registers (CSRs)**: *where* (`mepc`, the faulting pc), *why* (`mcause`, a cause number) and *a detail* (`mtval`, such as the bad address). Then it **squashes** (throws away) every younger instruction behind it and jumps to the handler, whose address is held in the CSR `mtvec`. The instruction `mret` jumps back.

### The tricky bit: where's the toll booth?

Spoiler: the obvious answer is wrong.

The obvious answer is the last stage, WB, and that was the first plan. But **stores write memory in MEM**, one stage before the end. With the booth in WB, a store right behind the faulting instruction would be in MEM, *already writing memory*. No clean cut.

So the booth goes in **MEM**, the first stage that changes anything besides registers. When an instruction reaches MEM, every older one is in WB or gone, and every younger one is in IF, ID or EX, where nothing has changed yet. CSR reads and writes and `mret` happen in MEM too, so they all stay in program order without extra logic.

The real thing, from the test `precise.S`: an illegal instruction at `0x30` with a store `sd t1, 0(s0)` at `0x34` right behind it.

```text
edge |    IF    ID    EX   MEM    WB | stall redirect flush
  14 |    34    30    2c    28    24 |   0      0      0
  15 |    38    34    30    2c    28 |   0      0      0
  16 |    3c    38    34    30    2c |   0      0      1
  17 |   2d0     -     -     -    30 |   0      0      0
```

At edge 14 the illegal word is in ID and gets its ticket. At 16 it reaches MEM and `flush` fires, while the store is only in EX, having computed an address and nothing else. At 17 there are three bubbles and fetch is at `0x2d0`, the handler. The store never reaches MEM, so memory never sees it. In the commit trace, the illegal word gets a `T` line (trapped instead of completing), and after the handler returns there is **no line for `0x34` at all**.

<details markdown="1">
<summary>Deep dive: two faults in flight at once</summary>

Problems are found in different stages: an illegal instruction in ID, a bad load address in MEM. So a *younger* instruction's problem can be found *first*. Picture an older load that will fault in MEM, followed directly by an illegal word found faulty in ID a cycle earlier. Which traps first?

The older one, always. The younger one's problem just sits on its ticket until MEM. The load reaches the booth first, traps, and the flush squashes the illegal word with everything else. After the handler returns, the illegal word is fetched again and traps on its own. `precise.S` checks exactly this. Tickets wait for the booth.

</details>

The directed test `traps.S` checks that each of its 20 traps reports the right address and cause, and `precise.S` makes 18 checks of what must **not** happen: a store, a register write and a CSR write right behind a faulting instruction must leave no trace. Of 1,000 random programs, 500 used the generator's fault-injection mode; together they executed 1.74 million instructions and 47,035 traps, all matching the golden model, and the mutation check grew to 30 planted bugs (for example, a trap that doesn't squash the instruction behind it), all caught. The golden model also needed one fix in this phase: it had been reporting its `minstret` register as its instruction count, which gave the test harness a wrong time limit for programs that wrote that register.

<div class="callout callout-warn" markdown>

**Pitfall.** A pipeline can get the final answer right and still be imprecise (say, a leaked store that writes the value already there). Hence the checks of what must *not* happen, and a handler in the random programs that folds `mcause`, `mtval` and `mepc` into a checksum.

</div>

### What we measured

A trap costs 3 cycles. Why 3, when a branch costs 2? A branch is decided in EX with two younger instructions behind it; a trap is taken in MEM, one stage later, with three. One stage later, one more wasted slot.

None of the kernels trap, so every cycle count is identical to Phase 1. This phase adds correctness rather than speed: the processor can now stop cleanly when an instruction cannot complete.

## What's next: the memory wall

Part 1 has built a referee that defines "correct" once, a pipeline whose every cycle can be accounted for, and exceptions with a clean cut.

So far, though, memory has answered in the *same cycle* it was asked, and no real memory does that. In Part 2, every memory access takes ten cycles, and every kernel becomes about ten times slower, whatever it does, because every single instruction has to be fetched from memory. The pipeline is starved for instructions. (The cure, it turns out, is not a cleverer core.)

How caches, branch prediction, prefetching and an out-of-order core recover most of that time is the subject of [Part 2: The need for speed](../cache-22-part-2/).

**If you only remember one thing:** before you make a processor fast, build the thing that tells you it's *right*. Every clever trick after that is a question of "how many cooks"; the recipe never changes.

---

The code, the tools and every number in this post are at [github.com/IamSid44/Cache-22](https://github.com/IamSid44/Cache-22).
