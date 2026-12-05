---
title: Catch-22: when the obvious fix backfires
slug: cache-22-part-3
date: 2026-11-17
description: Cache policies, a second-level cache and 903 sweep runs: when the obvious fix makes a processor slower, and how 198 planted bugs kept us honest.
series: Cache-22: building a processor, one headache at a time
part: 3
og_image: img/anomalies.png
draft: false
---

## Previously, on Cache-22

In [Part 1](../cache-22-part-1/) we taught sand to keep its promises: a five-stage pipeline for 64-bit RISC-V, a golden model to check it against, and precise exceptions. In [Part 2](../cache-22-part-2/) we chased speed, up to **11.8x** faster than the same pipeline with no caches. (That's a **geometric mean** over 15 kernels: an average that multiplies ratios instead of adding them, so "2x faster" and "2x slower" cancel out fairly.)

This part asks a sneakier question. A cache hides a dozen design choices. **Which option is actually best?** We expected to confirm the rules of thumb, and found the results that gave the project its name instead. In *Catch-22*, the obvious way out is blocked by the problem itself. Here, adding ways to a cache can add misses, and a second-level cache can throw out the very line the program loves most.

Let's open the cache up and go looking for catches.

<div class="callout callout-credit" markdown>

**Standing on the shoulders of giants.** This whole project follows Prof. Onur Mutlu's *Digital Design and Computer Architecture* (DDCA) lectures at ETH Zürich, Spring 2025. Each lecture was watched before its phase started, and the design follows them closely. They are free: the [course page](https://safari.ethz.ch/ddca/spring2025/doku.php?id=start), the [lecture playlist](https://www.youtube.com/playlist?list=PL5Q2soXY2Zi9Eo29LMgKVcaydS7V1zZW3) and [the channel](https://www.youtube.com/@OnurMutluLectures). Two textbooks backed them up: Patterson and Hennessy's *Computer Organization and Design: The Hardware/Software Interface, RISC-V Edition*, and Harris and Harris's *Digital Design and Computer Architecture, RISC-V Edition*.

</div>

## Cache vocabulary in sixty seconds

A **cache** is a small, fast memory beside the processor that keeps copies of recently used data: a bookshelf next to your desk, with the library (main memory) down the street. Data moves in **lines** of 32 bytes, whole books rather than single pages.

The shelf is split into **sets**, each with a few slots called **ways**. A line's address decides its set; within the set, any way will do. A **direct-mapped** cache has one way per set, a **4-way** cache four. Finding your line is a **hit**; not finding it is a **miss**, and a trip to the library.

Project words: the **RTL** is the processor's hardware description (SystemVerilog, run in a simulator). The **golden model** is a simple Python simulator that defines the right answer, and the **commit trace**, the list of every finished instruction and what it wrote, must match it line for line. **Kernels** are small hand-written benchmark programs. Every number is a count of **clock cycles** in simulation: no clock speed, no chip area.

## Phase 8: every choice becomes a knob

The Phase 3 cache made its choices without ever comparing them. Phase 8 turns each one into a parameter, so that two machines differ in **exactly one thing** and race on the same kernels.

**Who gets kicked off the shelf?** When a set is full, one line must leave: the **victim**. The rule that picks it is the **replacement policy**. We built four:

- **LRU (least recently used):** evict the line unused for longest. Return the book you haven't opened in ages.
- **FIFO (first in, first out):** evict the line that arrived first, however busy it is. Return the oldest book on the shelf, even if you read it this morning.
- **Random:** close your eyes and pick one. (The numbers come from a shift register that steps once per line brought in, so every "random" choice is repeatable.)
- **Pseudo-LRU:** a cheap approximation of LRU, with 3 bits per set in a little tree instead of a full ordering of four lines.

**What does a store do?** Two separate questions. On a hit, **write-back** changes only the cache and marks the line **dirty**, to be written to memory when it's evicted; **write-through** sends every store to memory as well. On a miss, **allocate** fetches the line and then writes it; **no-allocate** sends the store to memory and leaves the cache alone.

**Two helpers.** A **write buffer** is a short queue of writes heading for memory, like an outbox tray: drop the letter in, get back to work. It can also **merge** a new store into a queued write to the same line. A **victim buffer** (strictly, a Phase 9 addition) is four extra lines that hold what the cache just evicted, a recycling bin you can fish things back out of in one cycle.

The tricky bits are all about never losing a store: a read must not overtake a queued write to its line, a no-allocate store must not go around a line that's already on its way, and a line lives in the cache *or* the victim buffer, never both.

### The plot hole in our checking

Here's the problem the commit trace can't solve: **a cache that evicts the wrong line still returns the right data.** Only its speed is wrong. A broken LRU and a perfect one produce the same commit trace, because the trace has no idea what a miss is.

So we built a second reference that checks *decisions* instead of *results*. During simulation, every cache writes an **event log**, one line per decision, with no timing and no data:

```text
F r 4460 6e60 c      a line is brought in for a read; it replaces line 6e60, which is clean
R 4460               the line is requested from memory
I 4460               ... and installed
```

A small Python model, `tools/cachesim.py`, replays the log. *What the cache was asked* comes from the log; *what it decided* is checked: the right victim, dirty exactly when it should be, the right writes reaching memory in the right order.

Its first finds were two flaws that had never changed a result:

- **A hit and a new line arriving in the same set in the same cycle** left the hit line looking older than it was. That bug had lived in the Phase 3 cache all along, invisible with two ways, through five phases of tests.
- **An unknown address from an idle core** leaked into the replacement logic, after which the cache always evicted way 0. Every program still passed.

Our cache had been quietly lying about its age, and only the second reference noticed.

<div class="callout callout-tip" markdown>

🧠 **Intuition.** A test only sees what it compares. The commit trace compares *what* was computed; the event log compares *how*. Whenever "correct but slow" is a possible bug, you need a check that knows what "fast" was supposed to look like.

</div>

### What we measured

One machine: the in-order core, a 1 KiB data cache of 8 sets × 4 ways, and a memory 10 cycles away, on 19 kernels.

![Bar chart of cycles relative to LRU for FIFO, random and pseudo-LRU on four kernels; FIFO is 1.73 on lru_fifo, random 0.60 on ways_plus_one](img/policy_repl.svg)
*No policy is best everywhere: FIFO loses badly on lru_fifo, and LRU loses badly on ways_plus_one.*

**Most of the time, it doesn't matter.** Twelve of the nineteen kernels miss exactly as often under all four policies: they stream through memory, and whatever is evicted is never needed again. Over all nineteen, cycles relative to LRU are 1.03 for FIFO, 1.00 for random and 1.00 for pseudo-LRU.

**But two kernels were built to make the policies fight.**

- `lru_fifo` uses three lines constantly, plus a fourth slot for lines used once each. LRU keeps the busy three and misses on 25.4% of accesses. FIFO evicts them in turn, because they've been there longest: 62.7%, and **1.73 times the cycles**.
- `ways_plus_one` uses five lines in turn in a set that holds four. LRU always evicts exactly the line needed next and misses **4,005 times in 4,005 accesses**. Random misses 40.6% and needs **0.60** of the cycles. That's lecture 22's set-thrashing example, straight off the slide and into our hardware.

<details markdown="1">
<summary>Deep dive: why random misses about 40% on ways_plus_one</summary>

When random evicts, the line it throws out is equally likely to be needed 1, 2, 3 or 4 accesses later. So on average a miss comes every 2.5 accesses, and 1 / 2.5 is 40%. The measurement says 40.6%.

LRU always evicts the line used longest ago, which in this loop is precisely the next one. FIFO does the same: with no hits at all, "arrived first" and "used longest ago" are the same line.

</details>

**Stores are a story about waiting.**

- `store_hot` hammers two lines that never leave the cache. Write-back sends nothing to memory. Write-through sends 3,328 writes and takes **1.99 times** as long, because every store waits for memory. A four-entry write buffer brings that to 1.10, and merging to 1.00.
- The kicker: with merging, `store_hot` *still* sends 3,013 writes, in the same time as write-back. **What costs cycles is waiting, not the number of writes.** The outbox empties itself while the processor gets on with its life.
- `fill` writes a 16 KiB array end to end. Allocating reads all 1,026 lines only to overwrite them, so no-allocate should win. It doesn't: each of the 4,096 stores goes to memory alone, and the kernel is *slower* (1.14). Add merging, and the four stores to a line mostly leave as one write: **0.42** of the cycles. The textbook fix only worked once a second fix rescued it.

<div class="callout callout-watch" markdown>

📺 **Watch:** DDCA lectures **22** and **23a**: write-back versus write-through, allocate versus no-allocate, "evict an invalid block first", and the LRU thrashing example that became `ways_plus_one`. ([Playlist](https://www.youtube.com/playlist?list=PL5Q2soXY2Zi9Eo29LMgKVcaydS7V1zZW3))

</div>

## Phase 9: building a second floor

**The problem.** A first-level cache must answer in one cycle, which keeps it small. We made memory five times slower, **50 cycles per line**, and suddenly every miss really hurts.

**The idea.** A bigger, slower cache in between: the **L2**, 8 KiB, answering in 4 cycles, shared by the instruction and data caches (the two 1 KiB **L1s**). It's the very same cache module, used a third time. The library gets a storeroom in the basement: slower than your desk shelf, far faster than the walk down the street.

**The tricky bits.** Two caches now share one, so a small **arbiter** takes turns between them. Its first version had a loop of logic with no register in it: the simulator stopped advancing time altogether, and the test harness, which only limited *cycles*, waited... and waited. It now limits real time too. The cache model now watches all three caches, and two **invariants** (properties checked inside the design itself, every cycle) make sure an inclusive hierarchy really is inclusive and the arbiter never passes over a waiting cache twice.

### The staircase

![Line chart of cycles per load against working-set size: 1 up to 1 KiB, 7 up to 8 KiB, 59 beyond; without an L2 it jumps from 1 straight to 53](img/staircase.svg)
*A load costs 1, 7 or 59 cycles, depending on which level holds its data.*

The kernel `ws_walk` reads a block of memory of adjustable size, round and round. While the block fits the 1 KiB data cache, a load costs **1 cycle**. While it fits the 8 KiB L2, **7**. Beyond that, **59**. The steps sit exactly at the two cache sizes.

Lecture 21 gives the average access time of a hierarchy as `T1 = t1 + m1 × T2`: each level costs its own time, plus its miss rate times the cost of the level below. For loads, formula and measurement agree **to two decimal places** (1.00, 7.00, 59.00). A lecture slide and a simulator, shaking hands.

<details markdown="1">
<summary>Deep dive: where 1, 7 and 59 come from</summary>

- A hit in the L1: 1 cycle.
- A miss the L2 serves adds 6: 1 + 6 = 7.
- A miss the L2 also misses adds 52 more: 7 + 52 = 59.
- With no L2, a miss goes straight to memory: 53.

The hierarchy testbench checks both penalties directly. For stores the formula leaves out the write-backs of dirty victims; adding those brings every kernel within 0.11 of a cycle.

</details>

**What it bought:** over all 21 kernels, **0.57** of the cycles of the L1-only machine (geometric mean), with `list_walk` and `memcpy` down to 0.30. **What it cost:** where nothing fits, the L2 is just an extra stop on the way to memory, so `array_sum` and `stride_walk` are 1.10 and 1.11 times *slower*.

### Inclusion, and the plot twist

A hierarchy is **inclusive** if every line in an L1 is also in the L2. With several processors, that makes the L2 the one place that can answer "who has this line?". To keep the promise, the L2 must take a line back from the L1s before evicting it (**back-invalidation**). We built both versions.

**Plot twist:** inclusion costs **15%** on average, and the line it keeps removing is the program's *favourite*.

The L2 only hears about a line when an L1 *misses* on it. Picture a warehouse that only sees the shop's re-orders. The best-seller never runs out, so it's never re-ordered, so the warehouse declares it dead stock and recalls it from the shelf. In cache terms: the hottest line always hits in the L1, so to the L2's LRU it looks like a line nobody has wanted in ages. Out it goes, inclusion yanks it from the L1, and the program misses on it at once. **Being popular is dangerous in an inclusive cache.**

- `incl_victim` was written to show this: one counter used in every step. Inclusive, it takes **6.1 times** the cycles of the non-inclusive machine, and 1.58 times the cycles of having no L2 at all.
- We'd love to say we predicted the rest. We didn't. In ordinary programs the line removed is often **the program's own code**: data streaming through the L2 pushes out the loop's lines, and inclusion pulls them out of the instruction cache *while they're being executed*. It turned up in four kernels written for other purposes.

On 13 of the 21 kernels, inclusion costs nothing at all. And remember that the L2 was 8 KiB. It matters in a moment.

Two more surprises. The victim buffer rescues LRU's worst case: in `ways_plus_one`, 4,000 of the 4,005 misses become one-cycle swaps, and the kernel needs 0.59 of the cycles. And a **prefetcher** (which guesses the next line and fetches it early) can hurt: on `lru_fifo` and `incl_victim`, where every line falls into one set, the stride prefetcher fetches *into that same overfull set*, evicting a line needed sooner. They take **4.4 and 6.6 times** the cycles: a prefetcher following its instructions to the letter, on exactly the wrong program.

<div class="callout callout-watch" markdown>

📺 **Watch:** DDCA lectures **21**, **23a** and **23b**. Lecture 21 has split versus unified levels, inclusion, the victim cache and the formula `T1 = t1 + m1 × T2`; lecture 23b is about several cores, which is what inclusion is ultimately for. ([Playlist](https://www.youtube.com/playlist?list=PL5Q2soXY2Zi9Eo29LMgKVcaydS7V1zZW3))

</div>

## Phase 10: turning every knob

**The problem.** Every number so far came from one chosen size: 1 KiB L1s and an 8 KiB L2. Maybe some findings were just properties of those sizes.

**The idea.** A **sweep**: move one parameter at a time across its whole range, like a sound engineer sweeping a frequency to find where the room rings. Two engines make the numbers.

- **The model** gives misses. The golden model records every load and store of a kernel once, and the list is replayed through cache simulators in milliseconds per configuration. It can even run the **optimal policy** (Belady's): evict the line whose next use is furthest in the future. No hardware can see the future, but a recorded list *is* the future.
- **The RTL** gives cycles, on a grid of **43 machines**.

**The tricky bit: do the two engines tell the same story?** In each of the **903 RTL runs** (43 machines × 21 kernels), the model runs *on its own*, knowing only the golden model's accesses, and must land on exactly the hardware's counts of misses, evictions and writes. The data side is compared in 777 of 777 runs where it applies, the instruction side in 903 of 903. **Every counter agrees in every run**: two independent implementations of every policy, one in Python and one in SystemVerilog.

The first full run of that comparison failed, and the processor was right: the comparison had forgotten that an inclusive L2 takes lines from the instruction cache, and expected 5 misses where the hardware correctly had 293. Like the miscounting golden model of Part 1, the bug was on the checking side of the table.

![Line chart of miss rate against data-cache size for direct-mapped, 2-, 4- and 8-way and fully associative caches, falling from about 50% at 256 bytes to under 10% at 16 KiB](img/sweep_size.svg)
*Miss rate against cache size, all 15 sweep kernels together.*

On average, the textbook holds. All 15 sweep kernels together, the miss rate falls from **50.9%** at 256 bytes to **9.7%** at 16 KiB, and for small caches a second way beats doubling the size: 1 KiB in two ways misses 34.6%, 2 KiB direct-mapped 40.0%. (The sweeps use the 15 kernels with at least 1,000 data accesses, a *different* 15 from those behind the 11.8x. Averages from different kernel sets don't mix.)

But look closer, and the rules of thumb start to wobble.

## The catches that named the project

![Three bar charts: ways_plus_one misses rising from 1,605 to 4,005 as ways go from 1 to 4; stride_walk missing 7,680 times in a 16 KiB cache at every associativity but 512 times fully associative; LRU and FIFO missing 4,005 times on ways_plus_one against 1,625 for random and 1,005 for optimal](img/anomalies.svg)
*Three results that go against the rule of thumb.*

### Catch #1: more ways, more misses

**Rule of thumb:** more ways, fewer misses. **Measured:** `ways_plus_one` in a 1 KiB cache misses **1,605** times direct-mapped, **2,405** with two ways, **4,005** with four. All kernels together, an 8 KiB cache misses more in four ways (17.2%) than direct-mapped (16.1%). And **nine of the fifteen** kernels have at least one step where adding ways adds misses.

**Why:** at a fixed size, more ways means **fewer sets**. Picture a car park with 32 single bays, repainted as 8 rows of 4. Cars that each had a private bay now compete for one row, and if five cars keep arriving for a four-car row, somebody is always circling.

<details markdown="1">
<summary>Deep dive: ways_plus_one worked out by hand</summary>

`ways_plus_one` reads five evenly spaced lines, round and round. Which of them share a set depends on how many sets there are (1 KiB holds 32 lines of 32 bytes):

| 1 KiB as | Sets | Each round | Misses |
| --- | ---: | --- | ---: |
| direct-mapped | 32 | lines 1 and 5 share a set and evict each other | 1,605 |
| 2-way | 16 | three lines share a 2-way set and miss in turn | 2,405 |
| 4-way | 8 | all five share a 4-way set: every access misses | 4,005 |
| 8-way | 4 | all five share an 8-way set, and fit | 5 |

Each step up in ways merges more lines into one set until it overflows.

</details>

### Catch #2: as big as the data, still missing every time

**Measured:** `stride_walk` touches 512 lines (16 KiB) over and over. In a 16 KiB cache it misses on **all 7,680 accesses**, with one, two, four or eight ways. **Fully associative** (one big set: any line can go anywhere), it misses 512 times, once per line.

**Why:** it reads one value every 64 bytes, but lines are 32 bytes, so it only touches every *second* line, and every one of them lands in an even-numbered set. It's a hotel with a room for every guest, where the receptionist only hands out even-numbered rooms. Half the hotel sits empty while the guests keep evicting each other from the other half. That one kernel is the whole gap between 9.7% and 2.9% at 16 KiB.

### Catch #3: random beats LRU

**Measured:** all 15 kernels together, random replacement misses less often than LRU at **every size from 512 bytes to 8 KiB**.

![Grouped bars of miss rate for the optimal policy, LRU, FIFO, random and pseudo-LRU on eight kernels; LRU and FIFO reach 100% on ways_plus_one while random is near 40%](img/sweep_repl.svg)
*Grey is the floor no policy can go below. On ways_plus_one, LRU is as far from it as it gets.*

**Why:** LRU bets that the line used longest ago will be needed last. For a loop over **one line more than the set holds**, that bet is *exactly* wrong: the line used longest ago is precisely the one the loop needs next. Random can't make that mistake every time. Sometimes the best strategy really is to close your eyes and point.

<details markdown="1">
<summary>Deep dive: is it only the two kernels built to break LRU?</summary>

At small sizes, yes: without `ways_plus_one` and `incl_victim`, LRU leads (misses relative to the optimal policy: 1.11 against random's 1.19 at 1 KiB). But at 4 and 8 KiB random leads even without them (1.24 against 1.32, and 1.25 against 1.36), because a loop over data slightly larger than the cache is the same trap on a bigger scale.

Against perfection, the four real policies miss **1.22 to 1.37 times** as often as the optimal one in 8 sets × 4 ways (LRU 1.25, FIFO 1.37, random 1.22, pseudo-LRU 1.23).

</details>

### Catch #4: inclusion's cost vanishes at 16 KiB

That 15% from Phase 9? Never a constant. Over all 21 kernels, inclusion costs **12% to 15%** for L2 sizes up to 8 KiB, then it's gone: **1.01 at 16 KiB**, 1.00 at 32 KiB. Lines taken back from the L1s fall from 845 at 8 KiB to just 46 at 16 KiB.

**Why:** inclusion only hurts when the L2 is small enough to want back lines the L1 is still using. A roomy L2 rarely needs to. The 15% was a property of the 8 KiB we happened to pick, and without the sweep we'd have reported it as a law of nature.

<details markdown="1">
<summary>Deep dive: a twist on the twist, and when an L2 pays at all</summary>

With a tiny 1 KiB L2, the inclusive cache is the *faster* one on five kernels that store (`fill`: 1.11 against 1.51 of the no-L2 cycles). A non-inclusive L2 that small has usually dropped a line by the time the data cache writes it back, and must first read it from memory: 5,562 times, against once under inclusion.

Overall, an L2 only pays once it's bigger than the L1s: 1.06 of the no-L2 cycles at 1 KiB, 0.84 at 2 KiB, 0.57 at 8 KiB, 0.47 at 32 KiB.

</details>

<div class="callout callout-watch" markdown>

📺 **Watch:** DDCA lectures **22** and **23a**, for associativity, replacement, block size and the three kinds of miss (compulsory, capacity and conflict) that the sweeps measure kernel by kernel. ([Playlist](https://www.youtube.com/playlist?list=PL5Q2soXY2Zi9Eo29LMgKVcaydS7V1zZW3))

</div>

## Checking the checks

Every number in this series rests on one assumption: that the tests would notice a broken processor. So we tested the tests.

**Mutation testing** plants one realistic bug in the RTL (a missing forwarding path, a store that forgets to mark its line dirty, a pseudo-LRU tree pointing the wrong way), runs the tests, checks that something fails, then restores the code and plants the next. By the end: **198 planted bugs, all 198 caught.** A full run takes about four and a half hours.

![Two bar charts: planted bugs by area, from 6 in memory stalls to 36 in two-instructions-per-cycle; and what caught them: 146 by a wrong result, 18 only by the cache model, 16 only by a check inside the RTL, 18 only by a block's own testbench](img/planted_bugs.svg)
*198 bugs planted, 198 caught, and more than a quarter changed no program's result.*

| What caught the bug | Bugs |
| --- | ---: |
| A wrong result (commit trace or final memory) | 146 |
| Only the cache model | 18 |
| Only an invariant inside the RTL | 16 |
| Only a block's own testbench (a test rig for one block alone) | 18 |

So **52 of the 198 bugs change no program's result at all.** A predictor that forgets its tags, a cache that evicts the wrong line, an L1 that keeps a line the L2 has evicted: all correct, all broken. Without the model, the invariants and the block testbenches, more than a quarter of the planted bugs would have walked straight through.

🐛 Two favourite lessons from breaking things on purpose (Part 2 has a third, the simulator that hid a missing valid-bit check):

- **The old Phase 3 flaw returned as a planted bug.** "A hit forgotten when a line arrives in the same set" recreates exactly what the original cache did. Only the cache model catches it.
- **The tools needed suspicion too.** One planted bug made the final memory checksum unknown, the regression script crashed reading it, and the mutation tool read the dead script's silence as "no test failed". It looked like a gap in the tests. It was a gap in the tools.

A processor that's fast at the wrong answer is just a very confident random number generator. This is how we know ours isn't one.

## Gains and limits, side by side

Every component was measured twice: on a kernel written to show what it's for, and on kernels written to show where it does nothing.

![Horizontal bars of speedup per component on its best kernel, led by the second-level cache on ws_walk at 3.75x and the second cache way on conflict at 3.64x](img/gains.svg)
*Where each component helped most (higher is better).*

![Horizontal bars of relative cycles per component on a kernel that does not reward it, from 1.00 for the two-wide core on code_walk to 6.56 for prefetchers above the L2 on incl_victim](img/no_help.svg)
*Where a component did not help (higher is worse).*

The best case is the L2 on `ws_walk` (3.75x), then a second cache way on `conflict` (3.64x). The limits run from no change at all (two-wide on `code_walk`, which only waits for instructions: 1.00) to 6.56 times the cycles (prefetchers above the L2 on `incl_victim`). None of those is a defect. Each is a component doing its job on a program that doesn't reward it.

## What we didn't build

Three more phases were planned in detail and never built. The plans live in [HISTORY.md, section 6](https://github.com/IamSid44/Cache-22/blob/main/docs/HISTORY.md#6-future-work).

- **Phase 11, making out-of-order pay** (it was worth only 1.03x): repair a wrong branch guess when the branch executes rather than when it **retires** (becomes official, in program order), forward a store's data straight to a later load, and let several misses be in flight at once.
- **Phase 12, several cores** sharing the L2, with an MSI protocol so their private caches never disagree about a line. This is what the inclusive L2 was really for.
- **Phase 13, atomics and shared data:** instructions for locks, and a golden model that must be told which core got there first.

Out of scope: multiply and divide, virtual memory, interrupts, and real silicon.

## How this was built

Everything after the original course project was built with Claude Code as an AI coding assistant. I set the direction and the rules: the instruction set, the tools, one feature per phase, simulation only, which DDCA lectures to follow, and where each component stops. I reviewed and committed every step. The assistant wrote much of the RTL, tools, tests and docs within those rules. What made that trustworthy is everything in "Checking the checks": a golden model that must agree on every instruction, 1,000 random programs, and 198 planted bugs that all had to be caught.

## The whole journey on one page

![Four small charts of project growth by phase: lines of RTL rising to 3,163, checking code rising to 8,609, planted bugs rising to 198, and programs rising to 35](img/growth.svg)
*Eleven phases in four charts: 3,163 lines of design, 8,609 lines checking it, 198 planted bugs and 35 programs.*

| | |
| --- | --- |
| Instruction set | RV64I, with traps and the registers that record them |
| Processors | A five-stage pipeline; an out-of-order core with a reorder buffer, one or two instructions wide |
| Memory system | Instruction and data caches; four replacement policies; write-back or write-through, with or without allocation; write buffer; victim buffer; optional L2, inclusive or not; next-line and stride prefetchers |
| Total gain | 11.8x over the same pipeline without caches (geometric mean of 15 kernels; 4.5x to 20.9x) |
| Checked on every run | Commit trace, final memory contents, cache model, invariants inside the design |
| Tests | 14 directed programs, 21 kernels and 1,000 random programs, on 3 processors in 30 to 34 machine arrangements each |
| Sweeps | 903 processor runs on 43 machines; the cache model reproduces the hardware's counts in every one |
| Planted bugs | 198 of 198 caught |
| Tools | Python and Icarus Verilog only; the assembler, golden model, random-program generator, cache model and chart writer are all in the repo |

## Thank you

This is the part I care about most, so let me take my time.

**To Prof. Onur Mutlu: thank you.** None of this exists without the *Digital Design and Computer Architecture* lectures from ETH Zürich, Spring 2025. Before every phase, I sat down and watched its lectures first: lectures 10 to 12 before the pipeline, 20b to 23a before the caches, 15a before going two-wide, lecture 22's thrashing example before `ways_plus_one`, lecture 21's formula before the staircase. The design follows them, and for the later phases I went back and watched again, checking where the design agreed and where it went beyond them. They are, honestly, godly resources: rigorous, generous, and free to anyone with an internet connection. A student can build an out-of-order processor from scratch because someone decided to put a whole course online, slides, exercises and all.

- Course page: [safari.ethz.ch/ddca/spring2025](https://safari.ethz.ch/ddca/spring2025/doku.php?id=start)
- Spring 2025 lectures: [YouTube playlist](https://www.youtube.com/playlist?list=PL5Q2soXY2Zi9Eo29LMgKVcaydS7V1zZW3)
- Channel: [@OnurMutluLectures](https://www.youtube.com/@OnurMutluLectures)

**To the textbooks.** David A. Patterson and John L. Hennessy's *Computer Organization and Design: The Hardware/Software Interface, RISC-V Edition*, and Sarah L. Harris and David Harris's *Digital Design and Computer Architecture, RISC-V Edition*. The lectures showed me the ideas; these two filled in every detail behind them.

**And to you, reading this.** If anything in this series made you think "oh, *that's* why processors do that", please go further than a blog post can take you. Open the playlist and watch the lectures, in order. Then build something. It doesn't need to be out-of-order, or 64-bit, or two-wide. Start with a five-stage pipeline and a golden model to check it against. Plant a bug and see whether your tests notice. Add a cache, measure it, and wait for the moment a result goes against everything you expected. That moment is the best part of computer architecture, and it's waiting for you too.

## Wrap-up

Three parts, eleven phases, one stubborn lesson. We started with sand that couldn't keep a promise and finished with a two-wide out-of-order core and two levels of cache. Along the way the obvious fix kept backfiring: more ways meant more misses, a cache as big as the data missed every time, random out-guessed LRU, and the L2 evicted the line the program loved most. Every one of those was visible only because we measured, and believable only because we checked the checks.

**If you only remember one thing:** every optimisation is a bet about the program, so test it on the program that makes it lose.

The code, the docs and every number in this series are on GitHub: [github.com/IamSid44/Cache-22](https://github.com/IamSid44/Cache-22). Want to go deeper? There's a study guide that walks through the whole build, session by session: [docs/learn/00_START_HERE.md](https://github.com/IamSid44/Cache-22/blob/main/docs/learn/00_START_HERE.md).
