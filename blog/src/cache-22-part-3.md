---
title: Catch-22: when the obvious fix backfires
slug: cache-22-part-3
date: 2026-11-17
description: Cache policies, a second-level cache and 903 sweep runs: what each cache design choice is worth on SPEC CPU traces and real programs, why the answer depends on the program, and how 198 planted bugs tested the checks themselves.
series: Cache-22: building an out-of-order RISC-V processor
part: 3
og_image: img/real_size.png
draft: false
---

## Previously, on Cache-22

The series starts from a course project: a single-cycle (sequential) 64-bit RISC-V core, then a five-stage pipelined version of it, both supporting eight instructions. [Part 1](../cache-22-part-1/) built verification infrastructure around that pipeline, extended it to the full RV64I instruction set and added precise exceptions. [Part 2](../cache-22-part-2/) added caches, branch prediction, prefetching, out-of-order execution and a second instruction per cycle. Together these make the machine **10.2x** faster than the same pipeline with no caches on 19 real programs, and 11.8x on 15 kernels, as **geometric means**. (A geometric mean multiplies the ratios and takes the root, so a 2x speedup and a 2x slowdown cancel exactly.)

This part asks a different question. A cache contains a dozen design choices: **which option is actually best?** The answer often depends on the program, and that gave the project its name. In *Catch-22*, the obvious way out is blocked by the problem itself. Here, adding ways to a cache can add misses, and a second-level cache can evict the very line the program uses most.

<div class="callout callout-credit" markdown>

**Standing on the shoulders of giants.** This whole project follows Prof. Onur Mutlu's *Digital Design and Computer Architecture* (DDCA) lectures at ETH Zürich, Spring 2025. Each lecture was watched before its phase started, and the design follows them closely. They are free: the [course page](https://safari.ethz.ch/ddca/spring2025/doku.php?id=start), the [lecture playlist](https://www.youtube.com/playlist?list=PL5Q2soXY2Zi9Eo29LMgKVcaydS7V1zZW3) and [the channel](https://www.youtube.com/@OnurMutluLectures). Two textbooks backed them up: Patterson and Hennessy's *Computer Organization and Design: The Hardware/Software Interface, RISC-V Edition*, and Harris and Harris's *Digital Design and Computer Architecture, RISC-V Edition*.

</div>

The cache organisation from Part 2 (32-byte lines, sets and ways, direct-mapped and set-associative caches) and the checking from Part 1 (the golden model and its commit trace) are used throughout. Everything runs in simulation, and every cycle count comes from a run that also produced the correct answer.

Three sets of programs appear in this part, because the answer depends on which one is asked:

- **SPEC CPU traces**: recordings of the memory accesses of 49 large benchmarks (compilers, compression, physics, video encoding), from a [public collection](https://dpc3.compas.cs.stonybrook.edu/champsim-traces/speccpu/). They are far too big for this processor's memory, so the first 10 million instructions of each are replayed through a model of the cache. That gives miss rates for a cache of any size, but not cycles;
- the **real programs** of Part 2: the 19 C programs of Embench 1.0, run on the processor itself, which gives cycles;
- the **kernels**, small programs written for this project, each to isolate one effect. They explain *why* something happens, and how badly it can go.

The first two decide which option is better in general, and the kernels show when it is not. No program was left out: all 19 of Embench are used, and the first trace in the collection for every SPEC benchmark.

## Phase 8: every choice becomes a knob

The cache of Phase 3 fixed each of its design choices without comparing the alternatives. Phase 8 turns each one into a parameter, so that two machines differ in **exactly one thing** and run the same programs.

**Which line leaves the shelf?** A line (also called a **block**) is the smallest unit a cache moves: its 32 bytes arrive together and leave together. The choice is therefore among the lines of one *set*, never among parts of a line. When a set is full, one of its lines must leave: the **victim**. The rule that picks it is the **replacement policy**. Four were built:

- **LRU (least recently used):** evict the line unused for longest. Return the book you haven't opened in ages.
- **FIFO (first in, first out):** evict the line that arrived first, however busy it is. Return the oldest book on the shelf, even if you read it this morning.
- **Random:** pick one at random. (The numbers come from a shift register that steps once per line brought in, so every "random" choice is repeatable.)
- **Pseudo-LRU:** a cheap approximation of LRU, with 3 bits per set in a small tree instead of a full ordering of four lines.

<details markdown="1">
<summary>Deep dive: how each replacement policy is implemented</summary>

All four live in the same cache module, selected by one parameter. Whatever the policy, an empty way is filled first (the lowest-numbered one).

| Policy | State | Updated on | Victim |
| --- | --- | --- | --- |
| LRU | An age per line; within a set the ages are 0 to `WAYS`-1, each once | Every hit and every fill: the line used becomes age 0, every younger line ages by one | The line with age `WAYS`-1 |
| FIFO | The same ages | Fills only; hits leave them alone | The line installed longest ago |
| Random | One 16-bit linear-feedback shift register for the whole cache | Steps once per line brought in, not once per cycle | Its value modulo `WAYS` |
| Pseudo-LRU | A binary tree of `WAYS`-1 bits per set | Every hit and fill: each bit on the line's path is set to point at the other half | Follow the bits from the root |

Because the shift register steps per line brought in, its choices depend only on the sequence of accesses, not on memory timing, so a model with no notion of time can reproduce them. The pseudo-LRU root always points away from the half holding the most recently used line. If the second most recently used line is in the other half, the next node down points away from it; if it is in the same half, that half is avoided anyway. So pseudo-LRU never evicts the most or the second most recently used line. It can, however, evict a line other than the true LRU one: after using ways 0, 1, 2, 3 and then 0 again, LRU would evict way 1, and the tree evicts way 2. With two ways it is exactly LRU.

</details>

**What does a store do?** Two separate questions. On a hit, **write-back** changes only the cache and marks the line **dirty**, to be written to memory when it's evicted; **write-through** sends every store to memory as well. On a miss, **allocate** fetches the line and then writes it; **no-allocate** sends the store to memory and leaves the cache alone.

**Two helpers.** A **write buffer** is a short queue of writes heading for memory, like an outbox tray: drop the letter in, get back to work. It can also **merge** a new store into a queued write to the same line. A **victim buffer** (strictly, a Phase 9 addition) is four extra lines that hold what the cache just evicted, a recycling bin from which a line can be recovered in one cycle.

The difficult part is never losing a store: a read must not overtake a queued write to its line, a no-allocate store must not go around a line that's already on its way, and a line lives in the cache *or* the victim buffer, never both.

<details markdown="1">
<summary>Deep dive: the write buffer's rules</summary>

Without a buffer, the processor waits whenever a write must go to memory: a write-through or no-allocate store waits for its own write, and a miss waits for its dirty victim to be written before the line it wants is even requested. With one, those writes enter a first-in, first-out queue (four entries in the measured machines), and the store finishes, or the miss moves on to its read, in the same cycle. A store waits only when the queue is full.

- **A read never overtakes a write to the same line.** Nothing is forwarded out of the queue; if a write to the wanted line is queued or on its way, the read waits until memory has it.
- **Otherwise reads take priority**, since the processor is usually waiting for them, and the queue drains whenever the memory port is free.
- **An entry stays until memory has answered**, so the first rule also covers a write in flight.
- **Merging.** A store to a line that already has a queued write joins the newest such entry: its bytes replace or extend the entry's, and the per-byte strobes are combined. It never joins an entry already sent to memory. Four stores that fill a line then cost one write instead of four.

</details>

### Checking decisions, not only results

The commit trace cannot detect one kind of cache bug: **a cache that evicts the wrong line still returns the right data.** Only its speed is wrong. A broken LRU and a correct one produce the same commit trace, because the trace records results, not misses.

So a second reference was built that checks *decisions* instead of *results*. During simulation, every cache writes an **event log**, one line per decision, with no timing and no data:

```text
F r 4460 6e60 c      a line is brought in for a read; it replaces line 6e60, which is clean
R 4460               the line is requested from memory
I 4460               ... and installed
```

A small Python model of the cache replays the log. *What the cache was asked* comes from the log; *what it decided* is checked: the right victim, dirty exactly when it should be, the right writes reaching memory in the right order.

<div class="callout callout-tip" markdown>

**Note.** A test only sees what it compares. The commit trace compares *what* was computed; the event log compares *how*. Wherever "correct but slow" is a possible bug, a check is needed that knows what "fast" was supposed to look like.

</div>

### What we measured

#### Which line to evict: LRU, on real programs

![Data-cache misses of pseudo-LRU, FIFO, random and optimal replacement relative to LRU, on 49 SPEC CPU benchmarks and on 19 Embench programs](img/real_repl.svg)
*Data-cache misses relative to LRU (dashed line at 1.0) in 4-way caches, as the ratio of mean miss rates: (a) 49 SPEC CPU benchmarks; (b) the 19 Embench programs. PLRU: pseudo-LRU; OPT: the optimal policy, which evicts the line whose next use is furthest in the future, a lower bound for any policy. The vertical axis starts at 0.6.*

**LRU misses least of the four.** In a 1 KiB cache with 4 ways, FIFO misses 8% more than LRU on the SPEC benchmarks and random 12% more. LRU beats random on **48 of the 49**.

- **Why LRU wins.** It relies on temporal locality: what was used recently is likely to be used again. Most programs have a few lines in constant use (the top of the stack, loop variables, the head of a table), and LRU never evicts them. FIFO does, because it ignores hits, and random does now and then.
- **Pseudo-LRU is enough.** It stays within about half a percent of LRU at every size, with 3 bits per set instead of a full ordering. Protecting the lines in use is most of the job, and the tree does that.
- **The choice matters less as the cache grows.** At 64 KiB, random and FIFO are both only 2% behind. A larger cache evicts less often, and what it evicts is more likely to be finished with.
- **There is room above LRU.** The optimal policy would miss 22% less at 1 KiB and 16% less at 32 KiB. It needs to know the future, so no hardware can reach it, but the gap is what more elaborate policies compete for.

**In cycles, the policy hardly matters on this machine.** On the Embench programs FIFO costs 0.4% and random 0.7% more cycles than LRU. The reason is the one found in Part 2: these programs spend only 7% of their cycles waiting for data, so even a clear difference in misses is a small difference in time.

#### What the kernels add: the extremes

The kernels ran on one machine: the in-order core, a 1 KiB data cache of 8 sets × 4 ways, and a memory 10 cycles away.

![Cycles relative to LRU for FIFO, random and pseudo-LRU replacement on the kernels where the policies differ](img/policy_repl.svg)
*Cycles relative to LRU for FIFO, random and pseudo-LRU replacement, on the kernels where any policy differs from LRU by more than 1.5%. In-order core, 1 KiB data cache of 8 sets × 4 ways, memory latency 10 cycles; values below 1.00 are faster than LRU.*

Twelve of the nineteen kernels miss exactly as often under all four policies: they stream through memory, and whatever is evicted is never needed again. Two were written to separate the policies.

- `lru_fifo` uses three lines constantly, plus a fourth slot for lines used once each. LRU keeps the busy three and misses on 25.4% of accesses. FIFO evicts them in turn, because they have been there longest: 62.7%, and **1.73 times the cycles**.
- `ways_plus_one` uses five lines in turn in a set that holds four. LRU always evicts exactly the line needed next and misses **4,005 times in 4,005 accesses**. Random misses 40.6% and needs **0.60** of the cycles. This is called **set thrashing**. Real programs contain such loops too, but they are the exception, as Catch #3 shows.

<details markdown="1">
<summary>Deep dive: why random misses about 40% on ways_plus_one</summary>

When random evicts, the line it throws out is equally likely to be needed 1, 2, 3 or 4 accesses later. So on average a miss comes every 2.5 accesses, and 1 / 2.5 is 40%. The measurement is 40.6%.

LRU always evicts the line used longest ago, which in this loop is precisely the next one. FIFO does the same: with no hits at all, "arrived first" and "used longest ago" are the same line.

</details>

#### What a store should do: avoid waiting

Cycles on the 19 real programs, relative to write-back with allocation and no write buffer (geometric means; below 1.00 is faster):

| Policy | Average | Best | Worst |
| --- | ---: | ---: | ---: |
| Write-through, no buffer | 1.25 | 1.00 | 2.39 |
| Write-through, write buffer | 1.10 | 1.00 | 1.93 |
| Write-through, merging buffer | 1.00 | 0.96 | 1.05 |
| Write-back, write buffer | 0.99 | 0.92 | 1.00 |
| Write-back, no-allocate, merging buffer | 0.99 | 0.91 | 1.00 |

**Write-through is expensive only while the processor waits for it.** Without a buffer, every store waits for memory. The worst case is `statemate`, a car window controller that stores to the same few lines over and over: 2.39 times the cycles. A buffer of four entries fills up and brings that only to 1.93. Merging, which turns repeated stores to a line into one write, brings it to 1.02. Once stores merge, write-through and write-back take the same time on average.

The kernels show why, in isolation:

- `store_hot` repeatedly writes two lines that never leave the cache. Write-back sends nothing to memory. Write-through sends 3,328 writes and takes **1.99 times** as long. With merging it *still* sends 3,013 writes, in the same time as write-back. **What costs cycles is waiting, not the number of writes**: the buffer drains while the processor continues.
- `fill` writes a 16 KiB array end to end. Allocating reads all 1,026 lines only to overwrite them, so no-allocate should win. It doesn't: each of the 4,096 stores goes to memory alone, and the kernel is *slower* (1.14). With merging, the four stores to a line mostly leave as one write: **0.42** of the cycles. Real programs seldom write so much without reading it, so the same policy gains them only 1%.

## Phase 9: building a second floor

**The problem.** A first-level cache must answer in one cycle, which keeps it small. Memory was made five times slower, **50 cycles per line**, and every miss became expensive.

**The idea.** A bigger, slower cache in between: the **L2**, 8 KiB, answering in 4 cycles, shared by the instruction and data caches (the two 1 KiB **L1s**). It's the very same cache module, used a third time. The library gets a storeroom in the basement: slower than your desk shelf, far faster than the walk down the street.

**Sharing it.** Two caches now share one, so a small **arbiter** takes turns between them. The cache model now watches all three caches, and two **invariants** (properties checked inside the design itself, every cycle) make sure an inclusive hierarchy really is inclusive and the arbiter never passes over a waiting cache twice.

<details markdown="1">
<summary>Deep dive: the line arbiter</summary>

Both L1s talk to the one L2 through a small arbiter.

- **Each request is registered.** The arbiter holds each cache's outstanding request in a register and passes one request down at a time, keeping it there until the L2 answers.
- **Fairness.** When both caches are waiting, the one that was not served last goes first. A simulation-only check stops the run if a waiting cache is ever passed over twice.
- **Why the register matters.** A core's fetch request can depend, within the same cycle, on whether its data access was answered: the in-order pipeline holds fetch while the data port is not ready. Had the arbiter passed a request down in the cycle it arrived, the data side's answer would in turn depend on the fetch request, forming a loop with no register in it. So the L2's hit latency, measured from an L1's request, cannot be zero: of the measured machine's 4 cycles, one is spent in the arbiter's register and three in the L2.

Contention turned out to be small: on the in-order core, waiting for the other cache's turn takes at most 0.3% of the cycles of any kernel, since a pipeline waiting for data is not fetching.

</details>

### What it is worth

![Cycles with an 8 KiB second-level cache, not inclusive and inclusive, relative to the same machine without one, on nineteen real programs; the geometric means are 0.53 and 0.54](img/real_l2.svg)
*Cycles with an 8 KiB second-level cache, not inclusive and inclusive (explained below), relative to the same machine with first-level caches only, on the 19 Embench programs. 1 KiB first-level caches, memory latency 50 cycles. Values below 1.00 are faster; gmean is the geometric mean.*

**The L2 nearly halves the cycles of the real programs: 0.53 on average**, and 0.24 at best (`statemate`). (Over the 21 kernels it is 0.57.)

- **It works mainly as a second home for code.** On average, 69% of the L1 misses it receives are for *instructions*. Without it, the real programs spend 43% of their cycles waiting for instructions; with it, 20%. Programs whose code fits in the L1, such as `edn` and `aha-mont64`, gain almost nothing.
- **It has to be large enough.** `nsichneu` runs through 21 KiB of code, so the 8 KiB L2 misses 87% of the time as well, and the program gains 1%. Where nothing fits, an L2 is only an extra stop on the way to memory: the kernels `array_sum` and `stride_walk`, which walk through 16 and 32 KiB of data, become 1.10 and 1.11 times *slower*.

### The staircase

![Cycles per load against working-set size for ws_walk on three memory hierarchies, on a logarithmic vertical axis](img/staircase.svg)
*Cycles per load (logarithmic scale) against working-set size for the `ws_walk` kernel, with first-level caches only, with an 8 KiB second-level cache, and with the same second-level cache made inclusive. 1 KiB first-level caches, memory latency 50 cycles.*

The kernel `ws_walk` reads a block of memory of adjustable size, round and round. While the block fits the 1 KiB data cache, a load costs **1 cycle**. While it fits the 8 KiB L2, **7**. Beyond that, **59**. The steps sit exactly at the two cache sizes.

Why 7, when the L2 answers in 4? The 4 cycles are only the L2's own time, from receiving a request to answering it. Around them, the L1 spends one cycle finding out that it missed and choosing a victim, and one cycle writing the arriving line into its own array. That makes 1 + 4 + 1 = **6 cycles of waiting**, after which the load hits in the L1 in its usual **1 cycle**.

<details markdown="1">
<summary>Deep dive: where 1, 7 and 59 come from</summary>

A load that misses in the L1 and hits in the L2, cycle by cycle:

| Cycle | What happens |
| ---: | --- |
| 1 | The L1 compares tags, finds a miss, and picks the victim |
| 2 to 5 | The L2's 4 cycles: one in the arbiter's register, three in the L2 |
| 6 | The line arrives and is written into the L1 |
| 7 | The load, which has been waiting, hits in the L1 |

Every cache here is the same module, so the same two extra cycles (one before the request, one after the line arrives) appear on every miss, at either level:

| The line is found in | Cycles | Total |
| --- | --- | ---: |
| The L1 | 1 | 1 |
| The L2 | 1 + (4 + 2) | 7 |
| Memory, through the L2 | 1 + (4 + 2) + (50 + 2) | 59 |
| Memory, with no L2 | 1 + (50 + 2) | 53 |

These are the costs with nothing else in the way. Writing back a dirty victim first takes longer.

</details>

### Inclusion

A hierarchy is **inclusive** if every line in an L1 is also in the L2. With several processors, that makes the L2 the one place that can answer "who has this line?". To keep the property, the L2 must take a line back from the L1s before evicting it (**back-invalidation**). Both versions were built.

**The result:** inclusion costs the real programs **2.5%** on average and up to 15% (`picojpeg`, a JPEG decoder). On the kernels it costs **15%** on average. The line it removes is often one the program uses constantly.

The L2 only hears about a line when an L1 *misses* on it. Picture a warehouse that only sees the shop's re-orders. The best-seller never runs out, so it's never re-ordered, so the warehouse declares it dead stock and recalls it from the shelf. In cache terms: the hottest line always hits in the L1, so to the L2's LRU it looks like a line nobody has wanted in a long time. The L2 evicts it, inclusion removes it from the L1, and the program misses on it at once.

- **In real programs, the victims are mostly busy *data* lines.** `nbody`, a physics simulation, misses on data 49 times without inclusion and **2,846** times with it, while its instruction misses do not change at all. The program's code streams through the L2 and pushes out the few data lines in constant use. Each of them must then be fetched again, and takes the place of code in the L2, whose misses rise from 266 to 10,044. The program takes 6% longer.
- **In the kernels, it is often the reverse.** Data streaming through the L2 pushes out the loop's own code, and inclusion removes it from the instruction cache *while it is being executed*.
- **The worst case is far worse.** `incl_victim` was written to show the effect, with one counter used in every step. Inclusive, it takes **6.1 times** the cycles of the non-inclusive machine, and 1.58 times the cycles of having no L2 at all.

On 12 of the 19 real programs the cost is below 1%. The L2 here is 8 KiB, which matters in Phase 10.

<details markdown="1">
<summary>Deep dive: how the L2 takes a line back</summary>

When the inclusive L2 must evict a line V:

1. **Cycle 1.** The L2 asks both L1s to give up V. A cache holding V, in its array or its victim buffer, drops it; if its copy is dirty, it hands the content down in the same cycle, and the L2 replaces its own copy and marks it dirty.
2. **Cycle 2.** The L2 evicts V in the usual way, writing it to memory if dirty.

So every L2 eviction costs two extra cycles, and no data is lost: a dirty L1 copy travels down in the same cycle it is dropped. In the cycle a cache gives a line up it serves nothing and starts nothing, so an access to that line simply misses in the next cycle. Writes already on their way (in an L1's write buffer, or waiting at the arbiter) still arrive afterwards and are applied as writes that miss. In simulation, the memory system checks the property at the two moments it could break, when an L1 installs a line and when the L2 evicts one, and stops the run if it fails.

</details>

Two more results.

- **Prefetchers above the L2** improve the real programs from 0.53 to **0.50**, again mostly by fetching code, with 0.17 at best (`nettle-sha256`). `nsichneu` takes 16% longer, because its prefetches must also come from slow memory and real misses wait behind them. The kernels show how much worse it can get: on `lru_fifo` and `incl_victim`, where every line falls into one set, the stride prefetcher fetches *into that same overfull set*, and they take **4.4 and 6.6 times** the cycles.
- **The victim buffer** gains the real programs almost nothing beside a 4-way cache (0.52), because few of their misses are conflicts. It does remove LRU's worst case: in `ways_plus_one`, 4,000 of the 4,005 misses become one-cycle swaps, and the kernel needs 0.59 of the cycles.

<details markdown="1">
<summary>Deep dive: the victim buffer swap</summary>

The victim buffer holds four lines beside the data cache, found by their full line address rather than a set index, and searched in the same cycle as the cache itself.

- **On eviction**, the line goes into the buffer with its dirty bit instead of leaving, and is written nowhere. It takes an empty entry or, when all are in use, the one a round-robin pointer names. Only the line pushed out of that entry leaves the cache, written back if dirty.
- **On a miss the buffer can serve**, the wanted line and the cache's chosen victim change places in one cycle, with no memory traffic, and the access hits in the next cycle. Dirty bits travel with their lines.
- **A line is in the array or the buffer, never both.** A prefetch for a line the buffer holds is dropped, and a store to it swaps it in even when stores do not allocate.

Beside a direct-mapped cache, the buffer served 6,816 of the 7,808 misses of `conflict`, which then needed 0.42 of the cycles.

</details>

## Phase 10: turning every knob

**The problem.** Every number so far came from one chosen size: 1 KiB L1s and an 8 KiB L2. Some findings might simply be properties of those sizes.

**The idea.** A **sweep**: move one parameter at a time across its whole range, like a sound engineer sweeping a frequency to find where the room resonates. The SPEC traces are swept from 1 to 64 KiB, and the kernels in more detail, with two engines producing the numbers.

- **The model** gives misses. The golden model records every load and store of a kernel once, and the list is replayed through cache simulators in milliseconds per configuration. It can even run the **optimal policy** (Belady's): evict the line whose next use is furthest in the future. No hardware can see the future, but a recorded list *is* the future.
- **The RTL** gives cycles, on a grid of **43 machines**.

The two engines are held together. In each of the **903 RTL runs** (43 machines × 21 kernels), the model runs on its own, knowing only the golden model's accesses, and must reproduce the hardware's counts of misses, evictions and writes exactly. The data side is compared in all 777 runs where the model applies (those without an inclusive L2) and the instruction side in all 903, and **every counter agrees in every run**: two independent implementations of every policy, one in Python and one in SystemVerilog.

<details markdown="1">
<summary>Deep dive: the optimal policy and the three kinds of miss</summary>

**Belady's optimal policy.** On a miss in a full set, evict the line whose next use is furthest away, or that is never used again. The model computes it in two passes over the recorded sequence of line numbers: a backward pass notes, for every access, when the same line is next used; a forward pass then keeps each set's lines ordered by next use and evicts the furthest. No policy with the same sets and ways can miss less often.

**Three kinds of miss**, with the definitions used in the lectures, for a given cache under LRU:

| Kind | Counted as |
| --- | --- |
| Compulsory | The number of distinct lines touched: each one's first use |
| Capacity | The misses of a fully associative cache of the same size under the optimal policy, minus the compulsory ones |
| Conflict | The cache's own misses, minus that fully associative optimal count |

Because capacity is measured with optimal replacement, everything LRU loses to the optimum lands in the conflict class. `array_sum`, which walks straight through memory, therefore has 256 "conflict" misses in a 1 KiB cache at every associativity.

</details>

![Mean data-cache miss rate against cache size for five associativities, on 49 SPEC CPU benchmarks and on 19 Embench programs](img/real_size.svg)
*Mean data-cache miss rate against cache size on real programs, for direct-mapped (DM), 2-, 4- and 8-way and fully associative (FA) caches with LRU replacement and 32-byte lines: (a) 49 SPEC CPU benchmarks, the first 10 million instructions of each; (b) the 19 Embench programs. The vertical scales differ.*

**On real programs, bigger caches and more ways both help.** Over the 49 SPEC benchmarks, a direct-mapped cache misses 26.2% of the time at 1 KiB and 7.6% at 64 KiB. At 1 KiB, a second way brings 26.2% down to 21.1%, four ways to 18.8% and eight to 17.9%.

- **What ways buy.** In a fully associative cache, any line can go anywhere, so two lines never compete for one place. At 1 KiB it misses a third less often than a direct-mapped cache: that third is the price of fixed places. Two ways already remove 58% of it, four 84% and eight 95%. This is why real first-level caches have a handful of ways and not hundreds.
- **Why ways matter less in a large cache.** With more sets, two busy lines rarely need the same one. At 64 KiB, the price of fixed places is down to 15% of the misses.
- **Why size alone does not finish the job.** The average hides two kinds of program. In a 32 KiB, 8-way cache, 14 of the 49 benchmarks miss on less than 1% of their accesses and the median on 4.0%, but `429.mcf`, which schedules vehicles on a large network, misses on 52%. Its data fits in no first-level cache. Programs like it are the reason for larger levels behind the first.
- **The Embench programs are smaller.** They miss on 7.8% at 1 KiB and 1.3% at 8 KiB, and gain nothing beyond four ways.

Those are averages. Individual programs can behave quite differently, and the kernels show why.

## The catches that named the project

![Data-cache misses in three cases that contradict a rule of thumb](img/anomalies.svg)
*Data-cache misses counted by the cache model in three cases. First: `ways_plus_one` in a 1 KiB cache with 1, 2, 4 and 8 ways and fully associative. Second: `stride_walk` in a 16 KiB cache at the same associativities. Third: `ways_plus_one` in 8 sets × 4 ways under LRU, FIFO, pseudo-LRU, random and the optimal policy.*

### Catch #1: more ways, more misses

**On average, more ways mean fewer misses**, as the miss-rate figure showed. For a single program, though, the path down is not always smooth.

**Measured:** `ways_plus_one` in a 1 KiB cache misses **1,605** times direct-mapped, **2,405** with two ways, **4,005** with four, and then only **5** with eight ways or fully associative. **Nine of the fifteen** kernels have at least one step where adding ways adds misses.

**In real programs it is rarer and milder, but it is there.** Depending on the cache size, between two and five of the 49 SPEC benchmarks miss at least 1% more often with four ways than with two. `410.bwaves` (fluid dynamics) does so at every size from 2 to 32 KiB.

**Why:** the cache size is fixed, so more ways means **fewer sets**, and lines that used to sit in different sets now share one. Picture a car park with 32 single bays, repainted as 8 rows of 4. Cars that each had a private bay now compete for one row, and if five cars keep arriving for a four-car row, one is always left without a space. Repaint it as 4 rows of 8, and all five fit. Extra ways alone never hurt: if the number of *sets* stays the same and ways are added, LRU can only miss the same number of times or fewer.

<details markdown="1">
<summary>Deep dive: ways_plus_one worked out by hand</summary>

`ways_plus_one` reads five evenly spaced lines, round and round. Which of them share a set depends on how many sets there are (1 KiB holds 32 lines of 32 bytes):

| 1 KiB as | Sets | Each round | Misses |
| --- | ---: | --- | ---: |
| direct-mapped | 32 | lines 1 and 5 share a set and evict each other | 1,605 |
| 2-way | 16 | three lines share a 2-way set and miss in turn | 2,405 |
| 4-way | 8 | all five share a 4-way set: every access misses | 4,005 |
| 8-way | 4 | all five share an 8-way set, and fit | 5 |
| fully associative | 1 | everything shares the one 32-way set, and fits | 5 |

Each step up in ways merges more lines into one set. The set overflows until it is large enough to hold all five.

</details>

### Catch #2: as big as the data, still missing every time

**Measured:** `stride_walk` touches 512 lines (16 KiB) over and over. In a 16 KiB cache it misses on **all 7,680 accesses**, with one, two, four or eight ways. **Fully associative** (one big set: any line can go anywhere), it misses 512 times, once per line.

**Why:** it reads one value every 64 bytes, but lines are 32 bytes, so it only touches every *second* line, and every one of them lands in an even-numbered set. It's a hotel with a room for every guest, where the receptionist only hands out even-numbered rooms. Half the hotel sits empty while the guests keep evicting each other from the other half.

### Catch #3: when random beats LRU

Phase 8 found LRU to be the better policy on 48 of the 49 SPEC benchmarks. **On the kernels, random wins.** Over the 15 kernels used for the sweeps, random misses less often than LRU at every size from 512 bytes to 8 KiB.

![Data-cache miss rate under five replacement policies on the eight sweep kernels where they differ most](img/sweep_repl.svg)
*Data-cache miss rate under the optimal policy, LRU, FIFO, random and pseudo-LRU replacement, on the eight sweep kernels where the policies differ most. 1 KiB data cache of 8 sets × 4 ways; misses from the cache model. The optimal policy is a lower bound for every other policy.*

**Why LRU loses there:** LRU assumes that the line used longest ago will be needed last. For a loop over **one line more than the set holds**, that assumption is *exactly* wrong: the line used longest ago is precisely the one the loop needs next. Implementing LRU completely only means making that wrong choice every time. Random cannot make it every time. Two of the kernels, `ways_plus_one` and `incl_victim`, are exactly such loops. On `ways_plus_one` alone, random saves 2,380 misses, more than its whole lead of 915 over all fifteen kernels at 1 KiB.

**Why pseudo-LRU can beat full LRU:** pseudo-LRU only approximates the order of use, so its victim is sometimes not the oldest line. Usually that is a small loss. When the oldest line is the wrong one to evict, it is a gain: `incl_victim` misses 1,505 times under pseudo-LRU and 2,006 under LRU.

**The trap exists in real programs too.** In a 32 KiB, 8-way cache, a common size for a first-level cache, random misses at least 1% less often than LRU on three of the 49 benchmarks: `454.calculix`, `602.gcc_s` and `607.cactuBSSN_s`. LRU is the better choice in general, not in every case. This is also why the average over the kernels was misleading: two of the fifteen are built around this loop, while among real benchmarks it decides about one in sixteen, and by a modest margin.

### Catch #4: inclusion's cost vanishes at 16 KiB

The 15% from Phase 9 is not a constant. Over all 21 kernels, inclusion costs **12% to 15%** for L2 sizes up to 8 KiB, and then it disappears: **1.01 at 16 KiB**, 1.00 at 32 KiB. Lines taken back from the L1s fall from 845 at 8 KiB to 46 at 16 KiB.

**Why:** inclusion only hurts when the L2 is small enough to evict lines the L1 is still using. A larger L2 rarely needs to. The 15% was a property of the 8 KiB chosen in Phase 9, and of the kernels: on the real programs, even the 8 KiB L2 loses only 2.5%.

<details markdown="1">
<summary>Deep dive: inclusion with a 1 KiB L2, and when an L2 pays at all</summary>

With a 1 KiB L2, the inclusive cache is the *faster* one on five kernels that store (`fill`: 1.11 against 1.51 of the no-L2 cycles). A non-inclusive L2 that small has usually dropped a line by the time the data cache writes it back, and must first read it from memory: 5,562 times, against once under inclusion.

Overall, an L2 only pays once it's bigger than the L1s: 1.06 of the no-L2 cycles at 1 KiB, 0.84 at 2 KiB, 0.57 at 8 KiB, 0.47 at 32 KiB.

</details>

## Checking the checks

Every number in this series rests on one assumption: that the tests would notice a broken processor. So the tests themselves were tested.

**Mutation testing** plants one realistic bug in the RTL (a missing forwarding path, a store that forgets to mark its line dirty, a pseudo-LRU tree pointing the wrong way), runs the tests, checks that something fails, then restores the code and plants the next. In total, **198 bugs were planted, and all 198 were caught.**

![The planted bugs by area of the design, and by the check that first detected each one](img/planted_bugs.svg)
*The 198 bugs planted by the mutation check, shown by area of the design and by the check that detected each one. All 198 were detected; 52 changed no program's result.*

| What caught the bug | Bugs |
| --- | ---: |
| A wrong result (commit trace or final memory) | 146 |
| Only the cache model | 18 |
| Only an invariant inside the RTL | 16 |
| Only a block's own testbench (a test rig for one block alone) | 18 |

So **52 of the 198 bugs change no program's result at all.** A predictor that forgets its tags, a cache that evicts the wrong line, an L1 that keeps a line the L2 has evicted: all produce correct results, and all are bugs. Without the model, the invariants and the block testbenches, more than a quarter of the planted bugs would have gone undetected.

## Gains and limits, side by side

What is a component worth? The answer has three parts: what it gives real programs on average, the most it can give, and what it gives where it does not fit. The first comes from the 19 real programs, as speedup over the same machine without the component:

| Component | Real programs, average | Best | Worst |
| --- | ---: | --- | --- |
| Instruction and data caches | 6.77x | 9.70x (`aha-mont64`) | 3.57x (`nsichneu`) |
| L2, with a 50-cycle memory | 1.90x | 4.09x (`statemate`) | 1.01x (`nsichneu`) |
| Second instruction per cycle | 1.25x | 1.49x (`aha-mont64`) | 1.03x (`nsichneu`) |
| Branch predictor | 1.14x | 1.35x (`edn`) | 1.00x (`nsichneu`) |
| Prefetchers | 1.05x | 1.46x (`nettle-sha256`) | 0.96x (`qrduino`) |
| Second way in the data cache | 1.02x | 1.10x (`huffbench`) | 0.99x (`slre`) |
| Out-of-order execution, one wide | 0.99x | 1.26x (`nettle-aes`) | 0.92x (`qrduino`) |

One program is last in four of the seven rows. `nsichneu` consists of 21 KiB of code with little repetition nearby, and nearly every technique here relies on repetition.

The kernels give the other two parts: the most a component can do, and where it does nothing.

![Speedup of each component on the kernel written to demonstrate it](img/gains.svg)
*Speedup of each component on the kernel written to demonstrate it, against the same machine without that component (1.00x: no change).*

![Cycles of each component on a kernel that does not benefit from it](img/no_help.svg)
*Cycles of each component on a kernel that does not benefit from it, relative to the same machine without that component (1.00: no change; higher is slower).*

The best case is the L2 on `ws_walk` (3.75x), then a second cache way on `conflict` (3.64x). The limits run from no change at all (two-wide on `code_walk`, which only waits for instructions: 1.00) to 6.56 times the cycles (prefetchers above the L2 on `incl_victim`). None of those is a defect. Each is a component doing its job on a program that doesn't reward it.

## Future work

- **Faster recovery from mispredictions:** redirect fetch when the branch executes rather than when it retires. This is what makes one-wide out-of-order execution lose to the pipeline on real programs.
- **A return-address stack**, to predict returns from functions that are called from several places.
- **Store-to-load forwarding:** hand a store's data straight to a later load that needs it.
- **Several misses in flight at once**, so that the out-of-order core can overlap its waits for memory.
- **A fetch queue**, so that instruction pairs can cross a cache line and dispatch is less tied to fetch.
- **History-based branch prediction**, which can learn patterns such as an alternating branch.
- **Several cores** sharing the inclusive L2, with an MSI protocol so that their private caches never disagree about a line.
- **Atomic instructions and shared data**, with a golden model extended to programs whose cores communicate.
- **Larger programs on the processor itself.** The SPEC traces give miss rates only; running programs of that kind for cycles needs far more than 64 KiB of memory.
- **A more complete instruction set and system:** multiply and divide, interrupts and virtual memory.

## How this was built

Everything after the original course project was built with Claude Code as an AI coding assistant. I set the direction and the rules: the instruction set, the tools, one feature per phase, simulation only, which DDCA lectures to follow, and where each component stops. I reviewed and committed every step. The assistant wrote much of the RTL, tools, tests and docs within those rules. What made that trustworthy is everything in "Checking the checks": a golden model that must agree on every instruction, 1,000 random programs, and 198 planted bugs that all had to be caught.

## The final machine at a glance

| | |
| --- | --- |
| Instruction set | RV64I, with traps and the registers that record them |
| Processors | A five-stage pipeline; an out-of-order core with a reorder buffer, one or two instructions wide |
| Memory system | Instruction and data caches; four replacement policies; write-back or write-through, with or without allocation; write buffer; victim buffer; optional L2, inclusive or not; next-line and stride prefetchers |
| Total gain | 10.2x over the same pipeline without caches on 19 real programs (4.2x to 18.0x), 11.8x on 15 kernels (geometric means) |
| Checked on every run | Commit trace, final memory contents, cache model, invariants inside the design |
| Tests | 14 directed programs, 21 kernels and 1,000 random programs, on 3 processors in 30 to 34 machine arrangements each |
| Sweeps | 903 processor runs on 43 machines; the cache model reproduces the hardware's counts in every one |
| Real programs | 19 Embench programs on 28 machines (532 runs), and 49 SPEC CPU traces through the cache model |
| Planted bugs | 198 of 198 caught |

## Wrap-up

Three parts and eleven phases took a course project's eight-instruction pipeline to a two-wide out-of-order RV64I core with two levels of cache. Along the way the obvious choice repeatedly turned out to be the wrong one for some program: more ways meant more misses, a cache as large as the data missed on every access, random replacement beat LRU, out-of-order execution lost to a simple pipeline, and an inclusive L2 evicted the line the program used most. Each of those was visible only because it was measured, and credible only because the checks themselves were tested.

**The main lesson:** every optimisation is a bet about the program, so it should be tested on the program that makes it lose.

My thanks once more to Prof. Onur Mutlu, whose lectures this project followed from start to finish.

The code and every number in this series are on GitHub: [github.com/IamSid44/Cache-22](https://github.com/IamSid44/Cache-22).
