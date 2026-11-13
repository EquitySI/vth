//! Element-wise methods of `Series` (Spec 04, section 6.2): math, rounding, casts, null handling,
//! `where` / `mask` and `isin`.
//!
//! They work row by row, so no grouping is involved. Missing values follow Spec 04, section 4:
//! null in, null out; `NaN` and infinity never survive (`Series::from_f64`).

use polars::prelude::DataType;
use vt_core::error::{VtError, VtResult};
use vt_core::panel::format_ns;

use crate::series::{DType, Series, Values};
use crate::series_ops::{broadcast, CastTo, Operand, Scalar};

impl Series {
    fn map_float(&self, f: impl Fn(f64) -> f64) -> VtResult<Series> {
        let out = self.f64_values()?.into_iter().map(|x| x.map(&f)).collect();
        self.like(Values::F64(out))
    }

    /// Sign: `-1.0`, `0.0` or `1.0`.
    pub fn sign(&self) -> VtResult<Series> {
        self.map_float(|x| {
            if x > 0.0 {
                1.0
            } else if x < 0.0 {
                -1.0
            } else {
                0.0
            }
        })
    }

    /// Square root; negative values give null.
    pub fn sqrt(&self) -> VtResult<Series> {
        self.map_float(f64::sqrt)
    }

    /// `e` to the power of each value.
    pub fn exp(&self) -> VtResult<Series> {
        self.map_float(libm::exp)
    }

    /// Natural logarithm; non-positive values give null.
    pub fn log(&self) -> VtResult<Series> {
        self.map_float(|x| if x > 0.0 { libm::log(x) } else { f64::NAN })
    }

    /// `ln(1 + x)`; values `<= -1` give null.
    pub fn log1p(&self) -> VtResult<Series> {
        self.map_float(|x| if x > -1.0 { libm::log1p(x) } else { f64::NAN })
    }

    /// Rounds to `decimals` places, ties to the even neighbour (pandas behaviour).
    pub fn round(&self, decimals: i32) -> VtResult<Series> {
        let scale = libm::pow(10.0, f64::from(decimals));
        self.map_float(|x| {
            let scaled = x * scale;
            if scaled.is_finite() {
                scaled.round_ties_even() / scale
            } else {
                x
            }
        })
    }

    /// Clamps to `[lower, upper]`; either bound may be `None`. The result is a float Series.
    pub fn clip(&self, lower: Option<f64>, upper: Option<f64>) -> VtResult<Series> {
        if let (Some(lo), Some(hi)) = (lower, upper) {
            if lo > hi {
                return Err(VtError::config(format!(
                    "clip needs lower <= upper, got lower={lo} and upper={hi}. Swap the bounds."
                )));
            }
        }
        self.map_float(|x| {
            let x = lower.map_or(x, |lo| x.max(lo));
            upper.map_or(x, |hi| x.min(hi))
        })
    }

    /// Casts to `float`, `int`, `bool` or `str`.
    pub fn astype(&self, to: CastTo) -> VtResult<Series> {
        let values = self.values()?;
        let bad = |what: &str| {
            VtError::type_error(format!(
                "cannot convert {} Series '{}' to {what}. Use a numeric column or compare first.",
                self.dtype(),
                self.name()
            ))
        };
        match to {
            CastTo::Float => match values {
                Values::Str(v) => {
                    let mut out = Vec::with_capacity(v.len());
                    for item in v {
                        out.push(match item {
                            None => None,
                            Some(text) => Some(text.trim().parse::<f64>().map_err(|_| {
                                VtError::data(format!(
                                    "cannot convert '{text}' to float. Clean the column first."
                                ))
                            })?),
                        });
                    }
                    self.like(Values::F64(out))
                }
                Values::Datetime(_) => Err(bad("float")),
                _ => self.like(Values::F64(self.f64_values()?)),
            },
            CastTo::Int => match values {
                Values::I64(v) => self.like(Values::I64(v)),
                Values::Str(_) | Values::Datetime(_) => Err(bad("int")),
                _ => {
                    let out = self
                        .f64_values()?
                        .into_iter()
                        .map(|x| {
                            x.map(f64::trunc)
                                .filter(|t| t.abs() < 9.2e18)
                                .map(|t| t as i64)
                        })
                        .collect();
                    self.like(Values::I64(out))
                }
            },
            CastTo::Bool => match values {
                Values::Bool(v) => self.like(Values::Bool(v)),
                Values::Str(_) | Values::Datetime(_) => Err(bad("bool")),
                _ => self.like(Values::Bool(
                    self.f64_values()?
                        .into_iter()
                        .map(|x| x.map(|f| f != 0.0))
                        .collect(),
                )),
            },
            CastTo::Str => {
                let out = match values {
                    Values::F64(v) => v.into_iter().map(|x| x.map(|f| f.to_string())).collect(),
                    Values::I64(v) => v.into_iter().map(|x| x.map(|i| i.to_string())).collect(),
                    Values::Bool(v) => v.into_iter().map(|x| x.map(|b| b.to_string())).collect(),
                    Values::Str(v) => v,
                    Values::Datetime(v) => v.into_iter().map(|x| x.map(format_ns)).collect(),
                };
                self.like(Values::Str(out))
            }
        }
    }

    /// True where the value is null.
    pub fn isna(&self) -> VtResult<Series> {
        let out = null_flags(&self.values()?).into_iter().map(Some).collect();
        self.like(Values::Bool(out))
    }

    /// True where the value is not null.
    pub fn notna(&self) -> VtResult<Series> {
        let out = null_flags(&self.values()?)
            .into_iter()
            .map(|b| Some(!b))
            .collect();
        self.like(Values::Bool(out))
    }

    /// Replaces nulls with a constant. (Use `ffill()` for forward filling.)
    pub fn fillna(&self, value: &Scalar) -> VtResult<Series> {
        let mismatch = || {
            VtError::type_error(format!(
                "fillna({value:?}) does not fit a {} Series '{}'. Fill with a value of the same kind.",
                self.dtype(),
                self.name()
            ))
        };
        match (self.values()?, value) {
            (Values::F64(v), s) => {
                let fill = s.as_f64().ok_or_else(mismatch)?;
                self.like(Values::F64(
                    v.into_iter().map(|x| x.or(Some(fill))).collect(),
                ))
            }
            (Values::I64(v), Scalar::I64(fill)) => self.like(Values::I64(
                v.into_iter().map(|x| x.or(Some(*fill))).collect(),
            )),
            (Values::Bool(v), Scalar::Bool(fill)) => self.like(Values::Bool(
                v.into_iter().map(|x| x.or(Some(*fill))).collect(),
            )),
            (Values::Str(v), Scalar::Str(fill)) => self.like(Values::Str(
                v.into_iter()
                    .map(|x| x.or_else(|| Some(fill.clone())))
                    .collect(),
            )),
            _ => Err(mismatch()),
        }
    }

    /// Keeps the value where `cond` is true, else `other` (null when `None`). A null `cond`
    /// counts as false.
    pub fn where_<'a>(&self, cond: &Series, other: Option<Operand<'a>>) -> VtResult<Series> {
        self.select(cond, other, false)
    }

    /// Opposite of [`Series::where_`]: replaces the value where `cond` is true. A null `cond`
    /// keeps the value.
    pub fn mask<'a>(&self, cond: &Series, other: Option<Operand<'a>>) -> VtResult<Series> {
        self.select(cond, other, true)
    }

    fn select(
        &self,
        cond: &Series,
        other: Option<Operand<'_>>,
        replace_when_true: bool,
    ) -> VtResult<Series> {
        self.check_parent(cond)?;
        let flags = cond.bool_values()?;
        let replace: Vec<bool> = flags
            .iter()
            .map(|c| {
                if replace_when_true {
                    *c == Some(true)
                } else {
                    *c != Some(true)
                }
            })
            .collect();
        let n = self.len();
        let Some(other) = other else {
            return self.like(blank(self.values()?, &replace));
        };
        if let Operand::Series(o) = &other {
            self.check_parent(o)?;
        }
        let mismatch = || {
            VtError::type_error(format!(
                "where/mask cannot combine a {} Series '{}' with {}. Use an `other` of the same kind.",
                self.dtype(),
                self.name(),
                match &other {
                    Operand::Series(o) => format!("a {} Series", o.dtype()),
                    Operand::Scalar(s) => format!("a {} value", s.kind()),
                }
            ))
        };
        let other_values: Values = match &other {
            Operand::Series(o) => o.values()?,
            Operand::Scalar(Scalar::F64(x)) => Values::F64(broadcast(*x, n)),
            Operand::Scalar(Scalar::I64(x)) => Values::I64(broadcast(*x, n)),
            Operand::Scalar(Scalar::Bool(x)) => Values::Bool(broadcast(*x, n)),
            Operand::Scalar(Scalar::Str(x)) => Values::Str(broadcast(x.clone(), n)),
        };
        match (self.values()?, other_values) {
            (Values::Bool(a), Values::Bool(b)) => self.like(Values::Bool(pick(a, b, &replace))),
            (Values::Str(a), Values::Str(b)) => self.like(Values::Str(pick(a, b, &replace))),
            (Values::Datetime(a), Values::Datetime(b)) => {
                self.like(Values::Datetime(pick(a, b, &replace)))
            }
            (Values::I64(a), Values::I64(b)) => self.like(Values::I64(pick(a, b, &replace))),
            (
                Values::F64(_) | Values::I64(_) | Values::Bool(_),
                Values::F64(_) | Values::I64(_) | Values::Bool(_),
            ) if self.dtype() != DType::Boolean || other_is_numeric(&other) => {
                let a = self.f64_values()?;
                let b = match &other {
                    Operand::Series(o) => o.f64_values()?,
                    Operand::Scalar(s) => broadcast(s.as_f64().ok_or_else(mismatch)?, n),
                };
                self.like(Values::F64(pick(a, b, &replace)))
            }
            _ => Err(mismatch()),
        }
    }

    /// True where the value equals one of `values`. Nulls give false. Text compares with text,
    /// numbers with numbers; other pairs never match.
    pub fn isin(&self, values: &[Scalar]) -> VtResult<Series> {
        let out: Vec<Option<bool>> = match self.values()? {
            Values::Str(v) => v
                .iter()
                .map(|x| {
                    Some(x.as_ref().is_some_and(|t| {
                        values.iter().any(|s| matches!(s, Scalar::Str(u) if u == t))
                    }))
                })
                .collect(),
            Values::Datetime(_) => {
                return Err(VtError::type_error(
                    "isin() does not support datetime Series. Compare with >= and <= instead.",
                ))
            }
            _ => {
                let wanted: Vec<f64> = values.iter().filter_map(Scalar::as_f64).collect();
                self.f64_values()?
                    .iter()
                    .map(|x| Some(x.is_some_and(|v| wanted.contains(&v))))
                    .collect()
            }
        };
        self.like(Values::Bool(out))
    }

    /// True when the Series is a datetime or text Series (not numeric).
    pub fn is_numeric_like(&self) -> bool {
        matches!(
            self.polars().dtype(),
            DataType::Float64 | DataType::Int64 | DataType::Boolean
        )
    }
}

fn other_is_numeric(other: &Operand<'_>) -> bool {
    match other {
        Operand::Series(o) => matches!(o.dtype(), DType::Float64 | DType::Int64),
        Operand::Scalar(s) => matches!(s, Scalar::F64(_) | Scalar::I64(_)),
    }
}

fn null_flags(values: &Values) -> Vec<bool> {
    match values {
        Values::F64(v) => v.iter().map(Option::is_none).collect(),
        Values::I64(v) => v.iter().map(Option::is_none).collect(),
        Values::Bool(v) => v.iter().map(Option::is_none).collect(),
        Values::Str(v) => v.iter().map(Option::is_none).collect(),
        Values::Datetime(v) => v.iter().map(Option::is_none).collect(),
    }
}

fn pick<T>(a: Vec<Option<T>>, b: Vec<Option<T>>, replace: &[bool]) -> Vec<Option<T>> {
    a.into_iter()
        .zip(b)
        .zip(replace)
        .map(|((a, b), r)| if *r { b } else { a })
        .collect()
}

fn blank(values: Values, replace: &[bool]) -> Values {
    fn go<T>(v: Vec<Option<T>>, replace: &[bool]) -> Vec<Option<T>> {
        v.into_iter()
            .zip(replace)
            .map(|(x, r)| if *r { None } else { x })
            .collect()
    }
    match values {
        Values::F64(v) => Values::F64(go(v, replace)),
        Values::I64(v) => Values::I64(go(v, replace)),
        Values::Bool(v) => Values::Bool(go(v, replace)),
        Values::Str(v) => Values::Str(go(v, replace)),
        Values::Datetime(v) => Values::Datetime(go(v, replace)),
    }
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
    fn elementwise_math() {
        let df = panel(&[("A", 1, 4.0), ("A", 2, 0.5), ("A", 3, 1.0)]);
        let c = df.column("close").unwrap();
        assert_eq!(floats(&c.sqrt().unwrap())[0], Some(2.0));
        assert_eq!(floats(&c.log().unwrap())[2], Some(0.0));
        assert!((floats(&c.exp().unwrap())[2].unwrap() - std::f64::consts::E).abs() < 1e-15);
        assert!((floats(&c.log1p().unwrap())[1].unwrap() - 0.5f64.ln_1p()).abs() < 1e-15);
        assert_eq!(
            floats(&c.sub(5.0).unwrap().sign().unwrap()),
            vec![Some(-1.0), Some(-1.0), Some(-1.0)]
        );
        assert_eq!(floats(&c.sub(4.0).unwrap().sign().unwrap())[0], Some(0.0));
        assert_eq!(floats(&c.sub(5.0).unwrap().abs().unwrap())[0], Some(1.0));
        assert_eq!(floats(&c.neg().unwrap())[0], Some(-4.0));
    }

    #[test]
    fn log_and_sqrt_of_invalid_values_are_null() {
        let df = panel(&[("A", 1, 4.0), ("A", 2, 1.0)]);
        let c = df.column("close").unwrap().sub(4.0).unwrap(); // 0, -3
        assert_eq!(floats(&c.log().unwrap()), vec![None, None]);
        assert_eq!(floats(&c.sqrt().unwrap()), vec![Some(0.0), None]);
        assert_eq!(
            floats(&c.sub(1.0).unwrap().log1p().unwrap()),
            vec![None, None]
        );
    }

    #[test]
    fn round_uses_ties_to_even() {
        let df = panel(&[
            ("A", 1, 0.5),
            ("A", 2, 1.5),
            ("A", 3, 2.5),
            ("A", 4, 1234.5678),
        ]);
        let c = df.column("close").unwrap();
        assert_eq!(
            floats(&c.round(0).unwrap()),
            vec![Some(0.0), Some(2.0), Some(2.0), Some(1235.0)]
        );
        assert_eq!(floats(&c.round(2).unwrap())[3], Some(1234.57));
        assert_eq!(floats(&c.round(-2).unwrap())[3], Some(1200.0));
    }

    #[test]
    fn clip_bounds() {
        let c = close();
        assert_eq!(
            floats(&c.clip(Some(2.0), Some(10.0)).unwrap()),
            vec![
                Some(2.0),
                Some(2.0),
                Some(3.0),
                Some(10.0),
                Some(10.0),
                Some(10.0)
            ]
        );
        assert_eq!(floats(&c.clip(None, Some(2.0)).unwrap())[5], Some(2.0));
        assert_eq!(floats(&c.clip(Some(5.0), None).unwrap())[0], Some(5.0));
        assert_eq!(
            c.clip(Some(3.0), Some(1.0)).unwrap_err().kind,
            ErrorKind::Config
        );
    }

    #[test]
    fn astype_between_kinds() {
        let c = close();
        assert_eq!(
            c.astype(CastTo::Bool).unwrap().bool_values().unwrap()[0],
            Some(true)
        );
        let s = c.astype(CastTo::Str).unwrap();
        assert_eq!(
            s.values().unwrap(),
            Values::Str(
                ["1", "2", "3", "10", "20", "30"]
                    .map(|t| Some(t.to_owned()))
                    .to_vec()
            )
        );
        assert_eq!(
            s.astype(CastTo::Float).unwrap().f64_values().unwrap()[3],
            Some(10.0)
        );
        let neg = c.mul(-1.5).unwrap().astype(CastTo::Int).unwrap();
        assert_eq!(
            neg.values().unwrap(),
            Values::I64(vec![
                Some(-1),
                Some(-3),
                Some(-4),
                Some(-15),
                Some(-30),
                Some(-45)
            ])
        );
        let bad = two_symbol_panel()
            .column("symbol")
            .unwrap()
            .astype(CastTo::Float)
            .unwrap_err();
        assert_eq!(bad.kind, ErrorKind::Data);
        assert_eq!(
            two_symbol_panel()
                .column("datetime")
                .unwrap()
                .astype(CastTo::Int)
                .unwrap_err()
                .kind,
            ErrorKind::Type
        );
        assert_eq!(
            two_symbol_panel()
                .column("datetime")
                .unwrap()
                .astype(CastTo::Str)
                .unwrap()
                .values()
                .unwrap(),
            Values::Str(vec![
                Some("1970-01-01T01:00:00Z".into()),
                Some("1970-01-01T02:00:00Z".into()),
                Some("1970-01-01T03:00:00Z".into()),
                Some("1970-01-01T01:00:00Z".into()),
                Some("1970-01-01T02:00:00Z".into()),
                Some("1970-01-01T03:00:00Z".into())
            ])
        );
    }

    #[test]
    fn null_tests_and_fillna() {
        let c = close();
        let holes = c.where_(&c.gt(2.0).unwrap(), None).unwrap();
        assert_eq!(
            bools(&holes.isna().unwrap())[..3],
            [Some(true), Some(true), Some(false)]
        );
        assert_eq!(
            bools(&holes.notna().unwrap())[..3],
            [Some(false), Some(false), Some(true)]
        );
        assert_eq!(
            floats(&holes.fillna(&Scalar::F64(0.0)).unwrap())[..3],
            [Some(0.0), Some(0.0), Some(3.0)]
        );
        assert_eq!(
            floats(&holes.fillna(&Scalar::I64(7)).unwrap())[0],
            Some(7.0)
        );
        assert_eq!(
            holes.fillna(&Scalar::Str("x".into())).unwrap_err().kind,
            ErrorKind::Type
        );
        let flags = holes.gt(0.0).unwrap();
        assert_eq!(
            bools(&flags.fillna(&Scalar::Bool(false)).unwrap())[..3],
            [Some(false), Some(false), Some(true)]
        );
    }

    #[test]
    fn where_and_mask_are_opposites() {
        let c = close();
        let cond = c.gt(2.0).unwrap();
        assert_eq!(
            floats(&c.where_(&cond, None).unwrap())[..4],
            [None, None, Some(3.0), Some(10.0)]
        );
        assert_eq!(
            floats(&c.where_(&cond, Some(0.0.into())).unwrap())[..4],
            [Some(0.0), Some(0.0), Some(3.0), Some(10.0)]
        );
        assert_eq!(
            floats(&c.mask(&cond, None).unwrap())[..4],
            [Some(1.0), Some(2.0), None, None]
        );
        assert_eq!(
            floats(&c.mask(&cond, Some((&c.neg().unwrap()).into())).unwrap())[2],
            Some(-3.0)
        );
        // null conditions: where treats them as false, mask keeps the value
        let nullcond = c.where_(&cond, None).unwrap().gt(0.0).unwrap();
        assert_eq!(
            floats(&c.where_(&nullcond, Some(0.0.into())).unwrap())[0],
            Some(0.0)
        );
        assert_eq!(
            floats(&c.mask(&nullcond, Some(0.0.into())).unwrap())[0],
            Some(1.0)
        );
    }

    #[test]
    fn where_keeps_boolean_and_text_dtypes() {
        let df = two_symbol_panel();
        let c = df.column("close").unwrap();
        let cond = c.gt(2.0).unwrap();
        assert_eq!(cond.where_(&cond, None).unwrap().dtype(), DType::Boolean);
        assert_eq!(
            cond.where_(&cond, Some(false.into())).unwrap().dtype(),
            DType::Boolean
        );
        let sym = df.column("symbol").unwrap();
        assert_eq!(
            sym.where_(&cond, Some("Z".into())).unwrap().dtype(),
            DType::String
        );
        assert_eq!(
            sym.where_(&cond, Some(1.0.into())).unwrap_err().kind,
            ErrorKind::Type
        );
    }

    #[test]
    fn isin_for_symbols_and_numbers() {
        let df = two_symbol_panel();
        let sym = df.column("symbol").unwrap();
        let hits = sym.isin(&[Scalar::Str("B".into())]).unwrap();
        assert_eq!(
            bools(&hits),
            vec![
                Some(false),
                Some(false),
                Some(false),
                Some(true),
                Some(true),
                Some(true)
            ]
        );
        let c = df.column("close").unwrap();
        let hits = c.isin(&[Scalar::F64(2.0), Scalar::I64(30)]).unwrap();
        assert_eq!(bools(&hits)[..2], [Some(false), Some(true)]);
        assert_eq!(bools(&hits)[5], Some(true));
        assert_eq!(
            bools(&sym.isin(&[Scalar::F64(1.0)]).unwrap())[0],
            Some(false)
        );
    }

    #[test]
    fn two_symbol_isolation_for_elementwise_ops() {
        // element-wise ops are row-by-row, so symbol B must not change the result for A
        let both = two_symbol_panel()
            .column("close")
            .unwrap()
            .mul(2.0)
            .unwrap();
        let only_a = panel(&[("A", 1, 1.0), ("A", 2, 2.0), ("A", 3, 3.0)])
            .column("close")
            .unwrap()
            .mul(2.0)
            .unwrap();
        assert_eq!(floats(&both)[..3], floats(&only_a)[..]);
    }
}
