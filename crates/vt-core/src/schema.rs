//! Column names of the bar panel and of the positions frame (Spec 03, sections 1 and 4).
//!
//! No other module spells these names as string literals; a grep test enforces it.

/// Bar end time, UTC nanoseconds.
pub const COL_DATETIME: &str = "datetime";
/// Instrument symbol.
pub const COL_SYMBOL: &str = "symbol";
/// Open price.
pub const COL_OPEN: &str = "open";
/// High price.
pub const COL_HIGH: &str = "high";
/// Low price.
pub const COL_LOW: &str = "low";
/// Close price.
pub const COL_CLOSE: &str = "close";
/// Traded volume.
pub const COL_VOLUME: &str = "volume";
/// Reserved adjustment factor; must be `1.0` when present (Spec 03, section 1.4).
pub const COL_ADJ_FACTOR: &str = "adj_factor";

/// Optional: the contract each bar of a futures dataset belongs to (Spec 03, section 1.5). A
/// string column; a `future` leg of a book needs it.
pub const COL_CONTRACT: &str = "contract";

/// Raw price aliases (same values as the price columns, Spec 03, section 1.4).
pub const COL_RAW_OPEN: &str = "raw_open";
/// Alias of [`COL_HIGH`].
pub const COL_RAW_HIGH: &str = "raw_high";
/// Alias of [`COL_LOW`].
pub const COL_RAW_LOW: &str = "raw_low";
/// Alias of [`COL_CLOSE`].
pub const COL_RAW_CLOSE: &str = "raw_close";

/// Positions frame: raw alpha weight.
pub const COL_RAW_WEIGHT: &str = "raw_weight";
/// Positions frame: weight after the pipeline.
pub const COL_TARGET_WEIGHT: &str = "target_weight";
/// Positions frame: raw close of the decision bar.
pub const COL_PRICE: &str = "price";
/// Positions frame: time of the bar `price` comes from.
pub const COL_PRICE_TIME: &str = "price_time";
/// Positions frame: `RuleCode` of the last pipeline step that changed the weight.
pub const COL_RULE: &str = "rule";

/// Instruments table: sector name.
pub const COL_SECTOR: &str = "sector";
/// Instruments table: quantity step override.
pub const COL_LOT_SIZE: &str = "lot_size";
/// Instruments table: minimum quantity override.
pub const COL_MIN_QTY: &str = "min_qty";
/// Instruments table: minimum order value override.
pub const COL_MIN_NOTIONAL: &str = "min_notional";
/// Instruments table: price step override.
pub const COL_TICK_SIZE: &str = "tick_size";

/// The required panel columns, in canonical order.
pub const REQUIRED_COLUMNS: [&str; 7] = [
    COL_DATETIME,
    COL_SYMBOL,
    COL_OPEN,
    COL_HIGH,
    COL_LOW,
    COL_CLOSE,
    COL_VOLUME,
];

/// The positions frame columns, in canonical order.
pub const POSITIONS_COLUMNS: [&str; 7] = [
    COL_DATETIME,
    COL_SYMBOL,
    COL_RAW_WEIGHT,
    COL_TARGET_WEIGHT,
    COL_PRICE,
    COL_PRICE_TIME,
    COL_RULE,
];

/// Maps a `raw_*` alias to the price column it stands for.
pub fn resolve_alias(name: &str) -> &str {
    match name {
        COL_RAW_OPEN => COL_OPEN,
        COL_RAW_HIGH => COL_HIGH,
        COL_RAW_LOW => COL_LOW,
        COL_RAW_CLOSE => COL_CLOSE,
        other => other,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn aliases_resolve_to_price_columns() {
        assert_eq!(resolve_alias("raw_close"), "close");
        assert_eq!(resolve_alias("raw_open"), "open");
        assert_eq!(resolve_alias("raw_high"), "high");
        assert_eq!(resolve_alias("raw_low"), "low");
        assert_eq!(resolve_alias("volume"), "volume");
    }

    #[test]
    fn required_columns_are_the_seven_of_spec_03() {
        assert_eq!(
            REQUIRED_COLUMNS,
            ["datetime", "symbol", "open", "high", "low", "close", "volume"]
        );
    }
}
