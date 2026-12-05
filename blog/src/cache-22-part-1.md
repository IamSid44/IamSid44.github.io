---
title: Teaching sand to keep its promises
slug: cache-22-part-1
date: 2026-11-17
description: How a quirky course project became a RISC-V core with a golden-model referee, a five-stage pipeline and precise exceptions.
series: Cache-22: building a processor, one headache at a time
part: 1
og_image: img/system.png
draft: false
---

## Welcome aboard

Somewhere inside your phone, a lump of very carefully arranged sand is doing an absurd number of tiny chores every second. It adds numbers, reads memory, decides where to go next, and makes a quiet promise: *whatever clever tricks I pull inside, the answer will be exactly what your program asked for.*

This series is about building one of those lumps of sand from scratch (in simulation) and teaching it to keep that promise while it gets faster and faster. The processor is called **Cache-22**. It starts as a small student core that knows eight instructions, and by the end of Part 3 it is an out-of-order core running two instructions per cycle behind two levels of cache.

So let's embark on a fascinating journey and uncover what this beast of a processor does: the same tricks that let the chips around you run pretty much everything today. We'll go one phase at a time, in the order it was built.

<div class="callout callout-credit" markdown>

**Standing on the shoulders of giants.** Almost every idea in this series comes from Prof. Onur Mutlu's *Digital Design and Computer Architecture* (DDCA) lectures at ETH Zürich, Spring 2025. I watched each lecture before starting its phase, and the design follows them closely. The [course page](https://safari.ethz.ch/ddca/spring2025/doku.php?id=start), the [lecture playlist](https://www.youtube.com/playlist?list=PL5Q2soXY2Zi9Eo29LMgKVcaydS7V1zZW3) and [the channel](https://www.youtube.com/@OnurMutluLectures) are free, and they are the real course. Two textbooks filled the gaps: Patterson and Hennessy's *Computer Organization and Design: The Hardware/Software Interface, RISC-V Edition*, and Harris and Harris's *Digital Design and Computer Architecture, RISC-V Edition*.

</div>

![The whole machine: a core connected to a branch predictor, instruction and data caches, an optional second-level cache and memory, with a commit trace and cache logs written for the checks](img/system.svg)
*Where we're headed. Part 1 builds the core in the middle and the checks around it.*

One note on honesty. Cache-22 is written in SystemVerilog and runs in a simulator (Icarus Verilog). It was never turned into a real chip, so nothing here says how fast its clock could tick or how big it would be. Every result is a count of **clock cycles**, and a count only counts if the run also produced exactly the right answer.

## A love letter to the DDCA lectures

It cannot be stressed enough: **this project exists because of Prof. Onur Mutlu's lectures.** I think of them as godly resources, and I don't say that lightly. Why they're so good for a beginner:

- **They explain *why* as carefully as *how*.** You don't just learn that a pipeline forwards results; you learn what breaks without forwarding and what the alternatives would cost.
- **They give you definitions you can build from.** The definition of a precise exception in Phase 2 comes straight from lecture 13, and so does the reorder buffer of Part 2's out-of-order core. The 2-bit branch counter comes from lecture 15b, the accuracy, coverage and timeliness of prefetching from 23c, and the cache policies of Part 3 from 22 and 23a.
- **They're free.** Slides, readings and exercises on the course page, every video on YouTube. An extraordinary gift.

The links:

- 📚 Course page: <https://safari.ethz.ch/ddca/spring2025/doku.php?id=start>
- 📺 Spring 2025 playlist: <https://www.youtube.com/playlist?list=PL5Q2soXY2Zi9Eo29LMgKVcaydS7V1zZW3>
- 🎓 All of Prof. Mutlu's lectures: <https://www.youtube.com/@OnurMutluLectures>

Want to follow along? Here's the map I used: the lectures (Spring 2025 numbering) watched before each phase, and where that phase shows up in this series.

| Phase | What gets built | DDCA lectures | In this series |
| ---: | --- | --- | --- |
| 0 | The referee: assembler, golden model, tests | 5b, 6 | Part 1 |
| 1 | A five-stage pipeline for all of RV64I | 10, 11, 12 | Part 1 |
| 2 | Precise exceptions | 13 | Part 1 |
| 3 | Slow memory, then caches | 20b, 21, 22, 23a | [Part 2](../cache-22-part-2/) |
| 4 | Branch prediction | 15b | [Part 2](../cache-22-part-2/) |
| 5 | Prefetching | 23c, 25a | [Part 2](../cache-22-part-2/) |
| 6 | Out-of-order execution | 13, 14, 15c | [Part 2](../cache-22-part-2/) |
| 7 | Two instructions per cycle | 15a | [Part 2](../cache-22-part-2/) |
| 8 | Cache policies as parameters | 22, 23a | [Part 3](../cache-22-part-3/) |
| 9 | A second cache level | 21, 23a, 23b | [Part 3](../cache-22-part-3/) |
| 10 | Sweeping every cache parameter | 22, 23a | [Part 3](../cache-22-part-3/) |

Yes, lecture 13 appears twice: Phase 2 uses it for precise exceptions, Phase 6 comes back for its reorder buffer.

The two textbooks are wonderful companions: David A. Patterson and John L. Hennessy, *Computer Organization and Design: The Hardware/Software Interface, RISC-V Edition* (its chapter 4, the processor, is basically this post), and Sarah L. Harris and David Harris, *Digital Design and Computer Architecture, RISC-V Edition* (chapter 7 walks from a single-cycle core to a pipelined one).

If this series helps you, the lectures deserve most of the credit. These posts are only the lab notes.

## A few terms

- An **instruction** is one step of a program as the processor runs it: add two numbers, read memory, jump somewhere if two values are equal.
- A **bit** is a single 0 or 1; a **byte** is 8 bits. A **64-bit** processor works on numbers 64 bits wide.
- **Registers** are the processor's tiny, super-fast storage: 32 of them here, each holding a 64-bit number. Think sticky notes on your desk. **Memory** is the filing cabinet across the room, read with **loads** and written with **stores**.
- The **program counter (pc)** is the address of the instruction being run: your finger on the current line of the recipe.
- The processor marches to a **clock**. Each tick is a **cycle**, and state only changes at a tick.
- **IPC (instructions per cycle)** is how many instructions finish per cycle on average. Same program, higher IPC, fewer cycles.
- **RISC-V** is an openly specified instruction set, a public contract for what every instruction means. Cache-22 implements **RV64I**, its 64-bit base: arithmetic, logic, shifts, loads, stores, branches and jumps.
- **RTL** is the hardware description itself, the SystemVerilog that describes the circuit. A **testbench** is the simulation harness wrapped around it: it loads a program, runs the clock and records what happens.
- A **kernel** is one of 21 small benchmark programs in the repo, each written so that one component visibly changes its cycle count.

## Where it all started: a course project with *personality*

Cache-22 began as a [course project](https://github.com/IamSid44/RISC-V-Processor): two little processors in Verilog. One was **single-cycle** (one whole instruction per long clock tick); the other had five stages. Both knew exactly eight instructions: `add`, `sub`, `and`, `or`, `addi`, `ld`, `sd` and `beq`. They were tested the classic way: run a program, print the registers, squint, nod.

Before changing anything, the first job was a small Python model of the two cores, and all their test programs ran on both. 31 out of 31 agreed. Great news! Except that writing a model forces you to pin down *exactly* what the hardware does, and that turned up nine places where it wasn't standard RISC-V. Highlights from the blooper reel:

- **Branches went twice as far as they should.** The offset was shifted once when it was built and *again* before the add, so a branch went to `pc + 2 x offset`. The test programs had quietly halved their offsets to compensate. Two wrongs, one passing test.
- **Instructions were stored backwards**: most-significant byte first (big-endian). RISC-V is little-endian.
- **Every "immediate" instruction (one with a constant built into it) was secretly `addi`.** The bits that tell a shift from an add were ignored, so in one test `slli x3, x3, 4` (shift left by 4) cheerfully *added* 4. Every load was 64-bit and every branch was `beq`, too.
- **Memory had no bytes.** It was 1024 separate 64-bit words, so address 1 and address 2 didn't overlap at all.
- **Unknown instructions just... vanished**, silently becoming no-ops.

Nobody was careless. The tests and the design were written with the *same* assumptions, and nothing independent ever looked at the result. Mark your homework with your own answer key and you'll get full marks every time.

So the first phase didn't add a single processor feature.

## Phase 0: build the referee before the player

### The problem

"Print the registers and read them" works for ten lines. It doesn't work for a processor full of clever shortcuts (the caches and guessing tricks of Part 2) running thousands of programs, and it only catches the mistakes you already expect.

### The idea: a golden model and a commit trace

Write a second, much simpler implementation of the instruction set, and demand that the two agree on *everything*.

That reference is the **golden model** ([`tools/rvsim.py`](https://github.com/IamSid44/Cache-22/blob/main/tools/rvsim.py)): a deliberately boring Python program that runs one instruction at a time, with no pipeline, no caches and no cleverness, so it's easy to trust. For every instruction it finishes, it writes one line to a **commit trace**: this pc, this instruction, this register got this value, this memory got this value. The hardware testbench writes the same file from the processor. A run passes only if the two traces are **identical, line for line**. (From Phase 8 on, memory must also hold exactly the same bytes at the end.)

Real lines from `fib.S`, a test that fills a table with Fibonacci numbers:

```text
C 0000000000000004 0a840413 x8=00000000000000a8
C 0000000000000020 005eb023 m[00000000000000a8,8]=0000000000000000
C 0000000000000034 ffc3c2e3
C 0000000000000018 00339e93 x29=0000000000000008
```

`C` means the instruction completed; then come the pc and the instruction. Line one puts the table's address into register `x8`. Line two stores 8 bytes of zero there: fib(0). Line three is a branch, which writes nothing, so the line ends early. You can only tell it was taken because the next pc jumps back to `0x18`, the top of the loop.

<div class="callout callout-tip" markdown>

🧠 **Intuition: a cooking contest judged against the recipe.** The judge doesn't care how many cooks you had or in what order they chopped the onions, only that every step happened, in order, and the plate is identical. Every speed trick in Parts 2 and 3 (caches, branch prediction, out-of-order execution) is just "how many cooks". The commit trace is the recipe.

</div>

This is the most important decision in the project. However wild the processor gets inside, it's held to the same file. A new feature never needs a new definition of "correct", only tests that stress it.

![How every run is checked: a program runs on the golden model and the RTL; commit traces and final memory must be identical, plus a cache model, checks inside the RTL, and a mutation check that plants bugs](img/verification.svg)
*How every run is checked by the end of the project. Part 1 builds the golden model and the trace check; the memory-image check, the cache model and the checks inside the RTL arrive in Part 3, which is also where the mutation check gets its big moment.*

### The tricky bit: the right kind of random

Hand-written tests only find the bugs someone thought of, so a **random program generator** ([`tools/rvgen.py`](https://github.com/IamSid44/Cache-22/blob/main/tools/rvgen.py)) turns a **seed** (just a starting number) into a program of about 300 instructions (about 1,300 executed). But truly random instructions rarely bump into each other, and bumping into each other is exactly what a pipeline gets wrong. So the generator plays dirty: it uses only **eight** working registers so neighbours depend on each other, puts loads right before their users, and hides stores and register writes behind taken branches, where they must be thrown away. Same seed, same program, so any failure can be replayed forever.

### Who referees the referee?

During Phase 2, four random programs appeared to hang the processor. The processor was fine. The *golden model* was reporting the wrong instruction count for programs that wrote one particular counter register (`minstret`), which handed the harness a nonsensical time limit. Fixed, with a unit test. The referee is code too, and code has bugs.

### Testing the tests: a teaser

A test suite that always passes proves nothing unless it *can* fail. So, starting in Phase 1, the **mutation check** ([`tools/mutation.py`](https://github.com/IamSid44/Cache-22/blob/main/tools/mutation.py)) plants one small, realistic bug in the processor (a forwarding path removed, a condition flipped), runs the tests, checks that something fails, and restores the code. Then the next bug. Any bug that slips through is a hole in the tests, filled before moving on. The list ended at 198 planted bugs, all caught, and how you catch the 52 that change no program's result at all is a story for [Part 3](../cache-22-part-3/).

![How the project grew: lines of RTL, lines of checking code, planted bugs and test programs at the end of each phase](img/growth.svg)
*How the project grew. By the end, the code that checks the design is more than twice the size of the design itself. Not an accident.*

<div class="callout callout-watch" markdown>

📺 **Watch:** DDCA lectures **5b** and **6**, mapped to Phase 0. To read: Harris and Harris on hardware description languages and testbenches, and Patterson and Hennessy chapter 2 on how RISC-V instructions are encoded.

</div>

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

Now the clock only waits for the slowest *stage*. Phase 1 builds this as a brand-new core for all of RV64I and fixes the course project's quirks on the way: offsets added once, little-endian bytes, byte-addressed memory, every instruction fully decoded.

![The in-order core: five stages with forwarding back to EX, a redirect from EX that squashes two instructions, and a trap in MEM that squashes three](img/core_inorder.svg)
*The in-order core. Ignore the branch predictor and caches for now; they arrive in Part 2.*

We can't measure the faster clock (no real chip, remember). What we *can* measure is the other side of the bargain: cycles lost when instructions get in each other's way.

### The tricky bit: hazards

When stations depend on each other, the line has trouble. These troubles are **hazards**.

**"I need a result that isn't in the register yet."** In `add x1, x2, x3` then `sub x4, x1, x5`, the `sub` reads `x1` in ID long before the `add` writes it in WB. The fix is **forwarding**: the result already exists *inside* the pipeline, so route it straight back to EX. The worker downstream hands the part back up the line instead of sending it via the warehouse. Cost: zero cycles.

<details markdown="1">
<summary>Deep dive: the three ways an operand reaches EX</summary>

| Producer is... | It's in | Value comes from |
| --- | --- | --- |
| 1 instruction ahead | MEM | the ALU result in the EX/MEM register |
| 2 instructions ahead | WB | the write-back value in the MEM/WB register |
| 3 instructions ahead | being written by WB | the register file passes the write straight to its read port |

If MEM and WB both hold a value for the same register, **MEM wins**: it holds the *younger* instruction (the one fetched later), whose value is the one the program means. `li t1, 1; li t1, 2; add t2, t1, t1` must give 4. "Forwarding priority reversed" is one of the planted bugs, and it gets caught.

</details>

**"The result doesn't exist yet at all."** A load gets its value only at the *end* of MEM. If the very next instruction needs it, forwarding can't help: the bread isn't out of the oven yet. The user waits one cycle in ID. This is the **load-use stall**, and an in-order pipeline can't avoid it.

Here it is in the real simulation. Each row is a clock edge showing which pc is in each stage; `-` is an empty slot, a **bubble**. The load `ld t1, 0(s0)` is at `0x9c` and its user `addi t2, t1, 1` at `0xa0`:

```text
edge |    IF    ID    EX   MEM    WB | stall redirect flush
  41 |    a0    9c    98    94    90 |   0      0      0
  42 |    a4    a0    9c    98    94 |   1      0      0
  43 |    a4    a0     -    9c    98 |   0      0      0
  44 |    a8    a4    a0     -    9c |   0      0      0
  45 |    ac    a8    a4    a0     - |   0      0      0
```

At edge 42 the load is in EX and its user in ID, so `stall` fires. At 43 the user is *still* in ID and a bubble sits in EX. At 44 the load is in WB and the `addi` grabs its value by forwarding. The bubble drifts down and pops out at 45.

**"Wait, we weren't supposed to go that way."** Whether a branch is taken is known only in EX. By then fetch has already pulled in the next two instructions. If the branch is taken, both are on the wrong path and get thrown away (**flushed**). Cost: two cycles, on every taken branch and every jump.

### How we knew it worked

A directed test, `hazards.S`, has 18 checks, one per forwarding path, stall and flush. Then 1,000 random programs, 1.28 million instructions, all matching the golden trace. The mutation check started here with 14 planted bugs, all caught. Two early bugs (a load-use stall that ignored its second operand, and a reserved encoding not flagged as illegal) were at first caught *only* by random programs, so a directed check was added for each. The generator earning its keep on day one.

### What we measured: one formula explains every cycle

On a memory that answers instantly, every kernel's cycle count follows one formula:

```text
cycles = instructions + 2 x (taken branches and jumps) + load-use stalls
```

plus a couple of cycles to fill the pipeline. One instruction finishes per cycle when nothing goes wrong; each taken branch or jump costs its two flushed slots; each load-use stall costs one bubble.

Test it on `array_sum`, a kernel that walks an array adding it up: 46,116 instructions, 4,607 taken branches and jumps, 0 load-use stalls. Predicted: 46,116 + 2 x 4,607 + 0 = **55,330**. Simulated: **55,332**. The extra two are the pipeline filling at the start. Napkin maths and a cycle-accurate simulation, two cycles apart out of 55,332. That's the moment you start trusting a design.

The kernels run at between 0.5 and 0.9 IPC, and the formula shows where time goes. **Control flow is the big loss**: `calls`, made of function calls and returns, loses 48% of its cycles to flushes. **Load-use stalls are the smaller loss**, at most 13% (`stride_walk`).

What's left open: no way to handle an instruction that *can't* run (next!), a memory that answers instantly (no real one does), and two cycles lost on every taken branch.

<div class="callout callout-watch" markdown>

📺 **Watch:** DDCA lectures **10, 11 and 12**: lecture 10 alongside the instruction set, decoder and ALU, then 11 and 12 for the pipeline and its hazards. To read: Patterson and Hennessy chapter 4 and Harris and Harris chapter 7.

</div>

## Phase 2: precise exceptions

### The problem

Sometimes an instruction can't do what it says: the word isn't a valid instruction, a load points where there's no memory, a jump lands on an address that isn't a multiple of 4, or the program asks for help on purpose with `ecall`. The course project just carried on. A real processor must stop right there and hand control to a **trap handler**, code at a known address that can inspect the problem, fix or skip it, and return. That event is an **exception**; taking it is **trapping**.

On a pipeline that's harder than it sounds: five instructions are in flight, each at a different step.

### The idea: a ticket and a toll booth

An exception is **precise** when the handler sees a clean cut: every instruction *before* the faulting one has finished, and neither it nor anything *after* it has changed anything (the definition from DDCA lecture 13). Without a clean cut, the handler can't know the program's state or resume it.

Cache-22's rule fits in one sentence: **an exception is never acted on where it's found.** A stage that finds a problem writes it on a **ticket** that travels with the instruction, and disarms the instruction so it can't write a register, store, or branch. The trap is taken when the instruction reaches one fixed checkpoint, a **toll booth** on the line. Every car past the booth has paid and left; no car behind it has done anything that can't be undone.

At the booth, the processor records three facts in **control and status registers (CSRs)**: *where* (`mepc`, the faulting pc), *why* (`mcause`, a cause number) and *a detail* (`mtval`, such as the bad address). Then it **squashes** (throws away) every younger instruction behind it and jumps to the handler, whose address is held in the CSR `mtvec`. The instruction `mret` jumps back.

### The tricky bit: where's the toll booth?

Spoiler: the obvious answer is wrong.

The obvious answer is the last stage, WB, and that was the first plan. But **stores write memory in MEM**, one stage before the end. With the booth in WB, a store right behind the faulting instruction would be in MEM, *already writing memory*. No clean cut.

So the booth goes in **MEM**, the first stage that changes anything besides registers. When an instruction reaches MEM, every older one is in WB or gone, and every younger one is in IF, ID or EX, where nothing has changed yet. CSR reads and writes and `mret` happen in MEM too, so they all stay in program order for free.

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

### How we knew it worked

- `traps.S` checks that each exception reports the right address and cause: 20 traps.
- `precise.S` has 18 checks of what must **not** happen: a store, a register write and a CSR write right behind a faulting instruction must leave no trace.
- A new `--traps` mode for the generator adds a handler and faulting instructions. Of 1,000 random programs, 500 used it: 1.74 million instructions and 47,035 traps, all matching the golden model.
- The mutation check grew to 30 planted bugs (a trap that doesn't squash the instruction behind it, a faulting store that still writes...). All 30 caught.

<div class="callout callout-warn" markdown>

🐛 **Gotcha.** A pipeline can get the final answer right and still be imprecise (say, a leaked store that writes the value already there). Hence checks of what must *not* happen, and a handler that folds `mcause`, `mtval` and `mepc` into a checksum.

</div>

### What we measured

A trap costs 3 cycles. Why 3, when a branch costs 2? A branch is decided in EX with two younger instructions behind it; a trap is taken in MEM, one stage later, with three. One stage later, one more wasted slot.

And the kernels? None of them trap, so every cycle count is identical to Phase 1. This phase bought *correctness*, not speed, and that's fine. A fast processor that can't stop cleanly when something goes wrong isn't one you can trust.

<div class="callout callout-watch" markdown>

📺 **Watch:** DDCA lecture **13**. It covers precise exceptions *and* the reorder buffer; Phase 2 needs the first half, and Part 2 comes back for the second. To read: the exceptions section of Patterson and Hennessy chapter 4.

</div>

## What's next: the memory wall

Let's take stock: a referee that defines "correct" once, a pipeline whose every cycle we can explain, and exceptions with a clean cut. Not bad for sand that used to think every shift was an add.

But we've been cheating. Memory has been answering in the *same cycle* it was asked, and no real memory does that. In Part 2 we make every memory access take ten cycles, like a grown-up machine... and every kernel becomes about ten times slower, whatever it does, because every single instruction has to be fetched from memory. All that careful pipelining, and the assembly line is starved for parts. (The cure, it turns out, is not a cleverer core.)

How caches, branch prediction, prefetching and an out-of-order core claw all of that back is the story of [Part 2: The need for speed](../cache-22-part-2/).

**If you only remember one thing:** before you make a processor fast, build the thing that tells you it's *right*. Every clever trick after that is just "how many cooks"; the recipe never changes.

---

The code, the tools and every number in this post live at [github.com/IamSid44/Cache-22](https://github.com/IamSid44/Cache-22). Want to go deeper? There's a study guide that walks through the real code session by session, with commands to run and questions to check yourself: [docs/learn/00_START_HERE.md](https://github.com/IamSid44/Cache-22/blob/main/docs/learn/00_START_HERE.md). And once more, with feeling: go watch [Prof. Mutlu's lectures](https://www.youtube.com/playlist?list=PL5Q2soXY2Zi9Eo29LMgKVcaydS7V1zZW3).
