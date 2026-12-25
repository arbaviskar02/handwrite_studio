# Operating Systems — Page Replacement Notes

Study summary covering virtual memory fundamentals and ==demand paging== trade-offs for exam prep.

## Key Concepts

- A **page fault** occurs when a process references a page not currently in `RAM`.
- Working set size estimates the ==active memory footprint== over a sliding window `delta`.
* Thrashing begins when total working sets exceed available physical frames.
  - Lower degree of multiprogramming or add swap bandwidth.
  - Monitor fault rate with `vmstat` before tuning scheduler weights.

> Note: Keep frame allocation proportional to process locality. Using `LRU` approximations like the *Clock* algorithm avoids expensive timestamp writes on every lookup.

## Replacement Steps

1. Hardware traps to the kernel page-fault handler via `CR2` register.
2. Kernel validates the virtual address and locates the backing page on disk.
3. Select a victim frame using ==Clock or LRU==, flush if dirty, then update the page table.
4. Resume the faulting instruction transparently.

> Important: Belady's anomaly affects FIFO replacement — giving a process **more** frames can unexpectedly cause ==more page faults== on adversarial access strings.

## Clock Algorithm Implementation

```python
def clock_evict(frames, hand, ref_bits):
    while True:
        if ref_bits[hand] == 0:
            victim = frames[hand]
            return victim, (hand + 1) % len(frames)
        ref_bits[hand] = 0
        hand = (hand + 1) % len(frames)
```

## Policy Comparison

| Policy | Overhead | Belady Anomaly | Notes |
| :--- | :---: | :---: | :--- |
| FIFO | Low | Yes | Simple queue, weak locality |
| LRU | High | No | ==Optimal practical== baseline |
| Clock | Low-Med | No | 1-bit reference approximation |
| Optimal | N/A | No | Theoretical lower bound |

---

### Quick Exam Checklist

- Compute hit ratio cleanly: `hits / total_references`.
- Always verify ==dirty-bit writebacks== when counting total disk I/O operations.
