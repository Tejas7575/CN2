# Viva Questions & Model Answers
**SimPy Priority, FIFO, and Weighted Fair Queueing (WFQ) Network Simulation Project**

---

### Part A — SimPy & Discrete-Event Simulation (DES)

**Q1. What is Discrete-Event Simulation (DES), and why is SimPy suitable for packet-network modeling?**  
**A:** In DES, system state changes only at discrete chronological instants (packet arrival, service start, transmission completion, link propagation arrival) rather than advancing in fixed wall-clock time steps. SimPy uses Python generator coroutines (`yield env.timeout(...)`, `yield env.event()`) managed by a chronological priority event heap, allowing thousands of concurrent flows, routers, and links to be modeled accurately in milliseconds of CPU time.

**Q2. How are SimPy processes structured inside your simulator?**  
**A:** Three cooperative coroutine types run on `simpy.Environment`:
1. `_traffic_generator` & `_burst_modulator` per traffic class (`HIGH`, `MEDIUM`, `LOW`) generating Poisson or 2-state bursty packet arrivals.
2. `_run_scheduler` on each `RouterOutputPort` waking on arrival events, selecting the next packet using FIFO/Priority/WFQ, holding the transmitter for `tx_duration = size_bytes / rate_bytes_per_sec`, and recording queuing wait time.
3. `_propagate_packet` modeling parallel wire propagation delay (`propagation_sec`) before delivering the packet to the downstream router or sink.

**Q3. Why is `_propagate_packet` spawned as a separate `env.process()` instead of yielding propagation delay inside `_run_scheduler`?**  
**A:** A router interface can serialize the *next* queued packet onto the wire immediately after finishing transmission of the previous packet (`tx_duration`), while previously transmitted packets are still propagating across the fiber (`propagation_sec`). Yielding propagation inside `_run_scheduler` would artificially turn a pipelined link into a stop-and-wait channel and underutilize bandwidth.

**Q4. How do you synchronize SimPy's event clock with the real-time 3D WebGL UI?**  
**A:** `LiveSimManager` advances `sim.step_to(sim.env.now + dt_sim)` every 40 ms (`25 Hz`) scaled by `speed_multiplier` (`0.1x`–`1.0x`), emitting timestamped `link_flight`, `tx_start`, `enqueue`, and `drop` events plus router queue snapshots over `/ws/live`. On the client, Three.js advances a smooth 60 FPS `renderSimTime` clock with gentle drift correction so 3D packet animations stay fluid without 25 Hz stutter.

**Q5. How do you ensure fair comparisons across FIFO, Priority, and WFQ?**  
**A:** `compare_schedulers()` creates three independent `SimulationConfig` clones initialized with the identical PRNG seed (`seed = 42`), identical arrival rates, packet size distributions, link speeds, and buffer capacities, eliminating Monte Carlo variance between algorithms.

---

### Part B — FIFO, Priority Queueing, and Head-of-Line Effects

**Q6. Explain how FIFO works and what its primary limitation is for multimedia networks.**  
**A:** FIFO (First-In, First-Out) places all incoming packets into a single shared queue and serves them strictly in arrival order. Its primary limitation is **Head-of-Line (HoL) blocking** and lack of QoS isolation: small, urgent 400 B VoIP packets stuck behind bursts of 1,400 B bulk packets incur the exact same ~184 ms queuing latency and ~47% tail-drop rate during overload.

**Q7. Why did all three classes show nearly identical average waiting times (~25 ms balanced, ~184 ms overloaded) under FIFO?**  
**A:** Because arrivals from all three classes enter the same Poisson-mixed shared queue (`PASTA` — Poisson Arrivals See Time Averages), every arriving class samples the same expected queue backlog regardless of packet size or urgency.

**Q8. Distinguish between Preemptive and Non-Preemptive Priority Queueing. Which did you implement and why?**  
**A:** In **non-preemptive** PQ, once a packet starts serializing onto the physical wire (`tx_duration`), it finishes uninterrupted; upon completion, the scheduler picks the highest-priority non-empty queue. In **preemptive** PQ, an arriving `HIGH` packet aborts an ongoing `LOW` transmission. Real packet routers (Ethernet/IP) almost universally use **non-preemptive** PQ because aborting a half-transmitted frame corrupts framing/CRC and wastes link capacity.

**Q9. What is starvation in Strict Priority Queueing, and where did your simulation observe it?**  
**A:** Starvation occurs when `HIGH` (and `MEDIUM`) traffic continuously consumes 100% of link capacity, preventing `LOW` queues from ever being served. In our `Overload_189pct` test (`HIGH = 220 pkt/s = 704 kbps`, `MEDIUM = 80 pkt/s = 512 kbps` on a `1.0 Mbps` bottleneck), `PRIORITY` delivered `0.0 kbps` to `LOW` with a **98.8% drop rate**.

**Q10. How could Strict Priority starvation be mitigated in real routers?**  
**A:** Either by rate-limiting/policing high-priority classes (e.g., Token Bucket / LLQ `priority percent` cap), implementing **priority aging** (promoting packets whose waiting time exceeds a threshold), or replacing Strict Priority with **Weighted Fair Queueing (WFQ)**.

---

### Part C — Weighted Fair Queueing (WFQ) & GPS Theory

**Q11. What is Generalized Processor Sharing (GPS), and why can't routers implement ideal GPS directly?**  
**A:** Ideal GPS is a fluid-model scheduler that serves all non-empty classes simultaneously at infinitesimal bit granularity proportional to their weights $w_i$. Real packet switches cannot interleave individual bits across different Layer-2/Layer-3 packets simultaneously—they must transmit whole packets sequentially. **WFQ (Packet-by-Packet GPS)** approximates GPS by computing each packet's virtual finish time under a simulated GPS clock and serving the packet with the earliest virtual finish time.

**Q12. Explain the WFQ virtual finish time equation used in your code.**  
**A:** For packet $k$ of size $L_k$ arriving to class $c$ at time $t$ with weight $w_c$:
$$F_c^k = \max\bigl(F_c^{k-1},\; V(t)\bigr) + \frac{L_k}{w_c}$$
where $F_c^{k-1}$ is the finish time of the previous packet in class $c$, and $V(t)$ is the current GPS virtual time. Taking $\max(F_c^{k-1}, V(t))$ ensures a backlogged flow resumes smoothly from its previous finish tag while an idle flow catches up to $V(t)$ without accumulating "credit" for idle silence.

**Q13. How does your simulator advance GPS virtual time $V(t)$ accurately?**  
**A:** `_advance_virtual_time(now)` integrates piecewise linearly across any intermediate GPS class completion events between `last_vt_wall_time` and `now`. While active classes $B(t) = \{c : F_c > V(t)\}$ exist, virtual time advances at rate $R / \sum_{j \in B(t)} w_j$, stepping cleanly through the minimum remaining `F_c - V(t)` whenever a class drains in the fluid reference system.

**Q14. Why does `LOW` wait time in WFQ (`637.42 ms` under overload) appear larger than in FIFO (`183.68 ms`) even though WFQ is "fair"?**  
**A:** Two reasons: (1) Under WFQ (`5:3:2`), `LOW` receives a smaller `20%` (`198.5 kbps`) share of the `1.0 Mbps` link rather than `35%` in FIFO (`349.3 kbps`), so each of `LOW`'s 12 buffer slots drains slower (`12 × 1400B / 25,000 B/s ≈ 672 ms` full-queue residency); (2) under Strict Priority, `LOW` had **zero delivered packets** (complete starvation), whereas WFQ reliably delivered `356` packets (`198.5 kbps`)!

**Q15. How accurately did your WFQ implementation match the configured `5:3:2` weight ratio under overload?**  
**A:** On the `1.0 Mbps` bottleneck (`1,000 kbps`), ideal `5:3:2` shares are `500 : 300 : 200 kbps`. Our SimPy simulation measured **`497.0 : 298.1 : 198.5 kbps`**, within **0.7%** of theoretical GPS, yielding a **Weighted Jain's Fairness Index of `1.0000`**.

---

### Part D — Buffer Management, Metrics & Networking Formulas

**Q16. Why is router buffer memory partitioned as `36` shared slots in FIFO vs. `3 × 12` per-class slots in Priority and WFQ?**  
**A:** Total router buffer memory remains identical (`36` packets). Partitioning into `12` slots per class in PQ and WFQ implements **per-class buffer isolation**: a flood of large `LOW` bulk packets only fills `LOW`'s 12-packet queue and drops `LOW` packets, preventing `LOW` bursts from causing tail-drops in `HIGH` VoIP traffic.

**Q17. What is Tail Drop, and what happens if buffer capacity is set too large ("Bufferbloat")?**  
**A:** Tail Drop discards arriving packets whenever the destination queue is full (`len == capacity`). If the buffer is overly large, congestion triggers massive queuing delays (hundreds or thousands of milliseconds, known as **Bufferbloat**) before any packet drops signal TCP congestion control to back off.

**Q18. State Little's Law and verify it against your Balanced simulation metrics.**  
**A:** Little's Law states $L = \lambda \cdot W$, where $L$ is average queue length, $\lambda$ is effective arrival (throughput) rate, and $W$ is average waiting time. In Balanced FIFO, total $\lambda = 135\text{ pkt/s}$ and $W \approx 0.0256\text{ s}$, giving $L \approx 3.45$ packets across router queues, matching the observed lightly queued steady state.

**Q19. Define Jain's Fairness Index and explain the difference between unweighted and weighted fairness.**  
**A:** For $n$ flows receiving allocations $x_1, \dots, x_n$:
$$J(x_1, \dots, x_n) = \frac{\left(\sum_{i=1}^n x_i\right)^2}{n \sum_{i=1}^n x_i^2} \in \left[\frac{1}{n},\; 1\right]$$
Unweighted fairness sets $x_i = \text{Throughput}_i$ (penalizing unequal shares even when weights differ). Weighted fairness sets $x_i = \text{Throughput}_i / w_i$, reaching `1.0` when every backlogged class receives bandwidth strictly proportional to its WFQ weight $w_i$.

**Q20. Why do we measure P95 and P99 tail latency in addition to mean waiting time?**  
**A:** Real-time VoIP and gaming QoE break down on tail spikes even if the mean looks acceptable. For instance, in Balanced load, `LOW` mean wait under WFQ is `42.5 ms`, whereas its P99 wait reaches `160.3 ms`—nearly `3.8×` the mean—while `HIGH` stays bounded at `13.85 ms` P99.

**Q21. Define packet jitter and explain why VoIP is sensitive to it.**  
**A:** Jitter measures delay variation between consecutive packets of a flow ($\text{mean } |D_k - D_{k-1}|$). High jitter forces VoIP jitter buffers to expand (adding latency) or causes audio glitches when packets miss playout deadlines. In Balanced load, Priority/WFQ cut `HIGH` jitter by more than half (`7.47 ms → 3.39–3.54 ms`).

---

### Part E — Implementation & Live 3D Visualization Architecture

**Q22. How does live scheduler hot-swapping (`FIFO ↔ PRIORITY ↔ WFQ`) work without losing packets?**  
**A:** `RouterOutputPort.set_scheduler()` migrates all currently queued packets in-place: switching from `FIFO` distributes `fifo_queue` entries into `class_queues[pkt.traffic_class]` and stamps valid WFQ tags; switching to `FIFO` merges all `class_queues` sorted by `(enqueued_at, packet_id)` back into `fifo_queue`.

**Q23. Why is the topology structured with ingress routers `R1`/`R2`, core `R3`, and egress `R4`?**  
**A:** It mirrors a realistic campus-edge → WAN-core → datacenter architecture: `S2` (Video) and `S3` (Bulk) contend first at ingress `R2`, `S1` (VoIP) enters cleanly via `R1`, and all three heterogeneous flows converge at `R3` onto the constrained `1.0 Mbps` WAN bottleneck `R3 → R4`, isolating core queuing from edge distribution.

**Q24. How are packet sizes represented physically in the 3D scene and mathematically in WFQ?**  
**A:** Visually, Three.js uses distinct `BoxGeometry` dimensions (`HIGH` 400 B small cyan capsule, `MEDIUM` 800 B amber prism, `LOW` 1,400 B large violet block). Mathematically, WFQ divides `packet.size_bytes` by `weights[c]` (`L_k / w_c`) so large packets consume proportionally more virtual time than small packets—preventing big packets from monopolizing link time.

**Q25. What technologies power the backend and frontend, and how was correctness verified?**  
**A:** Backend: Python 3.13, `simpy`, `fastapi`, `uvicorn`, `websockets`, `pandas`, `matplotlib`. Frontend: locally vendored `Three.js`, `OrbitControls`, and `Chart.js`. Correctness was verified via 11 automated `pytest` tests (covering FIFO ordering, tail-drop, Priority order & starvation, WFQ 5:3:2 proportionality, hot-swapping, and FastAPI/WebSocket endpoints) plus headless Chrome verification confirming zero console/page errors.
