---
title: The need for speed
slug: cache-22-part-2
date: 2026-11-17
description: Caches, branch prediction, prefetching, an out-of-order core and two instructions per cycle: what each one really bought a RISC-V core.
series: Cache-22: building a processor, one headache at a time
part: 2
og_image: img/speedup.png
draft: false
---

## Previously, on Cache-22

In [Part 1](../cache-22-part-1/) we built a Python **golden model** whose **commit trace** (one line per finished instruction) the processor must match line for line, a five-stage **pipeline** (an assembly line with five instructions in progress at once) for **RV64I**, the 64-bit base RISC-V instruction set, and **precise exceptions**. Correct, tidy, and living in a fantasy: memory answered in the same cycle it was asked.

This part leaves the fantasy, gets knocked flat, and climbs back up with five tricks every modern processor uses.

<div class="callout callout-credit" markdown>

**Standing on the shoulders of giants.** Every idea in this part comes from Prof. Onur Mutlu's *Digital Design and Computer Architecture* (DDCA) lectures at ETH Zürich, Spring 2025: the caches, the 2-bit counter, the three ways to grade a prefetcher, Tomasulo's algorithm and the reorder buffer. I watched each lecture before starting its phase, and the design follows them. They're free: the [course page](https://safari.ethz.ch/ddca/spring2025/doku.php?id=start), the [Spring 2025 playlist](https://www.youtube.com/playlist?list=PL5Q2soXY2Zi9Eo29LMgKVcaydS7V1zZW3) and [the channel](https://www.youtube.com/@OnurMutluLectures). Two textbooks filled the gaps: Patterson and Hennessy's *Computer Organization and Design: The Hardware/Software Interface, RISC-V Edition*, and Harris and Harris's *Digital Design and Computer Architecture, RISC-V Edition*.

</div>

Quick vocabulary:

- A **cycle** is one clock tick. **IPC** (instructions per cycle) is how many instructions finish per cycle on average.
- A **kernel** is one of the repo's small benchmark programs, each built so one part of the machine visibly changes its cycle count.
- The five stages are fetch (**IF**), decode (**ID**), execute (**EX**, where the **ALU**, the arithmetic-logic unit, computes), memory (**MEM**) and write back (**WB**).
- When fetch has gone the wrong way, the instructions it pulled in are **flushed** (thrown away): two lost cycles on every taken branch and jump.

Everything is simulated, and a cycle count only counts if the run matched the golden model.

## Phase 3: the memory wall

### Oh no, this is devastating to performance: we are constrained by memory access!

Real memory is far slower than a processor, so in Phase 3 memory got honest: every transfer takes **10 cycles**. The pipeline fetches an instruction *from memory* every cycle, so the machine ran about **ten times slower**, whatever the program did. IPC fell from 0.5–0.9 to 0.06–0.09 on every kernel.

Our processor spends most of its life… waiting. Relatable. This gap between a fast processor and a slow memory is the **memory wall**.

### The idea: a bookshelf beside your desk

Programs have **locality**: what you used just now, you'll likely use again soon (**temporal**: a loop), and what's *next to* it too (**spatial**: an array read in order).

Picture a library. Main memory is the basement stacks: everything is there, but every trip is slow. A **cache** is a small bookshelf beside your desk holding copies of what you've been reading. Book on the shelf? A **hit**, answered in the same cycle. Not there? A **miss**: a trip downstairs, for the whole box rather than one page, since you'll probably want the neighbours. That box is a **line**: 32 bytes here, four 8-byte **doublewords** or eight instructions.

Cache-22 got two 1 KiB caches (32 lines each), one for instructions and one for data, since fetch and data access happen in the *same* cycle (lecture 22's reason for split caches). Each cache is divided into **sets**, and part of the address picks the one set a line may live in. The first cache is **direct-mapped**: one line per set.

<details markdown="1">
<summary>Deep dive: how an address picks its set (tag, index and offset)</summary>

The cache cuts each address into three fields:

- the **offset**: which byte inside the line;
- the **index**: which set the line must go in;
- the **tag**: everything left, stored with the line so the cache can tell apart lines that share a set.

With 32-byte lines (2⁵) and 32 sets (2⁵), that's 5 offset bits, 5 index bits, and the rest is tag. The study guide's example: the `conflict` kernel has an array `A` starting at `0x4000`, so `A[37]` sits at `0x4000 + 37 × 8 = 0x4128`:

```text
address 0x4128 = 0100 00|01 001|0 1000
                 tag      index  offset
tag    = 0b010000 = 0x10
index  = 0b01001  = 9        -> set 9
offset = 0b01000  = 8        -> byte 8 of the line, its second doubleword
```

`B[37]`, 4,096 bytes further on at `0x5128`, has the same index 9 and a different tag (`0x14`). Remember set 9.

</details>

![Inside the cache: an address is split into tag, set index and byte offset; the set's tags are compared; a hit answers in the same cycle, a miss chooses a victim and fetches the line, with optional victim buffer, write buffer and prefetcher](img/cache.svg)
*One cache module serves as both instruction and data cache. Phase 3 uses its plainest form; the prefetcher arrives in Phase 5, the two buffers in Part 3.*

### The tricky bit: what does a pipeline do while it waits?

On an **instruction miss**, fetch keeps asking and sends empty slots (**bubbles**) down the line while instructions already inside carry on. On a **data miss**, *every* stage freezes, so the forwarding paths of Part 1 (shortcuts that hand a fresh result straight to the next instruction) keep their values.

A store changes the line in the cache and marks it **dirty**: it must be written back to memory before it's thrown out, or the store is lost. A clean miss costs 12 cycles: memory's 10, plus one to start and one after the line arrives. To prove timing never changes a result, every program runs under **eight memory arrangements** (including a one-line cache and random memory delays) with identical commit traces.

<div class="callout callout-warn" markdown>

🐛 **Gotcha: the simulator covered for the bug.** The **mutation check** (Part 1's bug-planting tool) made the cache ignore its "this line is valid" bit, and no test noticed. Never-written storage holds `X` ("unknown") in simulation, and `X` never matches, so empty lines could never fake a hit. The cache testbench now fills the cache with plausible garbage first, like real memory cells.

</div>

### What we measured

The two caches make the machine **6.0x faster**. That's a **geometric mean** over the fifteen kernels: an average that multiplies ratios instead of adding them, so "2x faster" and "2x slower" cancel out fairly.

The instruction cache does most of it: each kernel's code fits in 1 KiB, so there are at most 9 instruction misses per run. The data cache helps as much as the access pattern allows:

| Kernel | What it does | Data misses |
| --- | --- | ---: |
| `array_sum` | Walks an array in order: one miss per line, then three hits | 25% |
| `list_walk` | Follows a linked list whose nodes are scattered | 50% |
| `stride_walk` | Reads one doubleword every 64 bytes, so no two reads share a line | 100% |
| `conflict` | Reads two small arrays alternately | 100% |

A lesson we kept from here on: **a miss rate doesn't say what the misses cost.** `array_sum` misses on a quarter of its accesses yet spends 52% of its cycles waiting.

### The `conflict` kernel, and a second way

`conflict`'s two arrays total 1 KiB, so they'd fit. But they sit exactly 4,096 bytes apart, so `A[i]` and `B[i]` always land in the same set and fight over its one slot: every read throws out the line the next read needs, and all 7,808 accesses miss. It's the A, B, A, B example of DDCA lecture 22, playing out in our own hardware.

The fix: same 1 KiB, half as many sets (16), each holding two lines (**ways**): a **2-way set-associative** cache. `conflict` drops to 32 misses (one per line, the first time) and runs **3.6x faster**. When a full set needs room, the line used longest ago goes: **LRU** (least recently used).

![The data cache, direct-mapped and with two ways: the share of data accesses that miss for each kernel; conflict falls from 100% to almost nothing, stride_walk stays at 100%](img/caches.svg)
*A second way rescues `conflict` and does nothing for `stride_walk`, which touches far more lines than 1 KiB can hold.*

Now squint at `sieve`. With two ways it misses slightly *more*: 886 against 865. Same size, half as many sets, so some lines that used to live apart now compete. Hold that thought. It's the seed of the project's name.

<div class="callout callout-watch" markdown>

📺 **Watch:** DDCA lectures **20b, 21, 22 and 23a**; lecture 22 has the A, B, A, B example. Reading: Patterson and Hennessy chapter 5 and Harris and Harris chapter 8, on memory systems.

</div>

## Phase 4: branch prediction

### The problem: guessing before you've looked

Fetch must pick the next **pc** (program counter, the address of the next instruction) in the same cycle it *starts* fetching the current one, before it knows it's a branch. It always guessed "the next one in memory", so every taken branch and jump cost two flushed cycles. `loop_nest`, three nested loops, ran at 0.67 IPC for that reason alone.

### The idea: the barista who knows the regulars

When the flat-white regular walks in, a good barista already has the milk steaming. If today they order tea, the flat white goes in the bin: a wrong guess costs time, never the wrong drink.

A **branch predictor** does this from the pc alone ("who just walked in"). Cache-22's is a **branch target buffer (BTB)**: a 64-entry table indexed by the pc, where each entry holds a tag, the address the branch went to last time, and a small counter saying whether it's usually taken. If the pc matches an entry whose counter says "taken", fetch continues at the stored target.

![The branch predictor: a 64-entry table indexed by low pc bits, each entry holding valid, tag, target and a 2-bit counter; the counter's four states from strongly not taken to strongly taken](img/predictor.svg)
*The branch target buffer and its 2-bit counter. A wrong answer costs cycles, never correctness.*

### Why two bits, not one

The counter counts up when the branch is taken and down when it isn't, stopping at 0 and 3, and predicts "taken" at 2 or 3. Why not just remember the last outcome (one bit)? Loops. A loop branch is taken many times, then not taken once at the exit. One bit flips at the exit, so it's wrong there *and* on the first iteration of the next run. Two bits only slip from 3 to 2, so the next run starts right: one miss per run instead of two, the (N-2)/N against (N-1)/N argument of DDCA lecture 15b.

### The tricky bit: the table can be wrong about *anything*

Two instructions can share an entry, so the BTB might claim an ordinary `add` is a taken branch. So for *every* instruction, EX computes the real next pc and compares it with the one fetch followed. One comparison catches a wrong direction, a wrong target and a branch that was never there, and a mismatch flushes the wrong path as in Part 1. The in-order core also **trains** the table in EX, with what really happened.

A "garbage mode" feeds in nonsense predictions, and the trace must not change. The catch: recovery hides every mistake, so a *bad* predictor passes every program, just slower. It gets its own testbench. (Bugs that never change a result star in [Part 3](../cache-22-part-3/).)

### What we measured

![Wrong guesses per 1,000 instructions for each kernel, with no predictor, a 1-bit last-outcome predictor and 2-bit counters](img/branch.svg)
*How often fetch goes the wrong way. Each wrong guess costs two cycles.*

- **Loops are nearly solved.** `loop_nest` falls from **4,607** wrong guesses to **160**, and from 0.67 to 0.98 IPC. The 160 are exactly the loop exits (144 inner runs, 12 middle, one outer) and three first encounters. A 1-bit counter has **314**, almost exactly twice as many. Theory, meet measurement.
- **Alternation is not.** `branch_alt` has a branch that flips between taken and not taken, 2,500 times. The 1-bit predictor gets every flip wrong (2,501 wrong guesses in the kernel); the 2-bit counter, half of them (1,252). Learning the pattern needs a predictor with history, left out of scope on purpose.
- **Jumps.** `calls` got all 9,601 jumps wrong before; the BTB leaves 1,611, nearly all returns from a function with two callers. IPC goes from 0.50 to 0.84.
- **Memory-bound kernels barely notice.** `array_sum` moves from 0.40 to just 0.43 IPC: its time goes to cache misses.

<div class="callout callout-watch" markdown>

📺 **Watch:** DDCA lecture **15b**: the BTB, the 2-bit counter and the loop argument above. Reading: the branch prediction material in Patterson and Hennessy chapter 4 and Harris and Harris chapter 7.

</div>

## Phase 5: prefetching

### The idea: put the next tray out early

`array_sum` misses once per line, in order, for its whole run, in a pattern so regular you could set your watch by it. Our barista, watching a customer work through the pastry case left to right, puts the next tray out *before* they get there. That's **prefetching**: fetching a line before the program asks. Two versions were built:

- **Next-line:** whenever line L is used, ask for line L + 1.
- **Stride:** a small table, indexed by the pc of each load or store, remembers that instruction's last address and the step since the one before (the **stride**). Once the same stride has repeated twice, it asks **four strides ahead**. A 2-bit confidence counter keeps it quiet until the pattern is real.

The prefetcher only *proposes*; the cache decides, so a prefetch can never change a result. But only one line can be on its way per cache, so a real miss can get stuck behind a useless prefetch. Remember that one.

### How do you grade a guess?

DDCA lecture 23c gives three measures, and the café makes them easy:

- **Accuracy:** of the pastries put out early, how many got eaten?
- **Coverage:** of all the times someone wanted a pastry, how often was one already out?
- **Timeliness:** of the ones eaten, how many were out *before* the customer reached the counter, not still in the oven?

### What we measured

![Cycles relative to no prefetching, for next-line and stride prefetchers, on the kernels that change by more than 3%](img/prefetch.svg)
*A gain where the pattern is learnable, a loss where it isn't. Below 1.00 is faster.*

- **Accurate is not the same as on time.** With next-line prefetching, `array_sum` drops from **4,608** data misses to **9**. Those prefetches are **99.8% accurate** and **0% timely**: the loop uses up a line about every 11 cycles and a line takes 12 to arrive, so a prefetch one line ahead is *always* still in the oven. It helps anyway (a short wait beats twelve cycles), and the stride prefetcher, asking four lines ahead, is 100% timely. `array_sum` goes from **0.43 to 0.74 IPC**.
- **A wrong prefetcher is worse than none.** `stride_walk` reads one doubleword every 64 bytes, so the next line is never wanted. Next-line fetches it anyway, 7,680 times at 0% accuracy, and the kernel gets **46% slower**: every real miss queues behind a useless fetch. The stride prefetcher learns the 64-byte step and goes from 0.23 to 0.31 IPC.
- **No pattern, no prefetch.** On `list_walk` each next address is stored *in* the data. Next-line is 7% accurate and costs 17%; the stride prefetcher issues nothing and costs nothing.

Being right is only half the job. The other half is being right *in time*.

One kind of waiting is left in plain view: in `miss_indep`, each iteration has one load that misses and eight instructions that don't depend on it, and the pipeline stops dead for every miss anyway.

<div class="callout callout-watch" markdown>

📺 **Watch:** DDCA lectures **23c** and **25a**, on prefetching; 23c defines accuracy, coverage and timeliness exactly as measured here.

</div>

## Phase 6: out-of-order execution

### The problem: one slow customer holds up the queue

The pipeline executes strictly in fetch order: when one instruction waits, everything behind it waits, *even work that doesn't depend on it*. Here's the heart of `miss_indep`:

```text
ld   t1, 0(t0)        # likely cache miss
add  s1, s1, t1       # the only user of the loaded value
addi a0, a0, 3        # 8 instructions that don't care about the load
addi a1, a1, 5
xori a2, a2, 0x55
...
```

The pipeline reaches the `add` and freezes. The eight instructions behind it could have run. They don't.

### Enter the hero of our story: the reorder buffer

The fix separates three questions the pipeline answers all at once. In what order do instructions *enter*? Program order. In what order do they *compute*? Whenever their inputs are ready. In what order do results become *official*? Program order again. Picture a restaurant kitchen:

| In the kitchen | In the processor |
| --- | --- |
| The waiter takes orders in arrival order and gives each a numbered ticket. | **Dispatch**: instructions enter in program order, each getting the next entry in the **reorder buffer (ROB)**. The entry's number is its **tag**. |
| A dish waiting on another cook's sauce sits on the rail with a note: "waiting for ticket 5". | A **reservation station (RS)** holds an instruction whose missing operand is a tag instead of a value. |
| Cooks make whatever dish has all its ingredients, oldest ticket first. | **Execute** out of order: the oldest *ready* station goes to the ALU. |
| Finished food goes on the pass and the ticket number is called. Anyone waiting for ticket 5 grabs it. | The **common data bus (CDB)** broadcasts each result with its tag. Waiting operands compare tags and capture the value. |
| Plates wait on the pass, and tables are served strictly in ticket order. | Results wait in the ROB. **Retirement** happens in order, from the ROB's head, and only then is the register file written. |

That's **Tomasulo's algorithm with a reorder buffer**, from DDCA lectures 13 to 15. The ROB is the hero because it lets the middle be chaos while the outside world, and the commit trace, sees a perfectly orderly program.

![The out-of-order core: fetch and rename in program order, reservation stations and a load/store queue executing out of order, results broadcast on the common data bus, and the reorder buffer retiring in program order](img/core_ooo.svg)
*In program order, out of order, in program order again. (Drawn in its two-wide form from Phase 7.)*

### Renaming: a register name is just a label

On entry, each source register is looked up in the **register alias table (RAT)**: either its value is already official, or the RAT names the tag that will produce it. Then the RAT is updated to say "the newest version of my destination comes from *my* tag".

Say `add a0, a1, a2` gets ROB entry 5, so the RAT says "a0 comes from tag 5". Then `sub a3, a0, a4` arrives and waits for tag 5. Then `li a0, 7` arrives and repoints the RAT at its own tag. Even if `li` finishes first, `sub` can't get confused: it's waiting for *tag 5*, not "whatever is in a0". The false dependences from reusing a register name disappear; only the true ones remain.

![The life of an instruction: dispatch, wait, execute, complete and retire, followed through an example where add a0 is in ROB entry 5 and sub reads a0 by waiting for tag 5 on the bus](img/ooo_life.svg)
*One number, the tag, links a producer to its consumers. Nothing is searched for by register name.*

### The tricky bit: memory can't be renamed

A store's memory address is only known once it's computed, so loads and stores follow a stricter rule (DDCA lecture 15c):

- A **store** writes memory only when it retires, so a store on a wrong path costs nothing to undo.
- A **load** may read the cache only once the address of **every older store** is known and none of them overlaps the bytes it reads. If one overlaps, the load waits until that store has retired, then reads the cache.

There's no shortcut handing a waiting store's value straight to the load (no store-to-load forwarding). It's the cautious end of the lecture's options: some loads wait longer than needed, and no load ever has to be redone.

### Recovery happens at the head

Only the instruction at the ROB head can change registers or memory, and only as it retires. So exceptions are precise almost for free: a fault is noted in the ROB entry, and when it reaches the head everything younger is thrown away, with nothing to undo. Wrong branch guesses take the same path, repaired when the branch *retires* rather than when it executes: simple and safe, at a price. The predictor is now trained at retirement too (the in-order core trained it in EX), so it only learns from instructions that really ran.

Same commit trace, so every existing test applied from day one, plus a two-entry ROB (everything full, nearly always) and 10,000 more random programs (17.5 million instructions).

<div class="callout callout-warn" markdown>

🐛 **Gotcha: the test that tested nothing.** A planted bug let a load overtake an older store whose address wasn't known yet, and nothing failed, although a directed test checked exactly that. It made the store's address "late" with a chain of additions, but on this core such a chain keeps pace with everything behind it. Only a cache miss makes a value late here, and checks built on one caught the bug.

</div>

### What we measured: the honest result

Same caches, predictor and prefetchers; only the core changes. Result: **1.03x faster** on average (geometric mean over the fifteen kernels, from the in-order machine to the 32-entry out-of-order core). Three percent, after all that machinery.

The biggest lesson of this part: the core still takes in **one** instruction per cycle and retires **one**, so it can never beat 1.00 IPC, and the pipeline already gets close whenever nothing stalls it. **Out-of-order execution removes waiting. It doesn't remove work.**

- **Where there's waiting to work around, it shines.** With the 16-entry ROB, `miss_indep` needs **26% fewer cycles** (51,836 down to 38,242; IPC 0.59 to 0.79). `list_walk` gains 22%.
- **Where there isn't, nothing changes.** Eight of the fifteen kernels are within 1%.
- **Late repairs cost.** `branch_alt` and `calls` are 6% slower: one extra cycle per wrong guess, 1,252 extra cycles for 1,253 wrong guesses in `branch_alt`.
- **Bigger isn't automatically better.** With 32 entries, `array_sum` is 12% *slower* than with 16: its loads run further ahead and fight the prefetcher for the single line the cache can have on its way.

The cliffhanger: `ilp_chains` and `dep_chain` are twins with the same instructions, arranged as four independent chains of arithmetic or as one long chain. On this core they take the same time to within 25 cycles. The core can *see* four things to do at once, but it has one ALU and one instruction in and out per cycle.

<div class="callout callout-watch" markdown>

📺 **Watch:** DDCA lectures **13** (precise exceptions and the reorder buffer), **14** (out-of-order execution, Tomasulo's algorithm) and **15c** (memory dependences between loads and stores). Reading: the end of Patterson and Hennessy chapter 4 and of Harris and Harris chapter 7.

</div>

## Phase 7: two instructions per cycle

### The idea: two of everything

One in and one out per cycle can never average more than one. So make every stage handle two: a **superscalar** core. In the kitchen: two orders at once, two cooks, two bells. It's not even a new core: the two-wide machine is the 32-entry out-of-order core with its `WIDTH` parameter changed from 1 to 2. Two instructions travelling together are a **pair**, the older one first.

### The tricky bit: what may the second one do?

Nearly all the work went into rules for the second instruction of a pair:

- **Fetch.** It comes from the same cache access as the first, so both must sit in the same 32-byte line. If the first is predicted to be a taken branch, the pair ends there.
- **Rename.** Both look up the RAT in the same cycle, before it knows about the first. If the second reads what the first writes, it waits for the first one's tag. If both write the same register, the RAT must end up pointing at the second.
- **Retire.** The second retires alongside the first only if all it does is write a register. Stores, exceptions and system instructions still retire one per cycle at the head, through the logic already verified in Phase 6.

That last rule is the design's best idea: everything delicate stays on the path that was already proven.

![Two instructions per cycle: what the second slot may do at fetch, rename, execute and retire, and when it has to stay behind](img/ooo_pair.svg)
*The second slot only ever does the easy thing. At width 1 it's never used: same RTL, one parameter.*

The checks: 35 sequences of interacting neighbours, each placed three ways in memory (105 checks, since pairing depends on where code lies), a ROB with room for exactly one pair, four properties checked every cycle, and every kernel at width 1 taking exactly its old cycle count.

### What we measured

![Instructions per cycle for each kernel on three cores on the same machine: in-order, out-of-order one wide, and out-of-order two wide, with a line at one instruction per cycle](img/cores.svg)
*Three cores, same caches, predictor and prefetchers. The line at 1.00 is the ceiling for any one-wide core.*

- **The ceiling breaks.** Eight of the fifteen kernels go above one instruction per cycle, and on average the two-wide core is **1.24x faster** than the one-wide one.
- **The twins finally separate.** `ilp_chains` needs 44% fewer cycles and reaches **1.79 IPC**. `dep_chain` needs 11% fewer and reaches **1.12**.
- **1.12 is the program's limit, not the processor's.** Each of `dep_chain`'s 16 operations needs the one before, so an iteration can't take fewer than 16 cycles at *any* width. It takes 16.03. Only the loop counter and branch run alongside: 18 / 16 = 1.12.
- **Same guesses.** Every kernel has exactly as many wrong guesses at both widths: the predictor learns from retired instructions in program order.
- **Memory-bound code doesn't move.** `code_walk`, too big for the instruction cache, takes the same 31,957 cycles at both widths.

Why does `ilp_chains` stop at 1.79, not near 2? *Where its loop sits in memory.* One `nop` (an instruction that does nothing) in front of the loop takes it to **1.99**.

<details markdown="1">
<summary>Deep dive: the one-nop experiment</summary>

The loop starts at the sixth word of its 32-byte cache line. A pair can't cross a line, and a predicted-taken branch ends one, so two words get fetched alone every iteration: ten fetches for 18 instructions.

Put one `nop` in front of the loop. That shifts it by one word, the closing branch lands in a pair's second slot, and an iteration needs nine fetches. Fetches fall from 15,017 to 13,518, cycles from 15,071 to 13,574, and IPC reaches 1.99.

The kernel was left as it is, because code placement mattering *this much* is worth seeing. The study guide has the commands to try it yourself.

</details>

<div class="callout callout-watch" markdown>

📺 **Watch:** DDCA lecture **15a**, on superscalar execution. Its two six-instruction examples, one reaching IPC 2 and one held to 1.2 by dependences, are the `ilp_chains`/`dep_chain` story in miniature. Reading: the multiple-issue and superscalar material at the end of the same two chapters.

</div>

## Where the machine stands

Time to add it up. Each bar is a geometric mean over the same fifteen kernels, against the pipeline with a 10-cycle memory and no caches.

![What each step bought: no caches 1.0x, plus caches 6.0x, plus a second way, branch predictor and prefetchers 9.2x, plus out-of-order execution 9.5x, plus two instructions per cycle 11.8x](img/speedup.svg)
*What each step bought, as a running total: 11.8x in all. The biggest jump is the very first one, and it isn't the clever core.*

**The memory system is worth more than everything done to the core.** Caches alone bought a factor of six. Out-of-order execution and the second slot *together* are worth 1.28x over the in-order pipeline on the same machine. Out-of-order alone is unimpressive, but it's what gives the second slot something to do: it looks past a waiting instruction for ready work.

<details markdown="1">
<summary>Deep dive: each step, kernel by kernel</summary>

Each step is cycles before divided by cycles after, over the same fifteen kernels (geometric mean, with the best and worst kernel):

| Step | Average gain | Largest | Smallest |
| --- | ---: | ---: | ---: |
| Caches in front of a 10-cycle memory | 6.0x | 10.5x (`dep_chain`) | 2.8x (`conflict`, which thrashes) |
| A second way, a branch predictor, prefetchers | 1.54x | 4.5x (`conflict`) | 1.1x (`list_walk`) |
| Out-of-order execution, one wide | 1.03x | 1.4x (`miss_indep`) | 0.89x (`array_sum`) |
| Two wide | 1.24x | 1.8x (`ilp_chains`) | 1.0x (`code_walk`) |
| **All together** | **11.8x** | 20.9x (`ilp_chains`) | 4.5x (`stride_walk`) |

</details>

That changed the project's direction. Instead of bolting on more parts, the rest of the build takes the cache apart and asks, for every decision inside it: which choice is better, and *when*?

## What's next: Catch-22

Remember `sieve`, missing more with two ways than with one? Not a fluke. In [Part 3](../cache-22-part-3/) every choice inside the cache becomes a dial, and we sweep them all. Adding ways can *add* misses, a second-level cache can evict the very line the program uses most, and we have to test a cache that throws out the wrong line yet still returns the right data.

The obvious fix backfires. Hence the name.

**If you only remember one thing:** a core can only go as fast as memory feeds it, so before you make the kitchen cleverer, get the ingredients onto the shelf beside the stove.

---

The code, the tools and every number in this post are at [github.com/IamSid44/Cache-22](https://github.com/IamSid44/Cache-22). Want to go deeper? There's a study guide with the real code for each phase, commands to run (the one-`nop` experiment included) and questions to check yourself: [docs/learn/00_START_HERE.md](https://github.com/IamSid44/Cache-22/blob/main/docs/learn/00_START_HERE.md). And if this made any of it click, the lectures will make all of it click: [Prof. Mutlu's DDCA playlist](https://www.youtube.com/playlist?list=PL5Q2soXY2Zi9Eo29LMgKVcaydS7V1zZW3).
