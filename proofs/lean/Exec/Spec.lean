import Logic.Rule
import Exec.Model
/-! What the execution plans promise: Spec 43 section 3, and Spec 35 sections 4, 7 and 8. Statements only.

A statement names the input and the answer, never a helper of the model: a mistake there would change the promise together
with the model, and nothing would notice. The definitions below are the words of the rules, written on their own. -/
namespace Exec

/-! ## Words of the rules -/

/-- A quantity on the step: a whole number of steps. -/
def OnStep (qty step : Int) : Prop := ∃ lots : Int, qty = lots * step

/-- A plan that describes its parent: it sums to `qty` exactly, is indexed 0..n−1, falls due in [start, stop), and has every
slice above 0. -/
def Describes (slices : List Slice) (qty start stop : Int) : Prop :=
  slices ≠ [] ∧ (slices.map (·.qty)).sum = qty ∧
  ∀ (i : Nat) (s : Slice), slices[i]? = some s → s.index = i ∧ start ≤ s.due ∧ s.due < stop ∧ 0 < s.qty

/-- The child is the plan's next unsent slice: index, quantity, price rule and planned price; and a limit price is never
worse than the parent limit. -/
def NextSlice (d : Desk) (child : Child) : Prop :=
  ∃ s : Slice, d.slices[d.next]? = some s ∧ child.index = d.next ∧ child.qty = s.qty ∧
    (s.rule = .market → child.type = .market ∧ child.price = none) ∧
    (s.rule ≠ .market → child.type = .limit ∧ ∃ p : Int, child.price = some p ∧
      (∀ planned : Int, s.price = some planned → p = planned) ∧
      (∀ limit : Int, d.limit = some limit → (d.side = .buy → p ≤ limit) ∧ (d.side = .sell → limit ≤ p)))

/-- `m` slices work: some positive whole number of steps fits `m` times into the parent and clears both minimums. -/
def Works (c : WorkCase) (m : Int) : Prop :=
  0 < m ∧ ∃ lots : Int, 0 < lots ∧ lots * c.step * m ≤ c.qty ∧ c.minQty ≤ lots * c.step ∧
    ∀ p : Int, c.price = some p → c.minNotional ≤ lots * c.step * p

/-- `w` is the largest number of slices up to `n` that works, and 0 when none does. -/
def Largest (c : WorkCase) (w : Int) : Prop :=
  0 ≤ w ∧ w ≤ c.n ∧ (w = 0 ∨ Works c w) ∧ ∀ m : Int, m ≤ c.n → Works c m → m ≤ w

/-- An order the venue could have: positive quantity, step and price, no negative minimum or count. -/
def Sound (c : WorkCase) : Prop :=
  0 < c.qty ∧ 0 < c.step ∧ 0 ≤ c.minQty ∧ 0 ≤ c.minNotional ∧ 0 ≤ c.n ∧ ∀ p : Int, c.price = some p → 0 < p

/-- The walk down takes at most 1,024 steps: no count more than 1,024 above the answer passes the two divisions (quantity by
minimum quantity, notional by minimum notional) that the walk starts from. -/
def ShortWalk (c : WorkCase) : Prop :=
  ∀ w m : Int, Largest c w → m ≤ c.n → m * c.minQty ≤ c.qty →
    (∀ p : Int, c.price = some p → m * c.minNotional ≤ c.qty * p) → m ≤ w + 1024

/-! ## The rules -/

/-- EXE-R3: a child is sent when it is the plan's next unsent slice and no worse than the parent limit, and never else. A child
is what `models.py:Child` lets exist: a price exactly when it is a LIMIT. -/
def EXE_R3 : Rule ChildCase where
  applies c := c.child.type = .market ↔ c.child.price = none
  holds c := checkChild c.desk c.child = .sent ↔ NextSlice c.desk c.child

/-- EXE-R4: a parent off the step is refused with `EXEC_PARAM`, whatever the algorithm; an accepted plan describes its parent. -/
def EXE_R4 : Rule PlanCase where
  applies c := 0 < c.step ∧ 0 < c.qty
  holds c :=
    (¬OnStep c.qty c.step → ∃ why, runPlan c = .refused .param why) ∧
    (OnStep c.qty c.step → (runPlan c = .accepted ↔ Describes c.slices c.qty c.start c.stop))

/-- EXE-R5: the answer is the largest workable number of slices. -/
def EXE_R5 : Rule WorkCase where
  applies c := Sound c
  holds c := Largest c (largestWorkableN c)

/-- EXE-R6: EXE-R4 for every parent that `standard_slices` slices, and each slice is the largest whole number of steps that fits `n` times,
with the remainder on the last. The last part is what it must do: it plans whenever such a slice clears the minimum. -/
def EXE_R6 : Rule TwapCase where
  applies c := 0 < c.step ∧ 0 < c.qty ∧ 0 < c.interval ∧ c.start < c.stop
  holds c :=
    (¬OnStep c.qty c.step → ∃ why, twap c = .refused why) ∧
    (∀ slices, twap c = .planned slices → Describes slices c.qty c.start c.stop ∧
      ∃ n each : Int, slices.length = n ∧ n * c.interval ≤ c.stop - c.start ∧ c.stop - c.start < (n + 1) * c.interval ∧
        OnStep each c.step ∧ each * n ≤ c.qty ∧ c.qty < (each + c.step) * n ∧
        ∀ (i : Nat) (s : Slice), slices[i]? = some s → s.due = c.start + c.interval * i ∧
          s.qty = if (i : Int) + 1 = n then c.qty - each * (n - 1) else each) ∧
    (∀ n lots : Int, OnStep c.qty c.step →
      (∀ l : Int, c.limit = some l → 0 < c.tick ∧ OnStep l c.tick) →
      1 ≤ n → n * c.interval ≤ c.stop - c.start → c.stop - c.start < (n + 1) * c.interval →
      0 < lots → lots * c.step * n ≤ c.qty → c.minQty ≤ lots * c.step → ∃ slices, twap c = .planned slices)

/-- EXE-R7: EXE-R5 when the walk down from the bound takes at most 1,024 steps. -/
def EXE_R7 : Rule WorkCase where
  applies c := Sound c ∧ ShortWalk c
  holds c := Largest c (largestWorkableN c)

/-- EXE-R8: EXE-R7 when `min_qty` is above 0. -/
def EXE_R8 : Rule WorkCase where
  applies c := Sound c ∧ ShortWalk c ∧ 0 < c.minQty
  holds c := Largest c (largestWorkableN c)

/-- PKG-EXE-R2: the check passes a package's answer exactly when `validate` refuses a parent off the step with `EXEC_PARAM`,
neither call raises anything but an `EXEC_*` error, and a plan that is returned describes its parent. -/
def PKG_EXE_R2 : Rule PackagePlan where
  applies c := 0 < c.parent.step
  holds c := judgePlan c = true ↔
    (¬OnStep c.parent.qty c.parent.step → c.validate = .refused .param) ∧
    (OnStep c.parent.qty c.parent.step → c.validate ≠ .raised ∧ (c.validate = .returned → c.plan ≠ .raised ∧
      (c.plan = .returned → Describes c.parent.slices c.parent.qty c.parent.start c.parent.stop)))

/-- PKG-EXE-R3: the check passes a decision exactly when it is one of the four, a `Wait` is after the snapshot, and a `Send`
is the plan's next unsent slice. -/
def PKG_EXE_R3 : Rule PackageDecision where
  applies c := ∀ child, c.decided = .send child → (child.type = .market ↔ child.price = none)
  holds c := judgeDecision c = true ↔
    match c.decided with
    | .nothing => False
    | .finish => True
    | .refuse => True
    | .wait u => c.at_ < u
    | .send child => NextSlice c.desk child

end Exec
