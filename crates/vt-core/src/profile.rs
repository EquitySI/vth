//! `MarketProfile`: the trading rules of one venue (Spec 07, sections 2 and 3).
//!
//! A profile describes the venue, not the strategy: quantity step, costs, short and leverage
//! limits, the trading calendar fields and, by [`ProfileKind`], settlement, margin, the contract
//! multiplier and expiry (Spec 07, section 2.6). YAML reading, `extends` and directories live in
//! `vt-io`; this module validates a merged dictionary once, collecting **every** problem.

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

use crate::dict::DictReader;
use crate::error::{Problem, VtError, VtResult};
use crate::panel::days_from_civil;

/// Default weekmask: all seven days (Monday first).
pub const DEFAULT_WEEKMASK: &str = "1111111";

/// All keys a profile accepts.
pub const PROFILE_KEYS: [&str; 24] = [
    "market_id",
    "description",
    "currency",
    "timezone",
    "trading_sessions",
    "weekmask",
    "holidays",
    "trading_days_per_year",
    "allow_short",
    "max_leverage",
    "lot_size",
    "min_qty",
    "min_notional",
    "tick_size",
    "taker_fee_bps",
    "maker_fee_bps",
    "kind",
    "settlement_days",
    "sell_tax_bps",
    "contract_multiplier",
    "initial_margin_pct",
    "maintenance_margin_pct",
    "fee_per_contract",
    "at_expiry",
];

/// The keys only one kind has, with that kind (Spec 07, section 2.6).
const KIND_KEYS: [(&str, ProfileKind); 7] = [
    ("settlement_days", ProfileKind::Stock),
    ("sell_tax_bps", ProfileKind::Stock),
    ("contract_multiplier", ProfileKind::Future),
    ("initial_margin_pct", ProfileKind::Future),
    ("maintenance_margin_pct", ProfileKind::Future),
    ("fee_per_contract", ProfileKind::Future),
    ("at_expiry", ProfileKind::Future),
];

/// Longest settlement delay of a `stock` profile, in trading days.
const MAX_SETTLEMENT_DAYS: u64 = 5;

/// Keys of removed features; they fail with a pointer to Spec 07, section 1.
pub const REMOVED_PROFILE_KEYS: [&str; 5] = [
    "account_model",
    "settlement_trading_days",
    "price_band_pct",
    "tax_on_sell_bps",
    "price_scale",
];

/// Old spellings and the canonical field to use instead (Spec 03, section 8.1).
pub const RENAMED_PROFILE_KEYS: [(&str, &str); 1] = [("board_lot", "lot_size")];

/// What a profile trades.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ProfileKind {
    /// Instant settlement, no margin, no multiplier.
    #[default]
    Spot,
    /// Settlement after T+n and a sell tax; long only.
    Stock,
    /// Contract multiplier, margin, a fee per contract and an expiry rule.
    Future,
}

impl ProfileKind {
    /// The YAML spelling: `spot`, `stock` or `future`.
    pub fn as_str(self) -> &'static str {
        match self {
            ProfileKind::Spot => "spot",
            ProfileKind::Stock => "stock",
            ProfileKind::Future => "future",
        }
    }

    /// The kind spelled `text`, if there is one.
    pub fn parse(text: &str) -> Option<ProfileKind> {
        [ProfileKind::Spot, ProfileKind::Stock, ProfileKind::Future]
            .into_iter()
            .find(|kind| kind.as_str() == text)
    }

    fn is_spot(&self) -> bool {
        *self == ProfileKind::Spot
    }
}

/// What a `future` profile does with a position when its contract ends.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum AtExpiry {
    /// Close on the old contract and open on the new one.
    Roll,
    /// Close on the last bar of the contract.
    Close,
}

/// The rules of one venue.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct MarketProfile {
    /// Canonical id, lowercase snake case (`^[a-z0-9_]+$`).
    pub market_id: String,
    /// One line for listings.
    pub description: String,
    /// Account (quote) currency, 3 to 5 upper-case letters.
    pub currency: String,
    /// IANA time zone name of the sessions.
    pub timezone: String,
    /// Local trading sessions `HH:MM-HH:MM`; `00:00-24:00` means all day.
    pub trading_sessions: Vec<String>,
    /// Trading weekdays, 7 characters of `0`/`1`, Monday first.
    pub weekmask: String,
    /// Non-trading days, ISO dates, sorted.
    pub holidays: Vec<String>,
    /// Used to annualize metrics (1 to 366).
    pub trading_days_per_year: u32,
    /// May a position be negative? Simulated only (no borrow cost).
    pub allow_short: bool,
    /// Highest gross leverage the account may reach (`>= 1`).
    pub max_leverage: f64,
    /// Default quantity step (`> 0`).
    pub lot_size: f64,
    /// Default smallest order quantity (`>= lot_size`).
    pub min_qty: f64,
    /// Default smallest order value in account currency (`>= 0`); exits are exempt.
    pub min_notional: f64,
    /// Price step (`> 0`); informational in version 1.
    pub tick_size: Option<f64>,
    /// Fee on traded value for market orders, basis points (`>= 0`).
    pub taker_fee_bps: f64,
    /// Fee for passive orders, basis points (`>= 0`); reserved.
    pub maker_fee_bps: f64,
    /// What is traded. A `spot` dictionary has no `kind` key, so it reads as it always did.
    #[serde(default, skip_serializing_if = "ProfileKind::is_spot")]
    pub kind: ProfileKind,
    /// `stock`: trading days until sold cash and bought shares are usable (0 to 5).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub settlement_days: Option<u32>,
    /// `stock`: tax on the value of every sell, basis points (`>= 0`).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub sell_tax_bps: Option<f64>,
    /// `future`: currency per 1.0 of price per contract (`> 0`).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub contract_multiplier: Option<f64>,
    /// `future`: margin needed to open, a fraction of the contract value (`> 0`, `<= 1`).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub initial_margin_pct: Option<f64>,
    /// `future`: margin below which the position is in shortfall (`> 0`, `<= initial`).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub maintenance_margin_pct: Option<f64>,
    /// `future`: fee per contract traded, in the profile currency (`>= 0`).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub fee_per_contract: Option<f64>,
    /// `future`: what happens at expiry.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub at_expiry: Option<AtExpiry>,
}

/// The values of [`KIND_KEYS`]; every one is `None` for the kinds that do not have it.
#[derive(Debug, Default)]
struct KindFields {
    settlement_days: Option<u32>,
    sell_tax_bps: Option<f64>,
    contract_multiplier: Option<f64>,
    initial_margin_pct: Option<f64>,
    maintenance_margin_pct: Option<f64>,
    fee_per_contract: Option<f64>,
    at_expiry: Option<AtExpiry>,
}

/// A parsed trading session in minutes after local midnight (`end` up to 1440).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Session {
    /// Start minute, `0..1440`.
    pub start_minute: u32,
    /// End minute, `1..=1440`, greater than the start.
    pub end_minute: u32,
}

/// Parses `HH:MM-HH:MM`; `None` if malformed or out of range.
pub fn parse_session(text: &str) -> Option<Session> {
    let (start, end) = text.split_once('-')?;
    let minute = |s: &str| -> Option<u32> {
        let (h, m) = s.split_once(':')?;
        if h.len() != 2 || m.len() != 2 {
            return None;
        }
        let (h, m): (u32, u32) = (h.parse().ok()?, m.parse().ok()?);
        (m < 60 && (h < 24 || (h == 24 && m == 0))).then_some(h * 60 + m)
    };
    let (start_minute, end_minute) = (minute(start)?, minute(end)?);
    (start_minute < 1440 && end_minute > start_minute).then_some(Session {
        start_minute,
        end_minute,
    })
}

fn valid_market_id(id: &str) -> bool {
    !id.is_empty()
        && id
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
}

fn valid_iso_date(text: &str) -> bool {
    let mut parts = text.split('-');
    let (Some(y), Some(m), Some(d), None) =
        (parts.next(), parts.next(), parts.next(), parts.next())
    else {
        return false;
    };
    if text.len() != 10 {
        return false;
    }
    match (y.parse::<i64>(), m.parse::<i64>(), d.parse::<i64>()) {
        (Ok(y), Ok(m), Ok(d)) => days_from_civil(y, m, d).is_some(),
        _ => false,
    }
}

impl MarketProfile {
    /// Validates a dictionary (already merged by the loader) and builds the profile. Every
    /// problem is collected before the one `ProfileValidationError` is returned.
    pub fn from_dict(value: &Value) -> VtResult<MarketProfile> {
        let empty = Map::new();
        let mut r = DictReader::new(value, &empty, "profile");
        r.reject_unknown(
            &PROFILE_KEYS,
            &REMOVED_PROFILE_KEYS,
            &RENAMED_PROFILE_KEYS,
            "Spec 07, section 1",
        );

        let market_id = r.req_str("market_id");
        let description = r.opt_str("description").unwrap_or_default();
        let currency = r.req_str("currency");
        let timezone = r.req_str("timezone");
        let sessions = r.opt_str_list("trading_sessions");
        if !r.has("trading_sessions") {
            r.problem("trading_sessions", "is required");
        }
        let weekmask = r
            .opt_str("weekmask")
            .unwrap_or_else(|| DEFAULT_WEEKMASK.to_owned());
        let holidays = r.opt_str_list("holidays").unwrap_or_default();
        let days = r.opt_u64("trading_days_per_year");
        if !r.has("trading_days_per_year") {
            r.problem("trading_days_per_year", "is required");
        }
        let allow_short = r.opt_bool("allow_short");
        if !r.has("allow_short") {
            r.problem("allow_short", "is required");
        }
        let max_leverage = r.opt_f64("max_leverage").unwrap_or(1.0);
        let lot_size = r.req_f64("lot_size");
        let min_qty = r.opt_f64("min_qty");
        let min_notional = r.opt_f64("min_notional").unwrap_or(0.0);
        let tick_size = r.opt_f64("tick_size");
        let taker = r.req_f64("taker_fee_bps");
        let maker = r.opt_f64("maker_fee_bps");
        let kind = read_kind(&mut r);
        let fields = kind.map_or_else(KindFields::default, |kind| {
            read_kind_fields(&mut r, kind, allow_short, lot_size)
        });
        let mut problems = std::mem::take(&mut r.problems);

        if let Some(id) = &market_id {
            if !valid_market_id(id) {
                problems.push((
                    "market_id".into(),
                    format!("'{id}' must match ^[a-z0-9_]+$ (lowercase snake case)"),
                ));
            }
        }
        if let Some(c) = &currency {
            if !(3..=5).contains(&c.len()) || !c.bytes().all(|b| b.is_ascii_uppercase()) {
                problems.push((
                    "currency".into(),
                    format!("'{c}' must be 3 to 5 upper-case letters, for example USDT"),
                ));
            }
        }
        if let Some(tz) = &timezone {
            if tz.parse::<chrono_tz::Tz>().is_err() {
                problems.push((
                    "timezone".into(),
                    format!(
                        "'{tz}' is not an IANA time zone name, for example UTC or Asia/Ho_Chi_Minh"
                    ),
                ));
            }
        }
        let sessions = sessions.unwrap_or_default();
        validate_sessions(&sessions, r.has("trading_sessions"), &mut problems);
        if weekmask.len() != 7 || !weekmask.bytes().all(|b| b == b'0' || b == b'1') {
            problems.push((
                "weekmask".into(),
                format!("'{weekmask}' must be 7 characters of 0 or 1, Monday first"),
            ));
        } else if !weekmask.contains('1') {
            problems.push((
                "weekmask".into(),
                "must contain at least one trading day (a 1)".into(),
            ));
        }
        for (i, day) in holidays.iter().enumerate() {
            if !valid_iso_date(day) {
                problems.push((
                    format!("holidays[{i}]"),
                    format!("'{day}' is not an ISO date YYYY-MM-DD"),
                ));
            }
        }
        if let Some(d) = days {
            if !(1..=366).contains(&d) {
                problems.push((
                    "trading_days_per_year".into(),
                    format!("must be between 1 and 366, got {d}"),
                ));
            }
        }
        if max_leverage < 1.0 {
            problems.push((
                "max_leverage".into(),
                format!("max_leverage must be 1.0 or more, got {max_leverage}"),
            ));
        }
        if let Some(lot) = lot_size {
            if lot <= 0.0 {
                problems.push(("lot_size".into(), format!("must be > 0, got {lot}")));
            }
        }
        let min_qty_value = min_qty.or(lot_size);
        if let (Some(q), Some(lot)) = (min_qty, lot_size) {
            if lot > 0.0 && q < lot {
                problems.push((
                    "min_qty".into(),
                    format!("min_qty must be at least lot_size ({lot}), got {q}"),
                ));
            }
        }
        if min_notional < 0.0 {
            problems.push((
                "min_notional".into(),
                format!("must be >= 0, got {min_notional}"),
            ));
        }
        if let Some(t) = tick_size {
            if t <= 0.0 {
                problems.push(("tick_size".into(), format!("must be > 0, got {t}")));
            }
        }
        for (name, fee) in [("taker_fee_bps", taker), ("maker_fee_bps", maker)] {
            if let Some(f) = fee {
                if f < 0.0 {
                    problems.push((name.into(), format!("must be >= 0, got {f}")));
                }
            }
        }

        let label = market_id.clone().unwrap_or_else(|| "<unnamed>".to_owned());
        if !problems.is_empty() {
            return Err(VtError::profile_validation(&label, problems));
        }
        let (
            Some(market_id),
            Some(currency),
            Some(timezone),
            Some(days),
            Some(allow_short),
            Some(lot_size),
            Some(taker),
            Some(kind),
        ) = (
            market_id,
            currency,
            timezone,
            days,
            allow_short,
            lot_size,
            taker,
            kind,
        )
        else {
            return Err(VtError::internal(
                "profile validation passed with a missing field",
            ));
        };
        let mut holidays = holidays;
        holidays.sort();
        holidays.dedup();
        Ok(MarketProfile {
            market_id,
            description,
            currency,
            timezone,
            trading_sessions: sessions,
            weekmask,
            holidays,
            trading_days_per_year: u32::try_from(days).unwrap_or(365),
            allow_short,
            max_leverage,
            lot_size,
            min_qty: min_qty_value.unwrap_or(lot_size),
            min_notional,
            tick_size,
            taker_fee_bps: taker,
            maker_fee_bps: maker.unwrap_or(taker),
            kind,
            settlement_days: fields.settlement_days,
            sell_tax_bps: fields.sell_tax_bps,
            contract_multiplier: fields.contract_multiplier,
            initial_margin_pct: fields.initial_margin_pct,
            maintenance_margin_pct: fields.maintenance_margin_pct,
            fee_per_contract: fields.fee_per_contract,
            at_expiry: fields.at_expiry,
        })
    }

    /// JSON-safe dictionary with a stable key order (it is hashed).
    pub fn to_dict(&self) -> Value {
        serde_json::to_value(self).unwrap_or(Value::Null)
    }

    /// The version of the rules: the first 16 hex characters of the SHA-256 of the canonical
    /// JSON of [`to_dict`](Self::to_dict) (sorted keys, no spaces; Spec 07, section 2.6).
    pub fn profile_hash(&self) -> String {
        let [first, second, ..] = sha256(self.to_dict().to_string().as_bytes());
        format!("{first:08x}{second:08x}")
    }

    /// Fee of one fill: `value * taker_fee_bps / 10000`.
    pub fn taker_fee(&self, value: f64) -> f64 {
        value * self.taker_fee_bps * crate::types::BPS
    }

    /// Parsed trading sessions (valid after construction).
    pub fn sessions(&self) -> Vec<Session> {
        self.trading_sessions
            .iter()
            .filter_map(|s| parse_session(s))
            .collect()
    }
}

/// The profile's kind: `spot` when not given, `None` when the value is not a kind.
fn read_kind(r: &mut DictReader<'_>) -> Option<ProfileKind> {
    let before = r.problems.len();
    let Some(text) = r.opt_str("kind") else {
        return (r.problems.len() == before).then_some(ProfileKind::Spot);
    };
    let kind = ProfileKind::parse(&text);
    if kind.is_none() {
        r.problem(
            "kind",
            format!("must be spot, stock or future, got '{text}'"),
        );
    }
    kind
}

/// Reads a field the kind needs; a missing, `null` or non-finite value is "required".
fn required<'a, T>(
    r: &mut DictReader<'a>,
    key: &str,
    kind: ProfileKind,
    read: fn(&mut DictReader<'a>, &str) -> Option<T>,
) -> Option<T> {
    let before = r.problems.len();
    let value = read(r, key);
    if value.is_none() && r.problems.len() == before {
        r.problem(key, format!("required for kind {}.", kind.as_str()));
    }
    value
}

/// Reads and checks the fields of `kind`, and refuses the fields of the other kinds.
fn read_kind_fields(
    r: &mut DictReader<'_>,
    kind: ProfileKind,
    allow_short: Option<bool>,
    lot_size: Option<f64>,
) -> KindFields {
    for (key, owner) in KIND_KEYS {
        if owner != kind && r.has(key) {
            let owner = owner.as_str();
            r.problem(key, format!("Field '{key}' needs kind: {owner}."));
        }
    }
    match kind {
        ProfileKind::Spot => KindFields::default(),
        ProfileKind::Stock => read_stock_fields(r, allow_short),
        ProfileKind::Future => read_future_fields(r, lot_size),
    }
}

fn read_stock_fields(r: &mut DictReader<'_>, allow_short: Option<bool>) -> KindFields {
    let kind = ProfileKind::Stock;
    let days = required(r, "settlement_days", kind, DictReader::opt_u64);
    let tax = required(r, "sell_tax_bps", kind, DictReader::opt_f64);

    if let Some(d) = days.filter(|d| *d > MAX_SETTLEMENT_DAYS) {
        r.problem(
            "settlement_days",
            format!("must be between 0 and {MAX_SETTLEMENT_DAYS}, got {d}"),
        );
    }
    if let Some(t) = tax.filter(|t| *t < 0.0) {
        r.problem("sell_tax_bps", format!("must be >= 0, got {t}"));
    }
    if allow_short == Some(true) {
        r.problem(
            "allow_short",
            "kind stock must be false in this version (short stock needs borrow data).",
        );
    }

    KindFields {
        settlement_days: days.and_then(|d| u32::try_from(d).ok()),
        sell_tax_bps: tax,
        ..KindFields::default()
    }
}

fn read_future_fields(r: &mut DictReader<'_>, lot_size: Option<f64>) -> KindFields {
    let kind = ProfileKind::Future;
    let multiplier = required(r, "contract_multiplier", kind, DictReader::opt_f64);
    let initial = required(r, "initial_margin_pct", kind, DictReader::opt_f64);
    let maintenance = required(r, "maintenance_margin_pct", kind, DictReader::opt_f64);
    let fee = read_fee_per_contract(r);
    let at_expiry = read_at_expiry(r);

    if let Some(m) = multiplier.filter(|m| *m <= 0.0) {
        r.problem("contract_multiplier", format!("must be > 0, got {m}"));
    }
    if let Some(i) = initial.filter(|i| *i <= 0.0 || *i > 1.0) {
        r.problem(
            "initial_margin_pct",
            format!("must be > 0 and <= 1, got {i}"),
        );
    }
    if let Some(m) = maintenance.filter(|m| *m <= 0.0) {
        r.problem("maintenance_margin_pct", format!("must be > 0, got {m}"));
    }
    if let (Some(i), Some(m)) = (initial, maintenance) {
        if m > i {
            r.problem(
                "maintenance_margin_pct",
                "maintenance_margin_pct must not exceed initial_margin_pct.",
            );
        }
    }
    // A lot of 0 or less already has its own problem.
    if lot_size.is_some_and(|lot| lot > 0.0 && lot.fract() != 0.0) {
        r.problem("lot_size", "kind future trades whole contracts.");
    }

    KindFields {
        contract_multiplier: multiplier,
        initial_margin_pct: initial,
        maintenance_margin_pct: maintenance,
        fee_per_contract: Some(fee),
        at_expiry,
        ..KindFields::default()
    }
}

/// `fee_per_contract`, 0 when left out. A written `null` or non-finite number is not a 0.
fn read_fee_per_contract(r: &mut DictReader<'_>) -> f64 {
    let before = r.problems.len();
    let fee = r.opt_f64("fee_per_contract");
    if fee.is_none() && r.has("fee_per_contract") && r.problems.len() == before {
        r.problem(
            "fee_per_contract",
            "must be a finite number >= 0; leave the field out for 0",
        );
    }
    if let Some(f) = fee.filter(|f| *f < 0.0) {
        r.problem("fee_per_contract", format!("must be >= 0, got {f}"));
    }
    fee.unwrap_or(0.0)
}

fn read_at_expiry(r: &mut DictReader<'_>) -> Option<AtExpiry> {
    let text = required(r, "at_expiry", ProfileKind::Future, DictReader::opt_str)?;
    // Read by the enum's own spelling: this crate writes the word of a panel column only in
    // `schema.rs` (`tests/purity.rs`).
    let rule = serde_json::from_value(Value::String(text.clone())).ok();
    if rule.is_none() {
        r.problem("at_expiry", format!("must be roll or close, got '{text}'"));
    }
    rule
}

/// SHA-256 (FIPS 180-4). Written here because the core takes no hashing dependency.
fn sha256(data: &[u8]) -> [u32; 8] {
    const ROUNDS: [u32; 64] = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4,
        0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe,
        0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f,
        0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
        0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc,
        0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
        0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116,
        0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7,
        0xc67178f2,
    ];
    let mut state: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab,
        0x5be0cd19,
    ];

    // Padding: a 1 bit, zeros, then the length in bits as 8 bytes, to a multiple of 64.
    let mut message = data.to_vec();
    message.push(0x80);
    while message.len() % 64 != 56 {
        message.push(0);
    }
    let bits = (data.len() as u64).wrapping_mul(8);
    message.extend_from_slice(&bits.to_be_bytes());

    for block in message.as_chunks::<64>().0 {
        // The schedule's next 16 words; each round uses the first and appends a new one.
        let mut words = [0u32; 16];
        for (word, bytes) in words.iter_mut().zip(block.as_chunks::<4>().0) {
            *word = bytes
                .iter()
                .fold(0, |word, byte| (word << 8) | u32::from(*byte));
        }

        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h] = state;
        for round in ROUNDS {
            let [w0, w1, _, _, _, _, _, _, _, w9, _, _, _, _, w14, _] = words;
            let big1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let choose = (e & f) ^ (!e & g);
            let t1 = h
                .wrapping_add(big1)
                .wrapping_add(choose)
                .wrapping_add(round)
                .wrapping_add(w0);
            let big0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let majority = (a & b) ^ (a & c) ^ (b & c);
            let t2 = big0.wrapping_add(majority);
            (h, g, f, e) = (g, f, e, d.wrapping_add(t1));
            (d, c, b, a) = (c, b, a, t1.wrapping_add(t2));

            let small0 = w1.rotate_right(7) ^ w1.rotate_right(18) ^ (w1 >> 3);
            let small1 = w14.rotate_right(17) ^ w14.rotate_right(19) ^ (w14 >> 10);
            words.rotate_left(1);
            if let Some(last) = words.last_mut() {
                *last = w0
                    .wrapping_add(small0)
                    .wrapping_add(w9)
                    .wrapping_add(small1);
            }
        }

        for (word, add) in state.iter_mut().zip([a, b, c, d, e, f, g, h]) {
            *word = word.wrapping_add(add);
        }
    }
    state
}

fn validate_sessions(sessions: &[String], present: bool, problems: &mut Vec<Problem>) {
    if present && sessions.is_empty() {
        problems.push((
            "trading_sessions".into(),
            "must contain at least one HH:MM-HH:MM session".into(),
        ));
        return;
    }
    let mut previous_end = 0;
    for (i, text) in sessions.iter().enumerate() {
        match parse_session(text) {
            None => problems.push((
                format!("trading_sessions[{i}]"),
                format!("'{text}' is not HH:MM-HH:MM"),
            )),
            Some(session) => {
                if session.start_minute < previous_end {
                    problems.push((
                        format!("trading_sessions[{i}]"),
                        format!("'{text}' overlaps or precedes the previous session; sessions must increase"),
                    ));
                }
                previous_end = session.end_minute;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::error::ErrorKind;
    use serde_json::json;

    pub(crate) fn spot() -> Value {
        json!({
            "market_id": "binance_spot",
            "description": "Binance spot market, default fee tier, USDT quote",
            "currency": "USDT",
            "timezone": "UTC",
            "trading_sessions": ["00:00-24:00"],
            "weekmask": "1111111",
            "trading_days_per_year": 365,
            "allow_short": false,
            "max_leverage": 1.0,
            "lot_size": 0.00001,
            "min_notional": 5.0,
            "tick_size": 0.01,
            "taker_fee_bps": 10.0,
            "maker_fee_bps": 10.0
        })
    }

    fn problems_of(value: Value) -> Vec<Problem> {
        let err = MarketProfile::from_dict(&value).unwrap_err();
        assert_eq!(err.kind, ErrorKind::ProfileValidation);
        err.problems
    }

    #[test]
    fn binance_spot_validates_and_defaults_apply() {
        let p = MarketProfile::from_dict(&spot()).unwrap();
        assert_eq!(p.market_id, "binance_spot");
        assert_eq!(p.min_qty, p.lot_size);
        assert!(!p.allow_short);
        assert_eq!(
            p.sessions(),
            vec![Session {
                start_minute: 0,
                end_minute: 1440
            }]
        );
        assert!((p.taker_fee(1000.0) - 1.0).abs() < 1e-12);
    }

    #[test]
    fn optional_fields_default() {
        let mut v = spot();
        for key in [
            "weekmask",
            "max_leverage",
            "min_notional",
            "maker_fee_bps",
            "description",
            "tick_size",
        ] {
            v.as_object_mut().unwrap().remove(key);
        }
        let p = MarketProfile::from_dict(&v).unwrap();
        assert_eq!(p.weekmask, "1111111");
        assert_eq!(p.max_leverage, 1.0);
        assert_eq!(p.min_notional, 0.0);
        assert_eq!(p.maker_fee_bps, p.taker_fee_bps);
        assert_eq!(p.tick_size, None);
    }

    #[test]
    fn reports_every_problem_at_once_with_field_names() {
        let mut v = spot();
        let o = v.as_object_mut().unwrap();
        o.insert("lot_size".into(), json!(0));
        o.insert("trading_sessions".into(), json!(["00:00-24:00", "9am-5pm"]));
        o.insert("board_lot".into(), json!(1));
        let problems = problems_of(v);
        assert_eq!(problems.len(), 3, "{problems:?}");
        assert!(problems.contains(&("lot_size".into(), "must be > 0, got 0".into())));
        assert!(
            problems
                .iter()
                .any(|(f, m)| f == "trading_sessions[1]"
                    && m.contains("'9am-5pm' is not HH:MM-HH:MM"))
        );
        assert!(problems
            .iter()
            .any(|(f, m)| f == "board_lot" && m.contains("did you mean 'lot_size'")));
    }

    #[test]
    fn removed_keys_point_to_spec_07() {
        let mut v = spot();
        v.as_object_mut()
            .unwrap()
            .insert("account_model".into(), json!("cash"));
        let problems = problems_of(v);
        assert_eq!(
            problems[0].1,
            "Field 'account_model' is not supported in this version (see Spec 07, section 1)."
        );
    }

    #[test]
    fn cross_field_rules() {
        let mut v = spot();
        v.as_object_mut()
            .unwrap()
            .insert("min_qty".into(), json!(0.000001));
        assert!(problems_of(v)[0]
            .1
            .contains("min_qty must be at least lot_size"));
        let mut v = spot();
        v.as_object_mut()
            .unwrap()
            .insert("max_leverage".into(), json!(0.5));
        assert!(problems_of(v)[0]
            .1
            .contains("max_leverage must be 1.0 or more"));
    }

    #[test]
    fn field_rules() {
        let cases = [
            ("market_id", json!("Binance-Spot"), "market_id"),
            ("currency", json!("usdt"), "currency"),
            ("timezone", json!("Mars/Base"), "timezone"),
            ("weekmask", json!("11111"), "weekmask"),
            ("weekmask", json!("0000000"), "weekmask"),
            ("trading_days_per_year", json!(400), "trading_days_per_year"),
            ("taker_fee_bps", json!(-1), "taker_fee_bps"),
            ("min_notional", json!(-5), "min_notional"),
            ("tick_size", json!(0), "tick_size"),
            ("holidays", json!(["2026-02-30"]), "holidays[0]"),
            ("allow_short", json!("yes"), "allow_short"),
        ];
        for (key, bad, field) in cases {
            let mut v = spot();
            v.as_object_mut().unwrap().insert(key.into(), bad.clone());
            let problems = problems_of(v);
            assert!(
                problems.iter().any(|(f, _)| f == field),
                "{key}={bad}: {problems:?}"
            );
        }
    }

    #[test]
    fn sessions_must_increase_without_overlap() {
        let mut v = spot();
        v.as_object_mut().unwrap().insert(
            "trading_sessions".into(),
            json!(["13:00-15:00", "09:00-11:30"]),
        );
        assert!(problems_of(v)[0].1.contains("overlaps or precedes"));
        let mut v = spot();
        v.as_object_mut().unwrap().insert(
            "trading_sessions".into(),
            json!(["09:00-11:30", "13:00-15:00"]),
        );
        assert_eq!(MarketProfile::from_dict(&v).unwrap().sessions().len(), 2);
    }

    #[test]
    fn missing_required_fields_are_listed() {
        let problems = problems_of(json!({"market_id": "x"}));
        let fields: Vec<_> = problems.iter().map(|(f, _)| f.as_str()).collect();
        for required in [
            "currency",
            "timezone",
            "trading_sessions",
            "trading_days_per_year",
            "allow_short",
            "lot_size",
            "taker_fee_bps",
        ] {
            assert!(fields.contains(&required), "{required} in {fields:?}");
        }
    }

    #[test]
    fn to_dict_round_trips_and_is_stable() {
        let p = MarketProfile::from_dict(&spot()).unwrap();
        let again = MarketProfile::from_dict(&p.to_dict()).unwrap();
        assert_eq!(p, again);
        assert_eq!(p.to_dict().to_string(), again.to_dict().to_string());
        let keys: Vec<_> = p.to_dict().as_object().unwrap().keys().cloned().collect();
        let mut sorted = keys.clone();
        sorted.sort();
        assert_eq!(keys, sorted);
    }

    #[test]
    fn has_no_position_mode_or_removed_fields() {
        let keys: Vec<_> = MarketProfile::from_dict(&spot())
            .unwrap()
            .to_dict()
            .as_object()
            .unwrap()
            .keys()
            .cloned()
            .collect();
        assert!(!keys.iter().any(|k| k == "position_mode"));
        for removed in REMOVED_PROFILE_KEYS {
            assert!(!keys.iter().any(|k| k == removed));
        }
    }

    /// The stock example of Spec 07, section 10.3.
    fn stock() -> Value {
        json!({
            "market_id": "vn_stock_example",
            "description": "Vietnam stocks, long only (example values)",
            "kind": "stock",
            "currency": "VND",
            "timezone": "Asia/Ho_Chi_Minh",
            "trading_sessions": ["09:00-11:30", "13:00-14:45"],
            "weekmask": "1111100",
            "holidays": [],
            "trading_days_per_year": 250,
            "allow_short": false,
            "lot_size": 100,
            "min_notional": 0,
            "taker_fee_bps": 15,
            "settlement_days": 2,
            "sell_tax_bps": 10
        })
    }

    /// The future example of Spec 07, section 10.3.
    fn future() -> Value {
        json!({
            "market_id": "vn30_future_roll_example",
            "description": "VN30 index futures, front month, rolled at expiry (example values)",
            "kind": "future",
            "currency": "VND",
            "timezone": "Asia/Ho_Chi_Minh",
            "trading_sessions": ["08:45-11:30", "13:00-14:45"],
            "weekmask": "1111100",
            "holidays": [],
            "trading_days_per_year": 250,
            "allow_short": true,
            "lot_size": 1,
            "taker_fee_bps": 0,
            "fee_per_contract": 20000,
            "contract_multiplier": 100000,
            "initial_margin_pct": 0.17,
            "maintenance_margin_pct": 0.136,
            "at_expiry": "roll"
        })
    }

    fn with(mut base: Value, key: &str, value: Value) -> Value {
        base.as_object_mut().unwrap().insert(key.into(), value);
        base
    }

    fn without(mut base: Value, key: &str) -> Value {
        base.as_object_mut().unwrap().remove(key);
        base
    }

    fn only_problem(value: Value) -> (String, String) {
        let mut problems = problems_of(value);
        assert_eq!(problems.len(), 1, "{problems:?}");
        problems.remove(0)
    }

    fn problem(field: &str, message: &str) -> (String, String) {
        (field.to_owned(), message.to_owned())
    }

    #[test]
    fn the_two_example_profiles_load() {
        let p = MarketProfile::from_dict(&stock()).unwrap();
        assert_eq!(p.kind, ProfileKind::Stock);
        assert_eq!(p.settlement_days, Some(2));
        assert_eq!(p.sell_tax_bps, Some(10.0));
        assert_eq!(p.contract_multiplier, None);
        assert_eq!(MarketProfile::from_dict(&p.to_dict()).unwrap(), p);

        let p = MarketProfile::from_dict(&future()).unwrap();
        assert_eq!(p.kind, ProfileKind::Future);
        assert_eq!(p.contract_multiplier, Some(100_000.0));
        assert_eq!(p.initial_margin_pct, Some(0.17));
        assert_eq!(p.maintenance_margin_pct, Some(0.136));
        assert_eq!(p.fee_per_contract, Some(20_000.0));
        assert_eq!(p.at_expiry, Some(AtExpiry::Roll));
        assert_eq!(p.settlement_days, None);
        assert_eq!(MarketProfile::from_dict(&p.to_dict()).unwrap(), p);
    }

    #[test]
    fn a_spot_dictionary_has_no_kind_keys() {
        let plain = MarketProfile::from_dict(&spot()).unwrap();
        let named = MarketProfile::from_dict(&with(spot(), "kind", json!("spot"))).unwrap();
        assert_eq!(plain, named);
        assert_eq!(plain.kind, ProfileKind::Spot);
        let dict = plain.to_dict();
        let keys: Vec<_> = dict.as_object().unwrap().keys().collect();
        assert_eq!(keys.len(), 16);
        assert!(!keys.iter().any(|k| *k == "kind"));
        for (key, _) in KIND_KEYS {
            assert!(!keys.iter().any(|k| *k == key), "{key}");
        }
    }

    #[test]
    fn a_field_of_another_kind_is_refused() {
        for (key, owner) in KIND_KEYS {
            let owner = owner.as_str();
            let (field, message) = only_problem(with(spot(), key, json!(1)));
            assert_eq!(field, key);
            assert_eq!(message, format!("Field '{key}' needs kind: {owner}."));
        }
        assert_eq!(
            only_problem(with(spot(), "contract_multiplier", json!(null))),
            problem(
                "contract_multiplier",
                "Field 'contract_multiplier' needs kind: future."
            )
        );
        assert_eq!(
            only_problem(with(future(), "settlement_days", json!(2))),
            problem(
                "settlement_days",
                "Field 'settlement_days' needs kind: stock."
            )
        );
        assert_eq!(
            only_problem(with(stock(), "at_expiry", json!("roll"))),
            problem("at_expiry", "Field 'at_expiry' needs kind: future.")
        );
    }

    #[test]
    fn a_field_the_kind_requires_is_reported() {
        for key in ["settlement_days", "sell_tax_bps"] {
            let expected = problem(key, "required for kind stock.");
            assert_eq!(only_problem(without(stock(), key)), expected);
            assert_eq!(only_problem(with(stock(), key, json!(null))), expected);
        }
        for key in [
            "contract_multiplier",
            "initial_margin_pct",
            "maintenance_margin_pct",
            "at_expiry",
        ] {
            let expected = problem(key, "required for kind future.");
            assert_eq!(only_problem(without(future(), key)), expected);
            assert_eq!(only_problem(with(future(), key, json!(null))), expected);
        }
        let p = MarketProfile::from_dict(&without(future(), "fee_per_contract")).unwrap();
        assert_eq!(p.fee_per_contract, Some(0.0));
    }

    #[test]
    fn a_stock_profile_is_long_only() {
        assert_eq!(
            only_problem(with(stock(), "allow_short", json!(true))),
            problem(
                "allow_short",
                "kind stock must be false in this version (short stock needs borrow data)."
            )
        );
    }

    #[test]
    fn maintenance_margin_does_not_exceed_initial_margin() {
        assert_eq!(
            only_problem(with(future(), "maintenance_margin_pct", json!(0.18))),
            problem(
                "maintenance_margin_pct",
                "maintenance_margin_pct must not exceed initial_margin_pct."
            )
        );
        let equal = with(future(), "maintenance_margin_pct", json!(0.17));
        assert!(MarketProfile::from_dict(&equal).is_ok());
    }

    #[test]
    fn a_future_trades_whole_contracts() {
        for lot in [json!(0.5), json!(1.5)] {
            assert_eq!(
                only_problem(with(future(), "lot_size", lot)),
                problem("lot_size", "kind future trades whole contracts.")
            );
        }
        assert!(MarketProfile::from_dict(&with(future(), "lot_size", json!(5.0))).is_ok());
        assert_eq!(
            only_problem(with(future(), "lot_size", json!(0))),
            problem("lot_size", "must be > 0, got 0")
        );
    }

    #[test]
    fn kind_fields_are_in_range() {
        let cases = [
            (
                stock(),
                "settlement_days",
                json!(6),
                "must be between 0 and 5, got 6",
            ),
            (
                stock(),
                "settlement_days",
                json!(-1),
                "must be a whole number >= 0",
            ),
            (
                stock(),
                "settlement_days",
                json!(1.5),
                "must be a whole number >= 0",
            ),
            (stock(), "sell_tax_bps", json!(-1), "must be >= 0, got -1"),
            (stock(), "sell_tax_bps", json!("10"), "must be a number"),
            (
                future(),
                "contract_multiplier",
                json!(0),
                "must be > 0, got 0",
            ),
            (
                future(),
                "contract_multiplier",
                json!(-5),
                "must be > 0, got -5",
            ),
            (
                future(),
                "initial_margin_pct",
                json!(1.5),
                "must be > 0 and <= 1, got 1.5",
            ),
            (
                future(),
                "maintenance_margin_pct",
                json!(0),
                "must be > 0, got 0",
            ),
            (
                future(),
                "maintenance_margin_pct",
                json!(-0.1),
                "must be > 0, got -0.1",
            ),
            (
                future(),
                "fee_per_contract",
                json!(-1),
                "must be >= 0, got -1",
            ),
            (
                future(),
                "fee_per_contract",
                json!(null),
                "must be a finite number >= 0",
            ),
            (
                future(),
                "at_expiry",
                json!("hold"),
                "must be roll or close, got 'hold'",
            ),
            (future(), "at_expiry", json!(1), "must be text"),
        ];
        for (base, key, bad, expected) in cases {
            let (field, message) = only_problem(with(base, key, bad.clone()));
            assert_eq!(field, key, "{key}={bad}");
            assert!(message.starts_with(expected), "{key}={bad}: {message}");
        }
        for initial in [json!(0), json!(-0.2)] {
            let problems = problems_of(with(future(), "initial_margin_pct", initial));
            assert!(
                problems[0].1.starts_with("must be > 0 and <= 1"),
                "{problems:?}"
            );
        }
        for days in [json!(0), json!(5)] {
            assert!(MarketProfile::from_dict(&with(stock(), "settlement_days", days)).is_ok());
        }
    }

    #[test]
    fn an_unknown_kind_is_one_problem() {
        assert_eq!(
            only_problem(with(future(), "kind", json!("perpetual"))),
            problem("kind", "must be spot, stock or future, got 'perpetual'")
        );
        let (field, message) = only_problem(with(spot(), "kind", json!(3)));
        assert_eq!(field, "kind");
        assert!(message.starts_with("must be text"), "{message}");
    }

    #[test]
    fn every_kind_problem_is_listed_at_once() {
        let mut v = without(future(), "contract_multiplier");
        v = with(v, "lot_size", json!(0.5));
        v = with(v, "sell_tax_bps", json!(10));
        v = with(v, "at_expiry", json!("hold"));
        let err = MarketProfile::from_dict(&v).unwrap_err();
        for line in [
            "  - sell_tax_bps: Field 'sell_tax_bps' needs kind: stock.",
            "  - contract_multiplier: required for kind future.",
            "  - at_expiry: must be roll or close, got 'hold'",
            "  - lot_size: kind future trades whole contracts.",
        ] {
            assert!(err.message.contains(line), "{line}\n{}", err.message);
        }
        assert_eq!(err.problems.len(), 4);
    }

    #[test]
    fn sha256_matches_the_standard_vectors() {
        let hex = |data: &[u8]| -> String {
            sha256(data)
                .iter()
                .map(|word| format!("{word:08x}"))
                .collect()
        };
        assert_eq!(
            hex(b""),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );
        assert_eq!(
            hex(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
        assert_eq!(
            hex(b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq"),
            "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"
        );
        // Lengths around the padding boundary and over many blocks.
        for (length, prefix) in [
            (55, "9f4390f8d30c2dd9"),
            (56, "b35439a4ac6f0948"),
            (63, "7d3e74a05d7db15b"),
            (64, "ffe054fe7ae0cb6d"),
            (65, "635361c48bb9eab1"),
            (1000, "41edece42d63e8d9"),
        ] {
            assert!(hex(&vec![b'a'; length]).starts_with(prefix), "{length}");
        }
    }

    #[test]
    fn profile_hash_is_stable_and_changes_with_any_field() {
        // `sha256sum` of the canonical JSON of the spot profile above.
        let hash = MarketProfile::from_dict(&spot()).unwrap().profile_hash();
        assert_eq!(hash, "0949c0b1acd0d5a8");
        let reordered: Value = serde_json::from_str(
            r#"{"maker_fee_bps":10.0,"taker_fee_bps":10.0,"tick_size":0.01,"min_notional":5.0,
                "lot_size":0.00001,"max_leverage":1.0,"allow_short":false,
                "trading_days_per_year":365,"weekmask":"1111111",
                "trading_sessions":["00:00-24:00"],"timezone":"UTC","currency":"USDT",
                "description":"Binance spot market, default fee tier, USDT quote",
                "market_id":"binance_spot"}"#,
        )
        .unwrap();
        assert_eq!(
            MarketProfile::from_dict(&reordered).unwrap().profile_hash(),
            hash
        );

        let changes = [
            ("market_id", json!("other")),
            ("description", json!("other")),
            ("currency", json!("USD")),
            ("timezone", json!("Asia/Ho_Chi_Minh")),
            ("trading_sessions", json!(["00:00-12:00"])),
            ("weekmask", json!("1111100")),
            ("holidays", json!(["2026-01-01"])),
            ("trading_days_per_year", json!(250)),
            ("allow_short", json!(true)),
            ("max_leverage", json!(2.0)),
            ("lot_size", json!(2.0)),
            ("min_qty", json!(3.0)),
            ("min_notional", json!(6.0)),
            ("tick_size", json!(0.02)),
            ("taker_fee_bps", json!(11.0)),
            ("maker_fee_bps", json!(9.0)),
        ];
        let kind_changes = [
            (stock(), "settlement_days", json!(1)),
            (stock(), "sell_tax_bps", json!(11)),
            (future(), "contract_multiplier", json!(10)),
            (future(), "initial_margin_pct", json!(0.2)),
            (future(), "maintenance_margin_pct", json!(0.1)),
            (future(), "fee_per_contract", json!(1)),
            (future(), "at_expiry", json!("close")),
        ];
        let all = changes
            .into_iter()
            .map(|(key, value)| (spot(), key, value))
            .chain(kind_changes);
        let mut seen = 0;
        for (base, key, value) in all {
            let before = MarketProfile::from_dict(&base).unwrap().profile_hash();
            let after = MarketProfile::from_dict(&with(base, key, value))
                .unwrap()
                .profile_hash();
            assert_eq!(after.len(), 16);
            assert_ne!(before, after, "{key}");
            seen += 1;
        }
        // Every key but `kind`, whose change the next assertions cover.
        assert_eq!(seen, PROFILE_KEYS.len() - 1);

        let as_stock = with(
            with(spot(), "kind", json!("stock")),
            "settlement_days",
            json!(0),
        );
        let as_stock = with(as_stock, "sell_tax_bps", json!(0));
        assert_ne!(
            MarketProfile::from_dict(&as_stock).unwrap().profile_hash(),
            hash
        );
    }

    #[test]
    fn session_parser() {
        assert_eq!(
            parse_session("00:00-24:00"),
            Some(Session {
                start_minute: 0,
                end_minute: 1440
            })
        );
        assert_eq!(parse_session("09:30-11:30").unwrap().start_minute, 570);
        for bad in [
            "9:00-10:00",
            "10:00-09:00",
            "10:00-10:00",
            "24:00-24:00",
            "00:00-24:30",
            "ab-cd",
            "",
        ] {
            assert_eq!(parse_session(bad), None, "{bad}");
        }
    }
}
