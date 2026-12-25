// Copied unchanged from portbench/clocks.rs at f983d8fff; copy it again rather than edit it here.
//! The clocks a port's compare program reads around each timed call (portbench/README.md,
//! "Clocks"), behind the C ABI a Cinch program calls with `foreign import ccall`.
//!
//! Every port copies this file unchanged into the Rust crate its compare program already links
//! (cinch-arrow's competitors/src/clocks.rs), under a first line naming the commit it was
//! copied at (`// Copied unchanged from portbench/clocks.rs at COMMIT; ...`), and declares it
//! there with `mod clocks;`. Standard library only, plus the two C functions every Linux libc
//! has. Own code because it is four system calls: no
//! crate does less.
//!
//! - [`portbench_wall_ns`]: CLOCK_MONOTONIC, the wall time a caller waits.
//! - [`portbench_thread_cpu_ns`]: CLOCK_THREAD_CPUTIME_ID, CPU time of the calling thread only,
//!   which is Google Benchmark's `cpu_time`. Work a library hands to other threads is not in it.
//! - [`portbench_process_cpu_ns`]: CLOCK_PROCESS_CPUTIME_ID, CPU time of every thread of the
//!   process, so a library's worker threads are counted.
//! - [`portbench_cpu`]: the CPU the calling thread is on now (sched_getcpu), for checking where
//!   a call ran; on a VM it is the guest's virtual CPU, not the host's core.
//! - [`portbench_rounds`]: the rounds a run makes, from the environment's `PORTBENCH_ROUNDS`,
//!   else the caller's default.

#[repr(C)]
struct Timespec {
    tv_sec: i64,
    tv_nsec: i64,
}

const CLOCK_MONOTONIC: i32 = 1;
const CLOCK_PROCESS_CPUTIME_ID: i32 = 2;
const CLOCK_THREAD_CPUTIME_ID: i32 = 3;

unsafe extern "C" {
    fn clock_gettime(clock: i32, t: *mut Timespec) -> i32;
    fn sched_getcpu() -> i32;
}

fn read(clock: i32) -> i64 {
    let mut t = Timespec { tv_sec: 0, tv_nsec: 0 };
    // SAFETY: clock_gettime writes one timespec through a valid pointer. The three clocks here
    // exist on every Linux the VMs run, so it cannot fail; -1 marks a failure all the same.
    if unsafe { clock_gettime(clock, &raw mut t) } != 0 {
        return -1;
    }
    t.tv_sec * 1_000_000_000 + t.tv_nsec
}

#[unsafe(no_mangle)]
pub extern "C" fn portbench_wall_ns() -> i64 {
    read(CLOCK_MONOTONIC)
}

#[unsafe(no_mangle)]
pub extern "C" fn portbench_thread_cpu_ns() -> i64 {
    read(CLOCK_THREAD_CPUTIME_ID)
}

#[unsafe(no_mangle)]
pub extern "C" fn portbench_process_cpu_ns() -> i64 {
    read(CLOCK_PROCESS_CPUTIME_ID)
}

#[unsafe(no_mangle)]
pub extern "C" fn portbench_cpu() -> i64 {
    // SAFETY: sched_getcpu takes nothing and returns the CPU number, or -1.
    i64::from(unsafe { sched_getcpu() })
}

#[unsafe(no_mangle)]
pub extern "C" fn portbench_rounds(default: i64) -> i64 {
    std::env::var("PORTBENCH_ROUNDS").ok().and_then(|v| v.parse().ok()).filter(|&n: &i64| n > 0).unwrap_or(default)
}
