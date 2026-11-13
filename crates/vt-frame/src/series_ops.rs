//! Operators and element-wise methods of `Series` (Spec 04, sections 2.3, 4, 5, 6.1, 6.2).
//!
//! Combination rules: `Series op Series` needs the same parent; `Series op scalar` broadcasts;
//! a text Series may be compared with `==` / `!=` to text; anything else is a `TypeError`.
//! Missing values: null in, null out; comparisons with null are null; logic is Kleene.
//! `NaN` and infinity never survive: they become null in `Series::from_f64`.

use vt_core::error::{VtError, VtResult};
use vt_core::panel::parse_iso_utc;
use vt_core::types::DateTimeNs;

use crate::series::{DType, Series, Values};

/// A constant operand.
#[derive(Debug, Clone, PartialEq)]
pub enum Scalar {
    /// Float.
    F64(f64),
    /// Integer.
    I64(i64),
    /// Boolean.
    Bool(bool),
    /// Text.
    Str(String),
}

impl Scalar {
    pub(crate) fn as_f64(&self) -> Option<f64> {
        match self {
            Scalar::F64(x) => Some(*x),
            Scalar::I64(i) => Some(*i as f64),
            Scalar::Bool(b) => Some(f64::from(*b)),
            Scalar::Str(_) => None,
        }
    }

    pub(crate) fn kind(&self) -> &'static str {
        match self {
            Scalar::F64(_) => "float",
            Scalar::I64(_) => "int",
            Scalar::Bool(_) => "bool",
            Scalar::Str(_) => "str",
        }
    }
}

/// The right-hand side of an operator.
#[derive(Debug, Clone)]
pub enum Operand<'a> {
    /// Another Series of the same parent.
    Series(&'a Series),
    /// A constant, broadcast to every row.
    Scalar(Scalar),
}

impl<'a> From<&'a Series> for Operand<'a> {
    fn from(s: &'a Series) -> Self {
        Operand::Series(s)
    }
}
impl From<f64> for Operand<'_> {
    fn from(x: f64) -> Self {
        Operand::Scalar(Scalar::F64(x))
    }
}
impl From<i64> for Operand<'_> {
    fn from(x: i64) -> Self {
        Operand::Scalar(Scalar::I64(x))
    }
}
impl From<bool> for Operand<'_> {
    fn from(x: bool) -> Self {
        Operand::Scalar(Scalar::Bool(x))
    }
}
impl From<&str> for Operand<'_> {
    fn from(x: &str) -> Self {
        Operand::Scalar(Scalar::Str(x.to_owned()))
    }
}
impl From<Scalar> for Operand<'_> {
    fn from(x: Scalar) -> Self {
        Operand::Scalar(x)
    }
}

/// Arithmetic operators.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BinOp {
    /// `+`
    Add,
    /// `-`
    Sub,
    /// `*`
    Mul,
    /// `/` (division by zero gives null)
    Div,
    /// `//` (floor division; division by zero gives null)
    FloorDiv,
    /// `%` (result has the sign of the divisor; modulo zero gives null)
    Mod,
    /// `**`
    Pow,
}

impl BinOp {
    fn symbol(self) -> &'static str {
        match self {
            BinOp::Add => "+",
            BinOp::Sub => "-",
            BinOp::Mul => "*",
            BinOp::Div => "/",
            BinOp::FloorDiv => "//",
            BinOp::Mod => "%",
            BinOp::Pow => "**",
        }
    }

    fn keeps_int(self) -> bool {
        matches!(
            self,
            BinOp::Add | BinOp::Sub | BinOp::Mul | BinOp::FloorDiv | BinOp::Mod
        )
    }

    fn apply(self, a: f64, b: f64) -> Option<f64> {
        match self {
            BinOp::Add => Some(a + b),
            BinOp::Sub => Some(a - b),
            BinOp::Mul => Some(a * b),
            BinOp::Div => (b != 0.0).then(|| a / b),
            BinOp::FloorDiv => (b != 0.0).then(|| (a / b).floor()),
            BinOp::Mod => (b != 0.0).then(|| a - b * (a / b).floor()),
            BinOp::Pow => Some(libm::pow(a, b)),
        }
    }

    fn apply_int(self, a: i64, b: i64) -> Option<i64> {
        match self {
            BinOp::Add => a.checked_add(b),
            BinOp::Sub => a.checked_sub(b),
            BinOp::Mul => a.checked_mul(b),
            BinOp::FloorDiv => {
                let q = a.checked_div(b)?;
                let r = a.checked_rem(b)?;
                Some(if r != 0 && ((r < 0) != (b < 0)) {
                    q - 1
                } else {
                    q
                })
            }
            BinOp::Mod => {
                let r = a.checked_rem(b)?;
                Some(if r != 0 && ((r < 0) != (b < 0)) {
                    r + b
                } else {
                    r
                })
            }
            BinOp::Div | BinOp::Pow => None,
        }
    }
}

/// Comparison operators.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CmpOp {
    /// `==`
    Eq,
    /// `!=`
    Ne,
    /// `<`
    Lt,
    /// `<=`
    Le,
    /// `>`
    Gt,
    /// `>=`
    Ge,
}

impl CmpOp {
    fn test(self, ord: std::cmp::Ordering) -> bool {
        use std::cmp::Ordering::{Equal, Greater, Less};
        match self {
            CmpOp::Eq => ord == Equal,
            CmpOp::Ne => ord != Equal,
            CmpOp::Lt => ord == Less,
            CmpOp::Le => ord != Greater,
            CmpOp::Gt => ord == Greater,
            CmpOp::Ge => ord != Less,
        }
    }

    fn is_equality(self) -> bool {
        matches!(self, CmpOp::Eq | CmpOp::Ne)
    }
}

/// Boolean operators (Kleene logic).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LogicOp {
    /// `&`
    And,
    /// `|`
    Or,
    /// `^`
    Xor,
}

/// Target types of [`Series::astype`].
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CastTo {
    /// `float`
    Float,
    /// `int`
    Int,
    /// `bool`
    Bool,
    /// `str`
    Str,
}

/// Right-hand values broadcast to the length of the Series.
enum Rhs {
    Numbers(Vec<Option<f64>>),
    Ints(Vec<Option<i64>>),
}

pub(crate) fn broadcast<T: Clone>(value: T, n: usize) -> Vec<Option<T>> {
    vec![Some(value); n]
}

fn type_error_scalar(op: &str, series: &Series, scalar: &Scalar) -> VtError {
    VtError::type_error(format!(
        "unsupported operand for {op}: {} Series '{}' and {} {:?}. Use a number, bool or a Series \
         of the same DataFrame.",
        series.dtype(),
        series.name(),
        scalar.kind(),
        scalar
    ))
}

impl Series {
    // ---------------------------------------------------------------- arithmetic

    /// `self op rhs` (or `rhs op self` when `reflected`). See the module docs for the rules.
    pub fn arith(&self, op: BinOp, rhs: Operand<'_>, reflected: bool) -> VtResult<Series> {
        let n = self.len();
        let int_path = op.keeps_int() && self.dtype() == DType::Int64;
        let right = match &rhs {
            Operand::Series(other) => {
                self.check_parent(other)?;
                if int_path && other.dtype() == DType::Int64 {
                    match other.values()? {
                        Values::I64(v) => Rhs::Ints(v),
                        _ => Rhs::Numbers(other.f64_values()?),
                    }
                } else {
                    Rhs::Numbers(other.f64_values()?)
                }
            }
            Operand::Scalar(Scalar::I64(i)) if int_path => Rhs::Ints(broadcast(*i, n)),
            Operand::Scalar(scalar) => match scalar.as_f64() {
                Some(x) => Rhs::Numbers(broadcast(x, n)),
                None => return Err(type_error_scalar(op.symbol(), self, scalar)),
            },
        };
        if let (Rhs::Ints(right), true) = (&right, int_path) {
            if let Values::I64(left) = self.values()? {
                let out = left
                    .iter()
                    .zip(right)
                    .map(|(a, b)| match (a, b) {
                        (Some(a), Some(b)) if reflected => op.apply_int(*b, *a),
                        (Some(a), Some(b)) => op.apply_int(*a, *b),
                        _ => None,
                    })
                    .collect();
                return self.like(Values::I64(out));
            }
        }
        let right = match right {
            Rhs::Numbers(v) => v,
            Rhs::Ints(v) => v.into_iter().map(|x| x.map(|i| i as f64)).collect(),
        };
        let left = self.f64_values()?;
        let out = left
            .iter()
            .zip(&right)
            .map(|(a, b)| match (a, b) {
                (Some(a), Some(b)) if reflected => op.apply(*b, *a),
                (Some(a), Some(b)) => op.apply(*a, *b),
                _ => None,
            })
            .collect();
        self.like(Values::F64(out))
    }

    /// `self + rhs`.
    pub fn add<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.arith(BinOp::Add, rhs.into(), false)
    }

    /// `self - rhs`.
    pub fn sub<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.arith(BinOp::Sub, rhs.into(), false)
    }

    /// `self * rhs`.
    pub fn mul<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.arith(BinOp::Mul, rhs.into(), false)
    }

    /// `self / rhs`; division by zero gives null.
    pub fn div<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.arith(BinOp::Div, rhs.into(), false)
    }

    /// `self // rhs`.
    pub fn floordiv<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.arith(BinOp::FloorDiv, rhs.into(), false)
    }

    /// `self % rhs`.
    pub fn rem<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.arith(BinOp::Mod, rhs.into(), false)
    }

    /// `self ** rhs`.
    pub fn pow<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.arith(BinOp::Pow, rhs.into(), false)
    }

    /// `-self`.
    pub fn neg(&self) -> VtResult<Series> {
        match self.values()? {
            Values::I64(v) => self.like(Values::I64(
                v.into_iter()
                    .map(|x| x.and_then(i64::checked_neg))
                    .collect(),
            )),
            Values::F64(v) => {
                self.like(Values::F64(v.into_iter().map(|x| x.map(|f| -f)).collect()))
            }
            _ => Err(VtError::type_error(format!(
                "cannot negate a {} Series ('{}'). Negate a numeric Series, or use ~ for booleans.",
                self.dtype(),
                self.name()
            ))),
        }
    }

    /// Absolute value; integers stay integers.
    pub fn abs(&self) -> VtResult<Series> {
        match self.values()? {
            Values::I64(v) => self.like(Values::I64(
                v.into_iter()
                    .map(|x| x.and_then(i64::checked_abs))
                    .collect(),
            )),
            Values::F64(v) => self.like(Values::F64(
                v.into_iter().map(|x| x.map(f64::abs)).collect(),
            )),
            _ => Err(VtError::type_error(format!(
                "abs() needs a numeric Series, got {} Series '{}'.",
                self.dtype(),
                self.name()
            ))),
        }
    }

    // ---------------------------------------------------------------- comparison

    /// Comparison; the result is a boolean Series, null where either side is null.
    pub fn compare(&self, op: CmpOp, rhs: Operand<'_>) -> VtResult<Series> {
        let n = self.len();
        if let Operand::Series(other) = &rhs {
            self.check_parent(other)?;
        }
        let out: Vec<Option<bool>> = match self.dtype() {
            DType::String => {
                let left = match self.values()? {
                    Values::Str(v) => v,
                    _ => Vec::new(),
                };
                let right = match &rhs {
                    Operand::Scalar(Scalar::Str(s)) => broadcast(s.clone(), n),
                    Operand::Series(other) if other.dtype() == DType::String => {
                        match other.values()? {
                            Values::Str(v) => v,
                            _ => Vec::new(),
                        }
                    }
                    Operand::Scalar(s) => return Err(type_error_scalar(cmp_name(op), self, s)),
                    Operand::Series(other) => return Err(mismatch(op, self, other)),
                };
                if !op.is_equality() {
                    return Err(VtError::type_error(format!(
                        "text Series '{}' can only be compared with == or !=. Compare numbers instead.",
                        self.name()
                    )));
                }
                pairwise(&left, &right, |a, b| op.test(a.cmp(b)))
            }
            DType::Datetime => {
                let left = match self.values()? {
                    Values::Datetime(v) => v,
                    _ => Vec::new(),
                };
                let right: Vec<Option<DateTimeNs>> = match &rhs {
                    Operand::Scalar(Scalar::Str(text)) => {
                        let ns = parse_iso_utc(text).ok_or_else(|| {
                            VtError::type_error(format!(
                                "'{text}' is not an ISO UTC datetime such as 2026-03-02T07:45:00Z. \
                                 Compare a datetime Series with an ISO string or UTC nanoseconds."
                            ))
                        })?;
                        broadcast(ns, n)
                    }
                    Operand::Scalar(Scalar::I64(ns)) => broadcast(*ns, n),
                    Operand::Series(other) if other.dtype() == DType::Datetime => {
                        match other.values()? {
                            Values::Datetime(v) => v,
                            _ => Vec::new(),
                        }
                    }
                    Operand::Scalar(s) => return Err(type_error_scalar(cmp_name(op), self, s)),
                    Operand::Series(other) => return Err(mismatch(op, self, other)),
                };
                pairwise(&left, &right, |a, b| op.test(a.cmp(b)))
            }
            DType::Float64 | DType::Int64 | DType::Boolean => {
                let left = self.f64_values()?;
                let right = match &rhs {
                    Operand::Scalar(s) => match s.as_f64() {
                        Some(x) => broadcast(x, n),
                        None => return Err(type_error_scalar(cmp_name(op), self, s)),
                    },
                    Operand::Series(other) => match other.dtype() {
                        DType::String | DType::Datetime => return Err(mismatch(op, self, other)),
                        _ => other.f64_values()?,
                    },
                };
                pairwise(&left, &right, |a, b| {
                    op.test(a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal))
                })
            }
        };
        self.like(Values::Bool(out))
    }

    // ---------------------------------------------------------------- logic

    /// `self & rhs`, `self | rhs`, `self ^ rhs` with Kleene logic; both sides must be boolean.
    pub fn logic(&self, op: LogicOp, rhs: Operand<'_>) -> VtResult<Series> {
        let left = self.bool_values()?;
        let right = match &rhs {
            Operand::Series(other) => {
                self.check_parent(other)?;
                other.bool_values()?
            }
            Operand::Scalar(Scalar::Bool(b)) => broadcast(*b, self.len()),
            Operand::Scalar(s) => {
                return Err(VtError::type_error(format!(
                    "&, | and ^ need boolean operands, got {} {:?}. Compare first, for example (x > 0) & flag.",
                    s.kind(),
                    s
                )))
            }
        };
        let out = left
            .iter()
            .zip(&right)
            .map(|(a, b)| match (op, a, b) {
                (LogicOp::And, Some(false), _) | (LogicOp::And, _, Some(false)) => Some(false),
                (LogicOp::And, Some(true), Some(true)) => Some(true),
                (LogicOp::Or, Some(true), _) | (LogicOp::Or, _, Some(true)) => Some(true),
                (LogicOp::Or, Some(false), Some(false)) => Some(false),
                (LogicOp::Xor, Some(a), Some(b)) => Some(a ^ b),
                _ => None,
            })
            .collect();
        self.like(Values::Bool(out))
    }

    /// `&`.
    pub fn and<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.logic(LogicOp::And, rhs.into())
    }

    /// `|`.
    pub fn or<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.logic(LogicOp::Or, rhs.into())
    }

    /// `^`.
    pub fn xor<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.logic(LogicOp::Xor, rhs.into())
    }

    /// `~self`.
    pub fn invert(&self) -> VtResult<Series> {
        let out = self
            .bool_values()?
            .into_iter()
            .map(|b| b.map(|b| !b))
            .collect();
        self.like(Values::Bool(out))
    }

    /// `self == rhs`.
    pub fn eq<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.compare(CmpOp::Eq, rhs.into())
    }

    /// `self != rhs`.
    pub fn ne<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.compare(CmpOp::Ne, rhs.into())
    }

    /// `self < rhs`.
    pub fn lt<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.compare(CmpOp::Lt, rhs.into())
    }

    /// `self <= rhs`.
    pub fn le<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.compare(CmpOp::Le, rhs.into())
    }

    /// `self > rhs`.
    pub fn gt<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.compare(CmpOp::Gt, rhs.into())
    }

    /// `self >= rhs`.
    pub fn ge<'a>(&self, rhs: impl Into<Operand<'a>>) -> VtResult<Series> {
        self.compare(CmpOp::Ge, rhs.into())
    }
}

fn cmp_name(op: CmpOp) -> &'static str {
    match op {
        CmpOp::Eq => "==",
        CmpOp::Ne => "!=",
        CmpOp::Lt => "<",
        CmpOp::Le => "<=",
        CmpOp::Gt => ">",
        CmpOp::Ge => ">=",
    }
}

fn mismatch(op: CmpOp, left: &Series, right: &Series) -> VtError {
    VtError::type_error(format!(
        "cannot compare {} Series '{}' {} {} Series '{}'. Compare Series of the same kind.",
        left.dtype(),
        left.name(),
        cmp_name(op),
        right.dtype(),
        right.name()
    ))
}

fn pairwise<T>(
    left: &[Option<T>],
    right: &[Option<T>],
    f: impl Fn(&T, &T) -> bool,
) -> Vec<Option<bool>> {
    left.iter()
        .zip(right)
        .map(|(a, b)| match (a, b) {
            (Some(a), Some(b)) => Some(f(a, b)),
            _ => None,
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::series::testkit::*;
    use vt_core::error::ErrorKind;

    fn close() -> Series {
        two_symbol_panel().column("close").unwrap()
    }

    fn bools(s: &Series) -> Vec<Option<bool>> {
        s.bool_values().unwrap()
    }

    #[test]
    fn arithmetic_with_series_and_scalars() {
        let c = close();
        assert_eq!(
            floats(&c.add(1.0).unwrap())[..3],
            [Some(2.0), Some(3.0), Some(4.0)]
        );
        assert_eq!(floats(&c.mul(&c).unwrap())[5], Some(900.0));
        assert_eq!(floats(&c.sub(1i64).unwrap())[3], Some(9.0));
        assert_eq!(
            floats(&c.arith(BinOp::Sub, 1.0.into(), true).unwrap())[0],
            Some(0.0)
        );
        assert_eq!(
            floats(&c.arith(BinOp::Div, 60.0.into(), true).unwrap())[5],
            Some(2.0)
        );
        assert_eq!(floats(&c.pow(2.0).unwrap())[4], Some(400.0));
    }

    #[test]
    fn division_by_zero_gives_null_not_inf_or_nan() {
        let c = close();
        let zero = c.sub(&c).unwrap();
        for result in [
            c.div(&zero).unwrap(),
            zero.div(&zero).unwrap(),
            c.floordiv(&zero).unwrap(),
            c.rem(0.0).unwrap(),
            c.div(0.0).unwrap(),
        ] {
            assert!(floats(&result).iter().all(Option::is_none));
        }
    }

    #[test]
    fn floor_division_and_modulo_follow_python() {
        let df = panel(&[("A", 1, 7.0), ("A", 2, 7.0)]);
        let c = df.column("close").unwrap();
        assert_eq!(floats(&c.floordiv(2.0).unwrap())[0], Some(3.0));
        assert_eq!(floats(&c.rem(2.0).unwrap())[0], Some(1.0));
        assert_eq!(floats(&c.rem(-2.0).unwrap())[0], Some(-1.0));
        assert_eq!(floats(&c.floordiv(-2.0).unwrap())[0], Some(-4.0));
        assert_eq!(floats(&c.neg().unwrap().rem(3.0).unwrap())[0], Some(2.0));
    }

    #[test]
    fn integer_series_stay_integer_except_for_true_division() {
        let c = close();
        let ints = c.astype(CastTo::Int).unwrap();
        assert_eq!(ints.dtype(), DType::Int64);
        assert_eq!(ints.add(1i64).unwrap().dtype(), DType::Int64);
        assert_eq!(
            ints.floordiv(3i64).unwrap().values().unwrap(),
            Values::I64(vec![Some(0), Some(0), Some(1), Some(3), Some(6), Some(10)])
        );
        assert_eq!(ints.div(2i64).unwrap().dtype(), DType::Float64);
        assert_eq!(ints.add(0.5).unwrap().dtype(), DType::Float64);
        assert_eq!(
            ints.arith(BinOp::Sub, 100i64.into(), true)
                .unwrap()
                .values()
                .unwrap(),
            Values::I64(vec![
                Some(99),
                Some(98),
                Some(97),
                Some(90),
                Some(80),
                Some(70)
            ])
        );
        assert_eq!(
            ints.floordiv(0i64).unwrap().values().unwrap(),
            Values::I64(vec![None; 6])
        );
    }

    #[test]
    fn integer_floor_division_and_modulo_with_negative_divisors() {
        let df = panel(&[("A", 1, 7.0)]);
        let seven = df.column("close").unwrap().astype(CastTo::Int).unwrap();
        let get = |s: Series| match s.values().unwrap() {
            Values::I64(v) => v[0],
            _ => None,
        };
        assert_eq!(get(seven.floordiv(2i64).unwrap()), Some(3));
        assert_eq!(get(seven.floordiv(-2i64).unwrap()), Some(-4));
        assert_eq!(get(seven.rem(-2i64).unwrap()), Some(-1));
        assert_eq!(get(seven.neg().unwrap().floordiv(2i64).unwrap()), Some(-4));
        assert_eq!(get(seven.neg().unwrap().rem(2i64).unwrap()), Some(1));
    }

    #[test]
    fn booleans_cast_to_numbers_in_arithmetic() {
        let c = close();
        let up = c.gt(2.0).unwrap();
        assert_eq!(
            floats(&up.mul(10.0).unwrap())[..4],
            [Some(0.0), Some(0.0), Some(10.0), Some(10.0)]
        );
        let sum = up.add(&up).unwrap();
        assert_eq!(sum.dtype(), DType::Float64);
        assert_eq!(floats(&sum)[2], Some(2.0));
        assert_eq!(floats(&up.sub(&up).unwrap())[2], Some(0.0));
    }

    #[test]
    fn nulls_propagate_through_arithmetic_and_comparison() {
        let c = close();
        let with_null = c.where_(&c.gt(2.0).unwrap(), None).unwrap();
        assert_eq!(floats(&with_null)[..3], [None, None, Some(3.0)]);
        assert_eq!(
            floats(&with_null.add(1.0).unwrap())[..3],
            [None, None, Some(4.0)]
        );
        assert_eq!(
            bools(&with_null.gt(1.0).unwrap())[..3],
            [None, None, Some(true)]
        );
    }

    #[test]
    fn comparison_operators() {
        let c = close();
        assert_eq!(
            bools(&c.gt(2.0).unwrap())[..4],
            [Some(false), Some(false), Some(true), Some(true)]
        );
        assert_eq!(bools(&c.le(&c).unwrap())[0], Some(true));
        assert_eq!(bools(&c.ne(3.0).unwrap())[2], Some(false));
        assert_eq!(bools(&c.eq(10i64).unwrap())[3], Some(true));
        assert_eq!(bools(&c.ge(true).unwrap())[0], Some(true));
    }

    #[test]
    fn text_series_compare_with_text_only_by_equality() {
        let df = two_symbol_panel();
        let symbol = df.column("symbol").unwrap();
        assert_eq!(
            bools(&symbol.ne("A").unwrap()),
            vec![
                Some(false),
                Some(false),
                Some(false),
                Some(true),
                Some(true),
                Some(true)
            ]
        );
        assert_eq!(bools(&symbol.eq("B").unwrap())[5], Some(true));
        assert_eq!(symbol.lt("B").unwrap_err().kind, ErrorKind::Type);
        assert_eq!(symbol.eq(1.0).unwrap_err().kind, ErrorKind::Type);
        assert_eq!(symbol.add(1.0).unwrap_err().kind, ErrorKind::Type);
        assert_eq!(
            df.column("close").unwrap().eq("A").unwrap_err().kind,
            ErrorKind::Type
        );
    }

    #[test]
    fn datetime_series_compare_with_iso_text() {
        let df = two_symbol_panel();
        let dt = df.column("datetime").unwrap();
        // the panel times are 1h, 2h, 3h after the epoch
        let after = dt.ge("1970-01-01T02:00:00Z").unwrap();
        assert_eq!(bools(&after)[..3], [Some(false), Some(true), Some(true)]);
        assert_eq!(dt.gt("not a date").unwrap_err().kind, ErrorKind::Type);
        assert_eq!(dt.add(1.0).unwrap_err().kind, ErrorKind::Type);
    }

    #[test]
    fn logic_is_kleene() {
        let c = close();
        let t = c.gt(0.0).unwrap();
        let f = c.lt(0.0).unwrap();
        let null = c
            .where_(&c.lt(0.0).unwrap(), None)
            .unwrap()
            .gt(0.0)
            .unwrap();
        assert_eq!(bools(&null)[0], None);
        assert_eq!(bools(&null.and(&f).unwrap())[0], Some(false));
        assert_eq!(bools(&null.and(&t).unwrap())[0], None);
        assert_eq!(bools(&null.or(&t).unwrap())[0], Some(true));
        assert_eq!(bools(&null.or(&f).unwrap())[0], None);
        assert_eq!(bools(&t.xor(&f).unwrap())[0], Some(true));
        assert_eq!(bools(&t.xor(&null).unwrap())[0], None);
        assert_eq!(bools(&null.invert().unwrap())[0], None);
        assert_eq!(bools(&t.invert().unwrap())[0], Some(false));
        assert_eq!(bools(&t.and(false).unwrap())[0], Some(false));
        assert_eq!(bools(&f.or(true).unwrap())[0], Some(true));
    }

    #[test]
    fn logic_on_non_boolean_is_a_type_error_with_advice() {
        let c = close();
        for result in [
            c.and(&c),
            c.or(true),
            c.invert(),
            c.gt(1.0).unwrap().and(1.0),
        ] {
            let err = result.unwrap_err();
            assert_eq!(err.kind, ErrorKind::Type);
            assert!(
                err.message.contains("Compare first") || err.message.contains("Compare"),
                "{}",
                err.message
            );
        }
    }

    #[test]
    fn different_parents_raise_alpha_error() {
        let a = close();
        let b = close();
        for result in [
            a.add(&b),
            a.gt(&b),
            a.gt(0.0).unwrap().and(&b.gt(0.0).unwrap()),
            a.where_(&b.gt(0.0).unwrap(), None),
        ] {
            let err = result.unwrap_err();
            assert_eq!(err.kind, ErrorKind::Alpha);
            assert!(err
                .message
                .contains("Series come from different DataFrames"));
        }
    }
}
