---
title: The need for speed
slug: cache-22-part-2
date: 2026-11-17
description: Caches, branch prediction, prefetching, out-of-order execution and two instructions per cycle, and the measured effect of each on a RISC-V core.
series: Cache-22: building an out-of-order RISC-V processor
part: 2
og_image: img/real_steps.png
draft: false
---

## Previously, on Cache-22

The series starts from a course project: a single-cycle (sequential) RV64 core, later pipelined into five stages, both supporting eight instructions. [Part 1](../cache-22-part-1/) built on that pipeline. It added a Python **golden model** whose **commit trace** (one line per completed instruction) the processor must match line for line, extended the core to all of **RV64I**, the 64-bit base RISC-V instruction set, and added **precise exceptions**. Throughout Part 1, memory answered in the same cycle it was asked, which no real memory does.

This part removes that assumption, measures what it costs, and then recovers the performance with five techniques that modern processors use: caches, branch prediction, prefetching, out-of-order execution and superscalar execution.

<div class="callout callout-credit" markdown>

**Standing on the shoulders of giants.** Every idea in this part comes from Prof. Onur Mutlu's *Digital Design and Computer Architecture* (DDCA) lectures at ETH Zürich, Spring 2025: the caches, the 2-bit counter, the three ways to grade a prefetcher, Tomasulo's algorithm and the reorder buffer. I watched each lecture before starting its phase, and the design follows them. They're free: the [course page](https://safari.ethz.ch/ddca/spring2025/doku.php?id=start), the [Spring 2025 playlist](https://www.youtube.com/playlist?list=PL5Q2soXY2Zi9Eo29LMgKVcaydS7V1zZW3) and [the channel](https://www.youtube.com/@OnurMutluLectures). Two textbooks filled the gaps: Patterson and Hennessy's *Computer Organization and Design: The Hardware/Software Interface, RISC-V Edition*, and Harris and Harris's *Digital Design and Computer Architecture, RISC-V Edition*.

</div>

Terms used below:

- **IPC** (instructions per cycle) is how many instructions complete per cycle on average.
- The **real programs** are the 19 C programs of [Embench 1.0](https://github.com/embench/embench-iot), a public suite for small processors: image decoding, cryptography, compression, sorting, numerics and others. All 19 were compiled for this processor and run on every machine in this part. They show what each component is *worth*, so each set of results starts with them.
- A **kernel** is one of the project's small benchmark programs, each written so that one part of the machine visibly changes its cycle count. Fifteen of them are used in this part. They show *why* a component helps, or does not.
- The five pipeline stages are fetch (**IF**), decode (**ID**), execute (**EX**), memory (**MEM**) and write back (**WB**).
- In the pipeline of Part 1, fetch always continues with the next instruction in memory (static predict-not-taken), and branches and jumps are resolved in EX. A taken branch or jump therefore **flushes** (discards) the two instructions fetched behind it, at a cost of two cycles.

Everything runs in simulation, and every result is a count of clock cycles from a run that also produced the correct answer.

## Phase 3: the memory wall

### The problem: memory is slow

Real memory is far slower than a processor. In Phase 3 the ideal memory was replaced with one that takes **10 cycles** for every transfer. Because the pipeline fetches an instruction from memory every cycle, every program ran about **ten times slower**, whatever it computed: the real programs by a factor of 9.9 on average, from 0.60–0.98 IPC down to 0.07–0.09.

The processor now spends most of its time waiting. This gap between a fast processor and a slow memory is known as the **memory wall**.

### The idea: a small, fast copy close by

Programs have **locality**: data used recently is likely to be used again soon (**temporal** locality, as in a loop), and so is the data next to it (**spatial** locality, as in an array read in order).

Think of a library. Main memory is the basement stacks: everything is there, but every trip is slow. A **cache** is a small shelf beside your desk holding copies of what you have been reading. If the book is on the shelf, that is a **hit**, answered in the same cycle. If not, it is a **miss**: a trip to the basement, fetching a whole box rather than one page, because the neighbouring pages are likely to be wanted next. That box is a **line**: 32 bytes here, which is four 8-byte **doublewords** or eight instructions.

Cache-22 has two 1 KiB caches (32 lines each), one for instructions and one for data, because fetch and data access happen in the same cycle in different stages. Each cache is divided into **sets**, and part of the address selects the one set a line may occupy. The first cache is **direct-mapped**: one line per set.

<details markdown="1">
<summary>Deep dive: the address split (tag, index and offset)</summary>

The cache divides each address into three fields:

- the **offset**: which byte inside the line;
- the **index**: which set the line must go in;
- the **tag**: all remaining upper bits, stored with the line so that the cache can tell apart lines that share a set.

With 32-byte lines (2⁵) and 32 sets (2⁵), that is 5 offset bits, 5 index bits, and the rest is tag. As an example, the `conflict` kernel has an array `A` starting at `0x4000`, so `A[37]` is at `0x4000 + 37 × 8 = 0x4128`:

```text
address 0x4128 = 0100 00|01 001|0 1000
                 tag      index  offset
tag    = 0b010000 = 0x10
index  = 0b01001  = 9        -> set 9
offset = 0b01000  = 8        -> byte 8 of the line, its second doubleword
```

`B[37]`, 4,096 bytes further on at `0x5128`, has the same index (9) and a different tag (`0x14`). Both compete for set 9, which matters for the `conflict` kernel below.

</details>

![Inside the cache: an address is split into tag, set index and byte offset; the set's tags are compared; a hit answers in the same cycle, a miss chooses a victim and fetches the line, with optional victim buffer, write buffer and prefetcher](img/cache.svg)
*Structure of the cache module, which serves as both the instruction cache and the data cache. The address is split into tag, set index and byte offset, and the tags of the selected set are compared; a hit returns data in the same cycle, and a miss selects a victim and fetches the line from memory. Phase 3 uses the plainest form; the prefetcher port is added in Phase 5, and the victim and write buffers in Part 3.*

### The tricky bit: what does a pipeline do while it waits?

On an **instruction miss**, fetch keeps asking and sends empty slots (**bubbles**) down the pipeline, while the instructions already inside carry on. On a **data miss**, *every* stage holds, so that the forwarding paths of Part 1 (which pass a fresh result directly to a following instruction) keep their values.

A store updates the line in the cache and marks it **dirty**: it must be written back to memory before it is evicted, or the store is lost. A miss whose victim is clean costs 12 cycles. By the end of this phase, every program was run under **eight memory arrangements**, including a one-line cache and random memory delays, and had to produce an identical commit trace in each.

<details markdown="1">
<summary>Deep dive: what happens on a miss</summary>

With the default policies (LRU replacement, write-back, write-allocate, no write buffer), a miss starts a refill. The cache:

1. chooses a victim in the set: an empty way if there is one, otherwise the least recently used line;
2. if the victim is dirty, keeps a copy and writes it back to memory first;
3. requests the 32-byte line from memory, addressed by its first byte;
4. installs it with its tag, valid set and dirty clear, as the most recently used line of its set.

The waiting access then hits in the following cycle. A clean miss therefore costs memory latency + 2 cycles, 12 here: one cycle to start the miss, 10 for memory, and one after the line arrives. A dirty victim adds latency + 1, or 11 more cycles, for the write-back.

A store that hits writes the cached line and sets its dirty bit; memory is updated only when that line is evicted. A store that misses brings the line in first and then writes it. In `array_sum`, 512 of the 4,608 misses (about one in nine) also write back a dirty line, so a miss costs about 13 cycles on average.

</details>

### Results

The two caches make the machine **6.8x faster** on the real programs and **6.0x** on the kernels. Both are **geometric means**: an average that multiplies ratios instead of adding them, so that "2x faster" and "2x slower" cancel out.

**Most of the gain comes from the instruction cache.** Every instruction has to be fetched, while only about one in six of the real programs' instructions reads or writes data. The gain therefore depends mainly on how well a program's code fits in 1 KiB. On average 3.6% of fetches still miss. `aha-mont64`, a small arithmetic program that hardly ever misses, gains 9.7x. `nsichneu`, which runs through 21 KiB of code, misses on 16% of its fetches and gains only 3.6x.

**The data cache helps as much as the access pattern allows.** The real programs miss on 7.8% of their data accesses on average, from almost none to 53% (`nettle-aes`, which looks values up in scattered table entries). The kernels show the patterns behind such numbers one at a time:

| Kernel | What it does | Data misses |
| --- | --- | ---: |
| `array_sum` | Walks an array in order: one miss per line, then three hits | 25% |
| `list_walk` | Follows a linked list whose nodes are scattered | 50% |
| `stride_walk` | Reads one doubleword every 64 bytes, so no two reads share a line | 100% |
| `conflict` | Reads two small arrays alternately | 100% |

A miss rate does not say what the misses cost. `array_sum` misses on a quarter of its accesses, yet spends 52% of its cycles waiting for the data cache.

### A second way

Some misses are not caused by a lack of room, but by two lines that must share one place. The `conflict` kernel isolates this.

`conflict`'s two arrays total 1 KiB, so they would fit. But they sit exactly 4,096 bytes apart, so `A[i]` and `B[i]` always map to the same set and compete for its single line: every read evicts the line the next read needs, and all 7,808 accesses miss. This is the classic A, B, A, B conflict pattern.

The remedy keeps the same 1 KiB but uses half as many sets (16), each holding two lines (**ways**): a **2-way set-associative** cache. `conflict` drops to 32 misses (one per line, the first time it is used) and runs **3.6x faster**. When a full set needs room, the line used longest ago is evicted: **LRU** (least recently used).

![The data cache, direct-mapped and with two ways: the share of data accesses that miss for each kernel; conflict falls from 100% to almost nothing, stride_walk stays at 100%](img/caches.svg)
*Share of data accesses that miss, per kernel, for a 1 KiB data cache that is direct-mapped (32 sets of one line) or 2-way set-associative (16 sets of two lines), on the in-order pipeline with a 10-cycle memory. The second way removes nearly all of `conflict`'s misses and none of `stride_walk`'s, which touches far more lines than 1 KiB can hold.*

`sieve` behaves differently: with two ways it misses slightly *more*, 886 times against 865. At the same size, two ways means half as many sets, so some lines that used to occupy different sets now compete for one. This effect returns in Part 3.

**Real programs gain far less: 1.02x on average and 1.10x at best.** The second way does remove misses, taking the average from 7.8% of data accesses to 6.5%. But the real programs spend only 8% of their cycles waiting for data in the first place, so there is little time to save. Part 3 looks at much larger programs, for which a second way matters more.

## Phase 4: branch prediction

### The problem: choosing the next pc before decoding

Fetch must choose the next **pc** (program counter, the address of the next instruction) in the same cycle it *starts* fetching the current one, before it knows whether that instruction is a branch. The pipeline always chose the next instruction in memory, so every taken branch and jump cost two flushed cycles. `loop_nest`, three nested loops, ran at 0.67 IPC, and a third of its cycles were lost to these flushes.

### The idea: predict from the pc

A good barista starts the usual order as soon as a regular walks in. If the customer orders something else today, the drink is discarded: a wrong guess costs time, never the wrong drink.

A **branch predictor** works from the pc alone. Cache-22's is a **branch target buffer (BTB)**: a 64-entry table indexed by the pc, where each entry holds a tag, the address the instruction went to last time, and a small counter recording whether it is usually taken. If the pc matches an entry whose counter says "taken", fetch continues at the stored target.

![The branch predictor: a 64-entry table indexed by low pc bits, each entry holding valid, tag, target and a 2-bit counter; the counter's four states from strongly not taken to strongly taken](img/predictor.svg)
*The branch target buffer: 64 entries indexed by low-order pc bits, each holding a valid bit, a tag, a target address and a 2-bit counter, together with the four states of the counter, from strongly not taken (0) to strongly taken (3).*

### Why two bits, not one

The counter counts up when the branch is taken and down when it is not, saturating at 0 and 3, and predicts "taken" at 2 or 3. Remembering only the last outcome (one bit) handles loops poorly. A loop branch is taken many times, then not taken once at the exit. A single bit flips at the exit, so the prediction is wrong there *and* on the first iteration of the next run of the loop. Two bits only move from 3 to 2 at the exit, so the next run starts correctly predicted: one misprediction per run instead of two. For a loop of N iterations, that is the textbook accuracy of (N-1)/N against (N-2)/N.

<details markdown="1">
<summary>Deep dive: a BTB entry, its index and its counter</summary>

Instructions are four bytes long, so the two lowest pc bits are always zero. The entry is selected by the next six bits, pc[7:2], and the bits above them, pc[63:8], are stored as the tag:

| Field | Width | Purpose |
| --- | ---: | --- |
| valid | 1 bit | the entry is in use |
| tag | 56 bits | distinguishes pcs that share an entry |
| target | 64 bits | where the instruction went the last time it was taken |
| counter | 2 bits | predicts taken at 2 or 3 |

Training uses the real outcome. A taken instruction that matches its entry counts up and refreshes the target. A taken instruction that does not match takes the entry over, with the counter at 3. A not-taken instruction that matches counts down; one that does not match changes nothing, so a branch that is never taken never occupies an entry.

A new entry starts at 3. The textbook counter starts at "weakly taken" (2), and an entry here is created by a taken outcome, so 2 plus that outcome gives 3. Starting at 2 instead would make an alternating branch bounce between 2 and 1 and be mispredicted every time, rather than half the time.

</details>

### The tricky bit: the table can be wrong in any way

An entry can go stale, and in test configurations with shortened tags two instructions can share one, so the table may claim that an ordinary `add` is a taken branch. For *every* instruction, therefore, EX computes the real next pc and compares it with the one fetch followed. That single comparison catches a wrong direction, a wrong target and a branch that was never there, and a mismatch flushes the wrong path as in Part 1. The in-order core also **trains** the table in EX, with what really happened.

In a test mode that replaces a quarter of all predictions with nonsense, the commit trace must not change. Because recovery hides every wrong prediction, a poor predictor would still pass every program, only more slowly, so the predictor's policy is checked by its own testbench.

### Results

![Mispredictions per 1,000 instructions on nineteen real programs with no predictor, a 1-bit predictor and 2-bit counters; the means are 155, 61 and 54](img/real_branch.svg)
*Mispredictions per 1,000 instructions (MPKI) on the 19 Embench programs, for the in-order pipeline with no predictor, a 64-entry BTB that predicts the last outcome (1 bit), and the same BTB with 2-bit counters. Each misprediction costs two cycles. The last group is the arithmetic mean.*

**The predictor makes the real programs 1.14x faster**, and up to 1.35x (`edn`, signal processing). It removes two thirds of their mispredictions: from 155 per 1,000 instructions to 54, which lowers their cost from 17% of all cycles to 6%. The mispredictions that remain have two main sources.

- **Arithmetic done in software.** 19% of conditional branches are still mispredicted, and on average half of those lie in the routines that multiply and divide. RV64I has no instructions for either, so the compiler calls a routine that works through a number bit by bit and branches on each bit. Those bits follow no pattern that a counter could learn.
- **A table that is too small.** Of the jumps and returns, 36% are still mispredicted, in most cases because the instruction is no longer in the table: the programs contain more branches than its 64 entries, and another branch has taken the place. `nsichneu`, with its 21 KiB of code, is the extreme case. Each branch has been replaced by the time it comes round again, and the predictor achieves nothing at all. The other wrong jumps are almost all returns from a function that was last called from somewhere else.

**The kernels show what a 2-bit counter can and cannot learn.**

- **Loop branches.** `loop_nest` falls from **4,607** mispredictions to **160**, and its IPC rises from 0.67 to 0.98. The 160 are the loop exits (144 runs of the inner loop, 12 of the middle loop and one of the outer loop) plus three first encounters. The 1-bit predictor mispredicts **314** times, almost exactly twice as often, as the argument above predicts.
- **Alternating branches.** `branch_alt` contains a branch that alternates between taken and not taken, 2,500 times. The 1-bit predictor mispredicts it every time and the 2-bit counter about half the time. Learning the pattern requires a predictor that records history, which was left out of scope deliberately.
- **Returns.** `calls` still mispredicts 1,611 of its 9,601 jumps, almost all of them returns from the one function that is called from two places, whose return address alternates.

<details markdown="1">
<summary>Deep dive: mispredictions, kernel by kernel</summary>

![Wrong guesses per 1,000 instructions for each kernel, with no predictor, a 1-bit last-outcome predictor and 2-bit counters](img/branch.svg)
*Mispredictions per 1,000 instructions on the kernels with the most control flow, for the same three configurations.*

In numbers, the 1-bit predictor makes 2,501 mispredictions on `branch_alt` (50.0% of its branches) and the 2-bit counter 1,252 (25.0%). On `calls`, IPC goes from 0.50 to 0.84. `array_sum` improves only from 0.40 to 0.43 IPC, because its time goes to cache misses.

The sources of the real programs' mispredictions were found by replaying each program's branches through a software model of the predictor. The model mispredicts exactly as many branches as the hardware does, on all 19 programs.

</details>

## Phase 5: prefetching

### The idea: fetch the next line before it is asked for

`array_sum` misses once per line, in order, for its whole run. A pattern this regular can be anticipated. **Prefetching** fetches a line before the program asks for it. Two prefetchers were built:

- **Next-line:** whenever line L is used, request line L + 1.
- **Stride:** a small table, indexed by the pc of each load or store, records that instruction's last address and the step between its last two addresses (the **stride**). Once the same stride has repeated twice, it requests the address **four strides ahead**. A 2-bit confidence counter keeps it silent until the pattern is established.

The prefetcher only *proposes* lines; the cache decides whether and when to fetch them, so a prefetch can never change a result. However, only one line can be in transit per cache, so a real miss can be delayed behind a useless prefetch. This matters in the results below. In the measurements, the stride configuration keeps next-line prefetching for instructions and uses the stride prefetcher for data.

<details markdown="1">
<summary>Deep dive: the stride prefetcher's table</summary>

Each cache has its own prefetcher. The stride table has 16 entries, selected by pc[5:2] of the load or store and tagged with its full pc:

| Field | Meaning |
| --- | --- |
| pc | the instruction that owns the entry |
| last address | the address it used last time |
| stride | the step it has settled on |
| confidence | 2 bits, 0 to 3 |

On each access by that instruction, the difference from the last address is compared with the stored stride. A match raises the confidence, up to 3. A mismatch lowers it, and the new difference is adopted as the stride only once the confidence is already 0. A matching access proposes address + 4 × stride if the confidence is now 2 or more and the stride is not zero.

Each load in the `array_sum` loop advances by 32 bytes, so its first proposal comes on its fourth access (entry created, stride adopted, then two matches) and asks for the line four lines ahead. At the end of a pass, the jump back to the start of the array lowers the confidence by one but does not stop the proposals.

</details>

### How a prefetcher is graded

Three measures describe a prefetcher:

- **Accuracy:** of the lines prefetched, how many were used.
- **Coverage:** of the misses the program would have had, how many the prefetcher removed.
- **Timeliness:** of the prefetched lines that were used, how many arrived before they were needed.

<details markdown="1">
<summary>Deep dive: accuracy, coverage and timeliness, precisely</summary>

A prefetched line carries a mark until its first use, which is enough to count all three:

| Measure | Definition |
| --- | --- |
| Accuracy | prefetched lines later used / prefetches issued |
| Coverage | prefetched lines used / (prefetched lines used + remaining misses) |
| Timeliness | used prefetches that arrived before they were needed / all used prefetches |

A prefetched line that the processor asks for while it is still in transit counts as accurate and as covering a miss, but not as timely. `array_sum` shows how the three separate:

| Prefetcher | Issued | Remaining misses | Accuracy | Coverage | Timely |
| --- | ---: | ---: | ---: | ---: | ---: |
| next-line | 4,608 | 9 | 99.8% | 99.8% | 0.0% |
| stride, four ahead | 3,945 | 697 | 99.1% | 84.9% | 100.0% |

</details>

### Results

![Cycles relative to no prefetching on nineteen real programs, for next-line and stride prefetchers; the geometric means are 0.97 and 0.95](img/real_prefetch.svg)
*Cycles on the 19 Embench programs with a next-line prefetcher and with a stride prefetcher for data, relative to the same machine without prefetching (in-order pipeline, 2-way data cache, 2-bit predictor, 10-cycle memory). Values below 1.00 are faster; gmean is the geometric mean.*

**The prefetchers make the real programs 1.05x faster on average.** That is less than one might expect, and the reasons are instructive.

- **Most of the gain is in fetching instructions.** Code is usually sequential, so the next line is a good guess. The best case, 1.46x, is `nettle-sha256`, whose long straight-line code goes from 11,890 instruction misses to 347.
- **Most of these prefetches arrive late.** On average, instruction misses fall to 34% of their former number, but the time spent waiting for instructions only to 76%. A line holds eight instructions, about eight cycles of work, and takes 12 cycles to arrive. The next line is therefore usually still in transit when it is needed.
- **Useless prefetches cost time.** Only one line can be in transit, so a real miss has to wait behind a wrong guess. `qrduino`, whose code jumps about, spends 1.6 times as long waiting for instructions and becomes 4% slower. `nettle-aes` reads scattered table entries: next-line prefetching makes it 18% slower, while the stride prefetcher finds no pattern, stays silent and avoids the loss.
- **The stride prefetcher pays on arrays.** On `matmult-int`, a matrix multiplication, it cuts data misses from 5,057 to 1,849. The next-line prefetcher raises them to 6,464, because a walk down a column skips over the next line.

**The kernels isolate each of these effects.**

- **Accurate but late.** With next-line prefetching, `array_sum` drops from **4,608** data misses to **9**. Its prefetches are **99.8% accurate** and **0% timely**: the loop consumes a line about every 11 cycles and a line takes 12 cycles to arrive. It helps nonetheless, since a partial wait is shorter than a full miss. The stride prefetcher, asking four lines ahead, is 100% timely, and `array_sum` goes from **0.43 to 0.74 IPC**.
- **Wrong every time.** `stride_walk` reads one doubleword every 64 bytes, so the next line is never wanted. The next-line prefetcher fetches it anyway, 7,680 times, and the kernel becomes **46% slower**. The stride prefetcher learns the 64-byte step and takes it from 0.23 to 0.31 IPC.
- **Nothing to learn.** On `list_walk` each next address is stored *in* the data. The next-line prefetcher is 7% accurate and costs 17%; the stride prefetcher issues nothing and costs nothing.

<details markdown="1">
<summary>Deep dive: prefetching, kernel by kernel</summary>

![Cycles relative to no prefetching, for next-line and stride prefetchers, on the kernels that change by more than 3%](img/prefetch.svg)
*The same comparison on the kernels whose cycle count changes by more than 3%.*

</details>

Accuracy alone is therefore not enough: a prefetch must also be issued early enough to cover the memory latency.

One kind of waiting remains. In `miss_indep`, each iteration has one load that misses and eight instructions that do not depend on it, and the in-order pipeline still stalls on every miss.

## Phase 6: out-of-order execution

### The problem: one waiting instruction holds up the rest

The pipeline executes strictly in fetch order: when one instruction waits, everything behind it waits, *including work that does not depend on it*. This is the core of `miss_indep`:

```text
ld   t1, 0(t0)        # likely cache miss
add  s1, s1, t1       # the only user of the loaded value
addi a0, a0, 3        # 8 instructions that don't depend on the load
addi a1, a1, 5
xori a2, a2, 0x55
...
```

The pipeline reaches the `add` and stalls. The eight instructions behind it could execute, but do not.

### The idea: Tomasulo's algorithm with a reorder buffer

The solution separates three questions that the pipeline answers together. In what order do instructions *enter*? Program order. In what order do they *compute*? Whenever their inputs are ready. In what order do their results become *architecturally visible*? Program order again. A restaurant kitchen is a useful analogy:

| In the kitchen | In the processor |
| --- | --- |
| The waiter takes orders in arrival order and gives each a numbered ticket. | **Dispatch**: instructions enter in program order, each receiving the next entry in the **reorder buffer (ROB)**. The entry's number is its **tag**. |
| A dish that needs another cook's sauce waits on the rail with a note: "waiting for ticket 5". | A **reservation station (RS)** holds an instruction whose missing operand is recorded as a tag instead of a value. |
| Cooks prepare whichever dish has all its ingredients, oldest ticket first. | **Execute** out of order: the oldest *ready* station goes to the ALU. |
| Finished food goes on the pass and its ticket number is called; anyone waiting for ticket 5 takes it. | The **common data bus (CDB)** broadcasts each result with its tag. Waiting operands compare tags and capture the value. |
| Plates wait on the pass, and tables are served strictly in ticket order. | Results wait in the ROB. **Retirement** happens in order, from the ROB's head, and only then is the register file written. |

This is **Tomasulo's algorithm with a reorder buffer**. The reorder buffer is what makes it safe: execution can proceed in any order, while the architectural state, and the commit trace, change strictly in program order.

![The out-of-order core: fetch and rename in program order, reservation stations and a load/store queue executing out of order, results broadcast on the common data bus, and the reorder buffer retiring in program order](img/core_ooo.svg)
*Block diagram of the out-of-order core. Fetch, decode and rename proceed in program order; the reservation stations and the load/store queue issue out of order; results are broadcast on the common data bus; and the reorder buffer retires in program order. The figure shows the two-wide form of Phase 7.*

### Renaming: a register name is only a label

At dispatch, each source register is looked up in the **register alias table (RAT)**: either its value is already architectural, or the RAT names the tag that will produce it. The RAT is then updated to record that the newest version of the destination register comes from *this* instruction's tag.

Suppose `add a0, a1, a2` receives ROB entry 5, so the RAT records "a0 comes from tag 5". Then `sub a3, a0, a4` arrives and waits for tag 5. Then `li a0, 7` arrives and points the RAT at its own tag. Even if `li` finishes first, `sub` is unaffected: it waits for *tag 5*, not for "whatever is in a0". The false dependences created by reusing a register name disappear, and only the true ones remain.

![The life of an instruction: dispatch, wait, execute, complete and retire, followed through an example where add a0 is in ROB entry 5 and sub reads a0 by waiting for tag 5 on the bus](img/ooo_life.svg)
*The life of one instruction through dispatch, wait, execute, complete and retire, for the example in the text: `add a0` occupies ROB entry 5, and `sub` obtains `a0` by matching tag 5 on the common data bus.*

<details markdown="1">
<summary>Deep dive: what the ROB, RAT and reservation stations hold</summary>

| Structure | Per entry | Entries (16-entry core / 32-entry core) |
| --- | --- | ---: |
| ROB | pc, instruction, result, done flag, exception and its cause, whether it writes a register or is a load, store or system instruction, the real next pc and a mispredicted flag | 16 / 32 |
| RAT | per architectural register: a busy bit and the tag of its newest producer | 32 / 32 |
| Reservation station | operation, each operand's value or the tag it waits for, immediate, pc, predicted next pc, and its own tag | 8 / 16 |
| Load/store queue | load or store, base and data (each a value or a tag), computed address, access size, its own tag | 8 / 16 |

A tag is a ROB index: 4 bits with 16 entries. Each cycle, the result on the common data bus is announced with its tag; every waiting operand compares that tag with its own and captures the value on a match. The ALU's result is on the bus in the cycle it executes, so a dependent instruction can execute in the next cycle. Dispatch also checks the bus, so an operand announced in the same cycle is not missed. At width 1 there is one bus, and a completing load has priority over the ALU.

</details>

### Loads and stores: memory cannot be renamed

A store's memory address is known only once it has been computed, so loads and stores follow a stricter rule:

- A **store** writes memory only when it retires, so a store on a wrong path costs nothing to undo.
- A **load** may read the cache only once the address of **every older store** is known and none of them overlaps the bytes it reads. If one overlaps, the load waits until that store has retired, then reads the cache.

There is no store-to-load forwarding: a waiting store's value is never passed directly to a load. This is the conservative end of the design space: some loads wait longer than necessary, and no load ever has to be re-executed.

<details markdown="1">
<summary>Deep dive: when a load may read the cache</summary>

The load/store queue holds loads and stores in program order. Before a load accesses the cache, every older store in the queue is checked. An older store blocks the load if:

- its address has not been computed yet, or
- the byte ranges overlap: store address < load address + load size, and load address < store address + store size.

For example, an `sd` to `0x100` writes bytes `0x100` to `0x107`, so a later `lw` from `0x104` must wait, while an `lw` from `0x108` may proceed. A load blocked by an unknown address waits until that address is computed and is then checked again; a load blocked by an overlap waits until the store has retired and written the cache, then reads the cache normally. A load's value, and whether it faults, therefore always come from the memory system, never from a value held in the queue. Stores write the cache only at retirement, one per cycle, from the ROB head.

</details>

### Recovery happens at the head

Only the instruction at the ROB head can change registers or memory, and only as it retires. Exceptions are therefore precise with very little extra logic: a fault is recorded in the ROB entry, and when that entry reaches the head, everything younger is discarded, with nothing to undo. Mispredicted branches use the same mechanism and are repaired when the branch *retires* rather than when it executes, which is simple and safe but costs cycles. The out-of-order core trains the branch predictor at retirement (the in-order core trained it in EX), so the predictor learns only from instructions that really executed.

Because the core produces the same commit trace, every existing test applied unchanged. It was also run with a two-entry ROB, which is almost always full, and on 10,000 additional random programs (17.5 million instructions).

<details markdown="1">
<summary>Deep dive: recovery at the ROB head</summary>

| Instruction at the head | Action |
| --- | --- |
| Done, no exception | Write the register file, or memory for a store; free the entry |
| Done, and fetch went the wrong way after it | The same, then discard everything younger and restart fetch at the correct next pc |
| Raised an exception | Discard everything, write `mepc`, `mcause` and `mtval`, and restart fetch at `mtvec` |

Discarding means emptying the ROB, the reservation stations, the load/store queue and fetch, and clearing the RAT, so that every register maps to the architectural register file again. Nothing younger than the head has written a register, memory or a CSR, so there is nothing to undo. An instruction that faults on a wrong path never reaches the head and so never traps. The predictor is trained from the head as instructions retire. CSR instructions and `mret` are serialised: each is dispatched only into an empty ROB and retires before anything else is dispatched.

</details>

### Results

With the same caches, predictor and prefetchers, replacing the in-order core with the 32-entry out-of-order core makes the real programs **slightly slower**: 0.99x on average, with 15 of the 19 losing. The kernels become **1.03x faster**.

The gain is small for a structural reason. This core still dispatches **one** instruction per cycle and retires **one**, so it can never exceed 1.00 IPC, and the in-order pipeline already comes close whenever nothing stalls it. Out-of-order execution removes waiting; it does not remove work.

The loss has a specific cause: **mispredictions cost more**. A misprediction is repaired when the branch retires, about one cycle later than the pipeline repairs it. In the alternating-branch kernel `branch_alt` that is 1,252 extra cycles for 1,253 mispredictions, and on the real programs that lose, the median is 0.9 extra cycles per misprediction. In exchange, the core can hide only waits for data, and the real programs spend just 7% of their cycles on those. Where there is more to hide, it wins: 1.26x on `nettle-aes`, which spends half its time waiting for data, and 1.12x on `crc32`.

The kernels show the two sides separately:

- **Gains where there is independent work behind a wait.** With the 16-entry ROB, `miss_indep` needs **26% fewer cycles** (51,836 down to 38,242; IPC 0.59 to 0.79), and `list_walk` 22% fewer.
- **No change elsewhere.** Eight of the fifteen kernels are within 1% of the in-order core.
- **Losses where branches are hard to predict.** `branch_alt` and `calls` are 6% slower.
- **A larger window is not automatically better.** With 32 entries, `array_sum` is 12% *slower* than with 16. Its loads run further ahead and compete with the prefetcher for the single line transfer the cache can have in progress, and its real misses double, from 752 to 1,596.

The remaining limit shows in a pair of kernels. `ilp_chains` and `dep_chain` contain the same instructions, arranged as four independent chains of arithmetic or as one long chain. On this core they take the same time to within 25 cycles. The core can find four independent operations, but it has one ALU and handles one instruction in and one out per cycle.

## Phase 7: two instructions per cycle

### The idea: two of everything

A core that takes in one instruction and retires one per cycle cannot average more than one, so every stage is widened to handle two: a **superscalar** core. The two-wide machine is not a new design: it is the 32-entry out-of-order core with its `WIDTH` parameter changed from 1 to 2. Two instructions that travel together are a **pair**, the older one first.

### The tricky bit: what may the second instruction do?

Nearly all of the work went into the rules for the second instruction of a pair:

- **Fetch.** It comes from the same cache access as the first, so both must lie in the same 32-byte line. If the first is predicted to be a taken branch, the pair ends there.
- **Rename.** Both look up the RAT in the same cycle, before it reflects the first. If the second reads what the first writes, it waits for the first one's tag. If both write the same register, the RAT must end up pointing at the second.
- **Retire.** The second retires alongside the first only if it needs nothing special: no store, no exception, no system instruction. Stores, exceptions and system instructions still retire one per cycle at the head, through the logic already verified in Phase 6.

The purpose of the last rule is that everything that makes retirement delicate stays on the path that was already verified.

<details markdown="1">
<summary>Deep dive: renaming, dispatching and retiring a pair</summary>

Both instructions read the RAT in the same cycle, before it reflects the first one's destination:

| Case | Example | Handling |
| --- | --- | --- |
| The second reads what the first writes | `addi a0, a0, 1`; `addi a1, a0, 1` | The second ignores the RAT for that operand and waits for the first one's tag |
| Both write the same register | `li a0, 1`; `li a0, 2` | The RAT ends up pointing at the second |
| The second writes what the first reads | `addi a1, a0, 1`; `li a0, 50` | Nothing special: the first has already read the RAT |

The pair is dispatched together only if there is room for both: two ROB entries, and two free reservation stations or queue entries if both need the same kind. Otherwise the first goes alone, the second follows a cycle later, and fetch waits one cycle. A system instruction is always dispatched alone.

The second retires with the head only if the head retires without redirecting fetch, and the second is done, raised no exception, and is neither a store nor a system instruction. It may itself be a mispredicted branch; then both retire and everything younger is discarded. If both write the same register, the register file keeps the younger value.

</details>

![Two instructions per cycle: what the second slot may do at fetch, rename, execute and retire, and when it has to stay behind](img/ooo_pair.svg)
*What the second instruction of a pair may do at fetch, rename, execute and retire, and the conditions under which it is held back. At width 1 the second slot is never used; the RTL is the same.*

At width 1, every kernel takes exactly its previous cycle count, and 35 directed sequences of interacting neighbours, each placed at three positions in memory because pairing depends on where code lies (105 checks), test the pairing rules.

### Results

**Every real program gains.** The two-wide core is **1.25x faster** than the one-wide core on average and up to 1.49x (`aha-mont64`). That makes it 1.23x faster than the in-order pipeline.

![Speedup of the one-wide and two-wide out-of-order cores over the in-order pipeline on nineteen real programs](img/real_cores.svg)
*Speedup of the one-wide and the two-wide out-of-order core over the in-order pipeline on the 19 Embench programs, with the same caches, branch predictor and prefetchers. The dashed line at 1.0 is the in-order pipeline; gmean is the geometric mean.*

The kernels show what decides the gain:

![Instructions per cycle for each kernel on three cores on the same machine: in-order, out-of-order one wide, and out-of-order two wide, with a line at one instruction per cycle](img/cores.svg)
*Instructions per cycle for each kernel on three cores with the same caches, branch predictor and prefetchers: the in-order pipeline, the 32-entry out-of-order core at width 1, and the same core at width 2. The horizontal line marks 1.00, the limit for any core that handles one instruction per cycle.*

- **Above one instruction per cycle.** Eight of the fifteen kernels exceed 1.00 IPC, and the two-wide core is **1.24x faster** than the one-wide core on average (geometric mean).
- **The two chain kernels separate.** `ilp_chains` needs 44% fewer cycles and reaches **1.79 IPC**. `dep_chain` needs 11% fewer and reaches **1.12**.
- **1.12 is the program's limit, not the processor's.** Each of `dep_chain`'s 16 operations needs the result of the one before, so an iteration cannot take fewer than 16 cycles at *any* width. It takes 16.03. Only the loop counter and the branch can run alongside the chain: 18 / 16 = 1.12.
- **Prediction is unchanged.** Every kernel has exactly as many mispredictions at both widths, because the predictor learns from retired instructions in program order.
- **Memory-bound code does not move.** `code_walk`, which is too large for the instruction cache, takes the same 31,957 cycles at both widths.

`ilp_chains` reaches 1.79 rather than nearly 2 because of where its loop sits in memory. One `nop` (an instruction that does nothing) placed in front of the loop raises it to **1.99**.

<details markdown="1">
<summary>Deep dive: the one-nop experiment</summary>

The loop starts at the sixth word of its 32-byte cache line. A pair cannot cross a line, and a predicted-taken branch ends one, so two instructions are fetched alone in every iteration: the last word of the first line, and the closing branch. That makes ten fetches for 18 instructions.

One `nop` in front of the loop shifts it by one word, the closing branch lands in a pair's second slot, and an iteration needs nine fetches. Fetches fall from 15,017 to 13,518, cycles from 15,071 to 13,574, and IPC reaches 1.99.

The kernel is left unchanged, because it shows how much code placement matters at width 2.

</details>

## Where the machine stands

Each bar below is a geometric mean, relative to the pipeline with a 10-cycle memory and no caches.

![Cumulative speedup after each step on kernels and on real programs: caches 6.0x and 6.8x; second way, branch predictor and prefetchers 9.2x and 8.2x; out-of-order execution 9.5x and 8.1x; two instructions per cycle 11.8x and 10.2x](img/real_steps.svg)
*Cumulative speedup after each step, relative to the in-order pipeline with a 10-cycle memory and no caches: geometric means of the cycle counts of the fifteen kernels and of the 19 Embench programs. L1 I/D: instruction and data caches; BP: branch predictor; PF: prefetchers; OoO: out-of-order execution with a 32-entry reorder buffer.*

On the real programs, the finished machine is **10.2x faster** than where this part started.

**The memory system contributed more than all of the changes to the core.** Caches alone gave a factor of 6.8 on the real programs. Out-of-order execution and the second slot *together* give 1.23x over the in-order pipeline on the same machine. Out-of-order execution alone does not pay for itself, but it is what lets the second slot be used: it looks past a waiting instruction for work that is ready.

### Where the remaining cycles go

![Share of cycles spent finishing instructions, waiting for instructions, waiting for data, on mispredictions and on load-use stalls, for nineteen real programs and their mean](img/real_cycles.svg)
*Where the cycles of the 19 Embench programs go on the in-order pipeline with every improvement of Phases 3 to 5. Finishing: an instruction completes. Load-use: waiting one cycle for a loaded value. Rows can slightly exceed 100%, because two causes can share a cycle.*

This breakdown explains most of the results above. On average, 65% of the cycles finish an instruction. The rest are waits:

- **21% for instructions.** Real code runs to several KiB and the instruction cache holds one. This is the largest loss, and the kernels, whose loops fit in the cache, hide it almost completely.
- **7% for data.** That is why the second way and one-wide out-of-order execution, both of which address data waits, change so little here. The exceptions confirm it: `nettle-aes` spends 52% of its cycles waiting for data, and it is the program that gains most from out-of-order execution.
- **7% on mispredictions**, a large part of them in software multiplication and division.

<details markdown="1">
<summary>Deep dive: each step, on kernels and on real programs</summary>

Each step is cycles before divided by cycles after (geometric means, with the best and worst real program):

| Step | Kernels | Real programs | Largest | Smallest |
| --- | ---: | ---: | ---: | ---: |
| Caches in front of a 10-cycle memory | 5.99x | 6.77x | 9.70x (`aha-mont64`) | 3.57x (`nsichneu`) |
| A second way in the data cache | 1.09x | 1.02x | 1.10x (`huffbench`) | 0.99x (`slre`) |
| Branch predictor | 1.19x | 1.14x | 1.35x (`edn`) | 1.00x (`nsichneu`) |
| Prefetchers | 1.19x | 1.05x | 1.46x (`nettle-sha256`) | 0.96x (`qrduino`) |
| Out-of-order execution, one wide | 1.03x | 0.99x | 1.26x (`nettle-aes`) | 0.92x (`qrduino`) |
| Two wide | 1.24x | 1.25x | 1.49x (`aha-mont64`) | 1.03x (`nsichneu`) |
| **All together** | **11.80x** | **10.16x** | 17.99x (`edn`) | 4.18x (`nsichneu`) |

The middle steps are worth more on the kernels because several kernels exist to show one of them at its best: `conflict` alone gains 3.6x from the second way. One property of the processor also shapes the real-program numbers. It has no multiply, divide or floating-point instructions, so the compiler replaces them with library routines full of branches. That makes these programs branchier, and lighter on data, than they would be on most processors.

</details>

This result changed the project's direction. Instead of adding further components, the rest of the project takes the cache apart and asks, for every decision inside it, which choice is better, and under what conditions.

## What's next: Catch-22

Recall that `sieve` missed more with two ways than with one. In [Part 3](../cache-22-part-3/) every choice inside the cache becomes a parameter, and each is swept across its range. Adding ways can *add* misses, a second-level cache can evict the line the program uses most, and a cache that evicts the wrong line still returns the right data, which makes it hard to test. In several of these cases the obvious remedy makes things worse, which is where the project's name comes from.

The source code for the processor, the tools and the benchmark kernels is at [github.com/IamSid44/Cache-22](https://github.com/IamSid44/Cache-22).
