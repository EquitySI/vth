import Logic.Rule
import Profile.Model
/-! What the hard rules and the due amounts of an execution profile promise: Spec 43 section 3.22 and Spec 44 sections 9
and 10. Statements only.

A statement names the input and the answer, never a helper of the model: a mistake there would change the promise
together with the model, and nothing would notice. -/
namespace Profile

/-- All that is known to be filled: the total, or the fills when they are more. -/
def Filled (o : Order) : Int := max o.filled (o.fills.map (·.2)).sum

/-- What an order takes of the order for good: what is filled, and until it is settled the whole of it. -/
def Whole (o : Order) : Int := if o.settled then Filled o else max (Filled o) o.qty

/-- What an order takes of a limit that began at `s`: the fills from then on, those without a time, and all that may still
be filled. -/
def Taken (s : Int) (o : Order) : Int :=
  ((o.fills.filter (fun f => decide (s ≤ f.1))).map (·.2)).sum + (Filled o - (o.fills.map (·.2)).sum) + (Whole o - Filled o)

/-- EXP-R4 for an order of `x`. -/
def FitsOrder (c : Case) (x : Int) : Prop := (c.orders.map Whole).sum + x ≤ c.qty

/-- EXP-R5 by share, for the interval that began at `s`. -/
def FitsShare (c : Case) (s x : Int) : Prop := ((c.orders.map (Taken s)).sum + x) * c.scale ≤ c.share * c.qty

/-- EXP-R5 by value: every order that counts has a known price, and all together are worth no more than the cap. -/
def FitsValue (c : Case) (s x : Int) : Prop :=
  ∀ cap, c.value = some cap → (∀ o ∈ c.orders, Taken s o ≠ 0 → o.price ≠ none) ∧
    (c.orders.map (fun o => Taken s o * o.price.getD 0)).sum + x * c.price ≤ cap

/-- EXP-R6: the share of the volume of the closed bars that lie whole in the last `over`. -/
def FitsVolume (c : Case) (x : Int) : Prop :=
  ∀ v, c.volume = some v → ((c.orders.map (Taken (c.now - v.over))).sum + x) * c.scale ≤
    v.share * ((v.bars.filter (fun b => decide (c.now - v.over ≤ b.1 - 60 ∧ b.1 ≤ c.now))).map (·.2)).sum

/-- An order of `x` that the venue takes and that keeps every rule. -/
def MayGoOut (c : Case) (s x : Int) : Prop :=
  0 < x ∧ (∃ n : Int, x = n * c.step) ∧ c.least ≤ x ∧ (∀ m, c.most = some m → x ≤ m) ∧
  FitsOrder c x ∧ FitsShare c s x ∧ FitsValue c s x ∧ FitsVolume c x

/-- `s` is the start of the interval of now: whole paces after the start of the run, and less than a pace ago. -/
def Interval (c : Case) (s : Int) : Prop := (∃ k : Int, s = c.start + k * c.pace) ∧ s ≤ c.now ∧ c.now < s + c.pace

/-- A case as the code can meet it. -/
def Sound (c : Case) : Prop := 0 < c.pace ∧ 0 < c.step ∧ 0 < c.price ∧ 0 < c.scale

/-- EXP-R4: filled, open, unknown and the new order are never more than the order; and the answer is the largest one: an
order that the venue takes and that keeps every rule is never above it. -/
def EXP_R4 : Rule (Case × Int) where
  applies a := Sound a.1 ∧ Interval a.1 a.2
  holds a := (0 < (largest a.1).1 → FitsOrder a.1 (largest a.1).1) ∧ ∀ x, MayGoOut a.1 a.2 x → x ≤ (largest a.1).1

/-- EXP-R5: with the new order all orders of the interval are at most the largest slice, by share and by value; and the
order is a whole number of steps that the venue takes. -/
def EXP_R5 : Rule (Case × Int) where
  applies a := Sound a.1 ∧ Interval a.1 a.2
  holds a := 0 < (largest a.1).1 → FitsShare a.1 a.2 (largest a.1).1 ∧ FitsValue a.1 a.2 (largest a.1).1 ∧
    (∃ n : Int, (largest a.1).1 = n * a.1.step) ∧ a.1.least ≤ (largest a.1).1

/-- EXP-R6: with the new order the run has at most the share of the volume of the closed bars. -/
def EXP_R6 : Rule Case where
  applies c := Sound c
  holds c := 0 < (largest c).1 → FitsVolume c (largest c).1

/-- EXP-R8: at a later moment of the same run no less is due; what is due is whole steps, never above an even part of
the order and less than a step below it; and at the last slice it is the whole order. -/
def EXP_R8 : Rule (Run × Int × Int) where
  applies a := 0 < a.1.pace ∧ 0 < a.1.slices ∧ 0 < a.1.step ∧ 0 ≤ a.1.qty ∧ (∀ p ∈ a.1.pieces, p.1 ≤ p.2) ∧ a.2.1 ≤ a.2.2
  holds a :=
    let r := a.1
    due r a.2.1 ≤ due r a.2.2 ∧ due r a.2.2 ≤ r.qty ∧
    (∀ k, k < r.slices → sliceAt r a.2.1 = k → (∃ n : Int, due r a.2.1 = n * r.step) ∧
      due r a.2.1 * r.slices ≤ r.qty * k ∧ r.qty * k < (due r a.2.1 + r.step) * r.slices) ∧
    (sliceAt r a.2.1 = r.slices → due r a.2.1 = r.qty)

end Profile
