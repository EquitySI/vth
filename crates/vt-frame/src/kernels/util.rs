//! Utility kernels (Spec 05, section 9).

/// Stateful latching per symbol: True on entry, False on exit (exit wins on collision).
pub fn ts_latch(entry: &[bool], exit: &[bool], initial: bool) -> Vec<bool> {
    let n = entry.len();
    let mut out = vec![false; n];
    let mut state = initial;
    for i in 0..n {
        let e = entry.get(i).copied().unwrap_or(false);
        let x = exit.get(i).copied().unwrap_or(false);
        if x {
            state = false;
        } else if e {
            state = true;
        }
        if let Some(slot) = out.get_mut(i) {
            *slot = state;
        }
    }
    out
}
