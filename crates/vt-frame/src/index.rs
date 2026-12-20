//! `PanelIndex`: the two indexes of a panel, computed once and shared by every `Series` of it
//! (Spec 25, section 8).
//!
//! * **Symbol segments**: row ranges of each symbol in the `(symbol, datetime)` order, used by
//!   time-axis operations.
//! * **Datetime groups**: the row ids of each distinct datetime, used by cross-sectional
//!   operations. Rows inside a group are in panel order, so symbols are in sorted order.

use std::ops::Range;

use vt_core::types::DateTimeNs;

/// Segment and group indexes of a sorted panel.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PanelIndex {
    /// Sorted unique symbols.
    pub symbols: Vec<String>,
    /// Start row of each symbol segment, plus the row count at the end (`symbols.len() + 1`).
    pub seg_starts: Vec<usize>,
    /// Sorted distinct datetimes (UTC ns).
    pub dt_values: Vec<DateTimeNs>,
    /// Start of each datetime group inside `dt_rows`, plus the total at the end.
    pub dt_offsets: Vec<usize>,
    /// Row ids grouped by datetime; within a group, in panel (symbol) order.
    pub dt_rows: Vec<usize>,
    /// Datetime of every row.
    pub times: Vec<DateTimeNs>,
    /// Nanoseconds added to a UTC bar end to place it in the trading day of the panel's
    /// profile (`0`: the UTC day). `ta.session_start` reads it.
    pub day_offset_ns: i64,
}

impl PanelIndex {
    /// Builds the index of a panel sorted by `(symbol, datetime)`; the slices have one entry per
    /// row.
    pub fn build(times: &[DateTimeNs], symbols: &[String]) -> PanelIndex {
        let n = times.len().min(symbols.len());
        let mut names: Vec<String> = Vec::new();
        let mut seg_starts: Vec<usize> = Vec::new();
        for (row, symbol) in symbols.iter().take(n).enumerate() {
            if names.last() != Some(symbol) {
                names.push(symbol.clone());
                seg_starts.push(row);
            }
        }
        seg_starts.push(n);

        // Stable sort of row ids by datetime keeps symbol order inside a group.
        let mut order: Vec<usize> = (0..n).collect();
        order.sort_by_key(|row| times.get(*row).copied().unwrap_or(0));
        let mut dt_values: Vec<DateTimeNs> = Vec::new();
        let mut dt_offsets: Vec<usize> = Vec::new();
        for (position, row) in order.iter().enumerate() {
            let time = times.get(*row).copied().unwrap_or(0);
            if dt_values.last() != Some(&time) {
                dt_values.push(time);
                dt_offsets.push(position);
            }
        }
        dt_offsets.push(n);

        PanelIndex {
            symbols: names,
            seg_starts,
            dt_values,
            dt_offsets,
            dt_rows: order,
            times: times.iter().take(n).copied().collect(),
            day_offset_ns: 0,
        }
    }

    /// Number of rows.
    pub fn n_rows(&self) -> usize {
        self.seg_starts.last().copied().unwrap_or(0)
    }

    /// Row range of every symbol segment, in sorted symbol order.
    pub fn segments(&self) -> impl Iterator<Item = Range<usize>> + '_ {
        self.seg_starts.windows(2).filter_map(|w| match w {
            [a, b] => Some(*a..*b),
            _ => None,
        })
    }

    /// Row ids of every datetime group, in time order.
    pub fn groups(&self) -> impl Iterator<Item = &[usize]> + '_ {
        self.dt_offsets.windows(2).filter_map(|w| match w {
            [a, b] => self.dt_rows.get(*a..*b),
            _ => None,
        })
    }

    /// Symbol of a row; empty text for a row outside the panel.
    pub fn symbol_at(&self, row: usize) -> &str {
        let segment = self.seg_starts.partition_point(|start| *start <= row);
        segment
            .checked_sub(1)
            .filter(|_| row < self.n_rows())
            .and_then(|i| self.symbols.get(i))
            .map_or("", String::as_str)
    }

    /// Number of distinct datetimes.
    pub fn n_times(&self) -> usize {
        self.dt_values.len()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn two_symbols() -> PanelIndex {
        // A: t1 t2 t3, B: t2 t3 (B lists late)
        let times = [1, 2, 3, 2, 3];
        let symbols: Vec<String> = ["A", "A", "A", "B", "B"].map(String::from).to_vec();
        PanelIndex::build(&times, &symbols)
    }

    #[test]
    fn segments_cover_each_symbol() {
        let index = two_symbols();
        assert_eq!(index.symbols, ["A", "B"]);
        assert_eq!(index.segments().collect::<Vec<_>>(), vec![0..3, 3..5]);
        assert_eq!(index.n_rows(), 5);
    }

    #[test]
    fn groups_are_per_datetime_in_symbol_order() {
        let index = two_symbols();
        let groups: Vec<Vec<usize>> = index.groups().map(<[usize]>::to_vec).collect();
        assert_eq!(index.dt_values, [1, 2, 3]);
        assert_eq!(groups, vec![vec![0], vec![1, 3], vec![2, 4]]);
        assert_eq!(index.n_times(), 3);
    }

    #[test]
    fn symbol_at_finds_the_segment_of_a_row() {
        let index = two_symbols();
        let names: Vec<&str> = (0..6).map(|row| index.symbol_at(row)).collect();
        assert_eq!(names, ["A", "A", "A", "B", "B", ""]);
    }

    #[test]
    fn empty_panel_has_no_segments() {
        let index = PanelIndex::build(&[], &[]);
        assert_eq!(index.n_rows(), 0);
        assert_eq!(index.segments().count(), 0);
        assert_eq!(index.groups().count(), 0);
    }
}
