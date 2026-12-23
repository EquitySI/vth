/-! The model of the execution plan rules, line by line as in the Python code each definition names.

A quantity, a step and a price are whole numbers of the smallest unit of one case (at most 12 decimal places). A
notional is a whole number of quantity units times price units. A time is a whole number of seconds. -/
namespace Exec

inductive Side where
  | buy
  | sell
  deriving DecidableEq

inductive PriceRule where
  | market
  | limit
  | touchJoin
  | touchTake
  | touchClamped
  deriving DecidableEq

inductive OrderType where
  | market
  | limit
  deriving DecidableEq

/-- `models.py:Slice`. -/
structure Slice where
  index : Int
  due : Int
  qty : Int
  rule : PriceRule
  price : Option Int
  deriving DecidableEq

/-- `models.py:Child`. -/
structure Child where
  index : Int
  qty : Int
  price : Option Int
  type : OrderType

/-- The error codes of Spec 35 section 13 that the rules name; `other` is any other `EXEC_*` code. -/
inductive Code where
  | param
  | plugin
  | sliceTooSmall
  | other
  deriving DecidableEq

/-! ## The child of a slice -/

/-- What `_check_child` reads besides the child: the parent's side and limit, the plan, the next unsent index. -/
structure Desk where
  side : Side
  limit : Option Int
  slices : List Slice
  next : Nat

structure ChildCase where
  desk : Desk
  child : Child

/-- `sent` when `_check_child` returns, else the `reason` of its `EXEC_PLUGIN`. -/
inductive Sent where
  | sent
  | extraSlice
  | planDeviation
  | priceRule
  deriving DecidableEq

/-- `runtime.py:_check_child`, the last test: worse than the parent limit. -/
def worse (side : Side) (limit : Option Int) (price : Int) : Bool :=
  match limit with
  | none => false
  | some l => match side with
    | .buy => decide (price > l)
    | .sell => decide (price < l)

/-- `runtime.py:_check_child`. -/
def checkChild (d : Desk) (child : Child) : Sent :=
  match d.slices[d.next]? with
  | none => .extraSlice
  | some s =>
    if child.index ≠ d.next ∨ child.qty ≠ s.qty then .planDeviation
    else if decide (child.type = .market) ≠ decide (s.rule = .market) then .priceRule
    else if s.rule = .market ∧ child.price.isSome then .priceRule
    else match child.price with
      | none => .sent
      | some p =>
        if s.price.isSome ∧ s.price ≠ some p then .priceRule
        else if worse d.side d.limit p then .priceRule
        else .sent

/-! ## The plan of a parent -/

/-- Why a plan or a parent is refused: the field the error names. -/
inductive Why where
  | noSlice
  | total
  | index
  | due
  | sliceQty
  | stepSize
  | qty
  | tickSize
  | limitPrice
  | interval
  deriving DecidableEq

/-- `plan.py:validate_plan`, the loop over the slices. -/
def checkSlices (start stop : Int) : Int → List Slice → Option Why
  | _, [] => none
  | expected, s :: rest =>
    if s.index ≠ expected then some .index
    else if ¬(start ≤ s.due ∧ s.due < stop) then some .due
    else if s.qty ≤ 0 then some .sliceQty
    else checkSlices start stop (expected + 1) rest

/-- `plan.py:validate_plan`: `none` when it returns, else what it refuses. -/
def validatePlan (qty start stop : Int) (slices : List Slice) : Option Why :=
  if slices = [] then some .noSlice
  else if (slices.map (·.qty)).sum ≠ qty then some .total
  else checkSlices start stop 0 slices

structure PlanCase where
  step : Int
  qty : Int
  start : Int
  stop : Int
  slices : List Slice

inductive Planned where
  | accepted
  | refused (code : Code) (why : Why)
  deriving DecidableEq

/-- `runtime.py:run` up to the plan row, for an installed algorithm whose `validate` accepts every parent.
`plugins.py:check_external_plan` turns the refusal of `validate_plan` into `EXEC_PLUGIN`.

The known bug of #1140 is in here: nothing looks at `c.step`. -/
def runPlan (c : PlanCase) : Planned :=
  match validatePlan c.qty c.start c.stop c.slices with
  | none => .accepted
  | some why => .refused .plugin why

/-! ## The largest workable number of slices -/

/-- `plan.py:floor_to_step` of `qty / n`. -/
def floorToStep (qty n step : Int) : Int := qty / (n * step) * step

structure WorkCase where
  qty : Int
  step : Int
  minQty : Int
  minNotional : Int
  price : Option Int
  n : Int

/-- `plan.py:largest_workable_n`: the upper bound of the walk. -/
def bound (c : WorkCase) : Int :=
  let limit := if c.minQty > 0 then min c.n (c.qty / c.minQty) else c.n
  let limit := match c.price with
    | none => limit
    | some p => if c.minNotional > 0 ∧ p > 0 then min limit (c.qty * p / c.minNotional) else limit
  max 0 limit

/-- `plan.py:largest_workable_n`: the test of one candidate. The known bug of #1140 is in here: a slice of 0 passes when
`min_qty` is 0. -/
def clears (c : WorkCase) (candidate : Int) : Bool :=
  let slice := floorToStep c.qty candidate c.step
  decide (c.minQty ≤ slice) && match c.price with
    | none => true
    | some p => decide (c.minNotional ≤ 0) || decide (c.minNotional ≤ slice * p)

/-- `plan.py:largest_workable_n`: the walk down. The known bug of #1140 is in here: after the last step the candidate is
returned unchecked. -/
def walk (c : WorkCase) : Nat → Int → Int
  | 0, candidate => candidate
  | steps + 1, candidate =>
    if candidate ≤ 0 then 0
    else if clears c candidate then candidate
    else walk c steps (candidate - 1)

/-- `plan.py:largest_workable_n`. -/
def largestWorkableN (c : WorkCase) : Int := walk c 1024 (bound c)

/-! ## The plan of `twap` -/

structure TwapCase where
  qty : Int
  step : Int
  minQty : Int
  minNotional : Int
  tick : Int
  limit : Option Int
  start : Int
  stop : Int
  interval : Int

inductive TwapPlan where
  | planned (slices : List Slice)
  | refused (why : Why)
  | tooSmall (maxN : Int)
  deriving DecidableEq

/-- `algos/common.py:check_parent`, for a parent of the instrument itself. -/
def checkParent (qty step tick : Int) (limit : Option Int) : Option Why :=
  if step ≤ 0 then some .stepSize
  else if qty % step ≠ 0 then some .qty
  else match limit with
    | none => none
    | some l =>
      if tick ≤ 0 then some .tickSize
      else if l % tick ≠ 0 then some .limitPrice
      else none

/-- `algos/common.py:standard_slices`, the loop: `left` slices still to come, `allocated` given to those before. -/
def sliceUp (c : TwapCase) (each : Int) : Nat → Int → Int → List Slice
  | 0, _, _ => []
  | left + 1, index, allocated =>
    let qty := if left = 0 then c.qty - allocated else each
    ⟨index, c.start + c.interval * index, qty, if c.limit.isSome then .limit else .market, c.limit⟩
      :: sliceUp c each left (index + 1) (allocated + qty)

/-- `algos/twap.py`: `validate`, then `plan`, then the `validate_plan` of `runtime.py:run`. -/
def twap (c : TwapCase) : TwapPlan :=
  match checkParent c.qty c.step c.tick c.limit with
  | some why => .refused why
  | none =>
    let n := (c.stop - c.start) / c.interval
    if n < 1 then .refused .interval
    else
      let each := floorToStep c.qty n c.step
      if each < c.minQty ∨ each ≤ 0 then
        .tooSmall (largestWorkableN ⟨c.qty, c.step, c.minQty, c.minNotional, c.limit, n⟩)
      else
        let slices := sliceUp c each n.toNat 0 0
        match validatePlan c.qty c.start c.stop slices with
        | none => .planned slices
        | some why => .refused why

/-! ## The two judges of the package check -/

/-- What one call of `validate` or `plan` did: it returned, refused with an `EXEC_*` code, or raised anything else (or
answered with something that is not a tuple of `Slice`). -/
inductive Reply where
  | returned
  | refused (code : Code)
  | raised
  deriving DecidableEq

/-- One parent and what a package answered. `slices` counts only when both calls returned. -/
structure PackagePlan where
  parent : PlanCase
  validate : Reply
  plan : Reply

/-- `extensions/logic/execution.py:judge_plan`: whether the package kept the rule. -/
def judgePlan (c : PackagePlan) : Bool :=
  if c.parent.qty % c.parent.step ≠ 0 then decide (c.validate = .refused .param)
  else match c.validate with
    | .raised => false
    | .refused _ => true
    | .returned => match c.plan with
      | .raised => false
      | .refused _ => true
      | .returned => (validatePlan c.parent.qty c.parent.start c.parent.stop c.parent.slices).isNone

/-- What `decide` did: one of the four decisions, or something else (another value, or an exception). -/
inductive Decided where
  | send (child : Child)
  | wait (until_ : Int)
  | finish
  | refuse
  | nothing

structure PackageDecision where
  desk : Desk
  at_ : Int
  decided : Decided

/-- `extensions/logic/execution.py:judge_decision`: whether the package kept the rule. -/
def judgeDecision (c : PackageDecision) : Bool :=
  match c.decided with
  | .nothing => false
  | .wait u => !decide (u ≤ c.at_)
  | .finish => true
  | .refuse => true
  | .send child => decide (checkChild c.desk child = .sent)

end Exec
