import Logic.Rule
import Limit.Model
/-! What the price of a live session promises: Spec 43 section 3.17, and Spec 33 section 14.9. Statements only.

A statement names the input and the answer, never a helper of the model: a mistake there would change the promise together
with the model, and nothing would notice. -/
namespace Limit

/-- `p` is the close on the tick: for a BUY the lowest whole tick that is not below it, for a SELL the highest one that is
not above it. -/
def OnTheTick (c : Case) (p : Int) : Prop :=
  (∃ n : Int, p = n * c.tick) ∧
  (c.side = .buy → c.close ≤ p ∧ p < c.close + c.tick) ∧
  (c.side = .sell → p ≤ c.close ∧ c.close < p + c.tick)

/-- LIV-R21: an order is sent only at the close on the tick, in whole lots and with its value at that price within the
limit; and an order that is all of this is sent, at that price. -/
def LIV_R21 : Rule Case where
  applies c := 0 < c.close ∧ 0 < c.tick ∧ 0 < c.lot
  holds c :=
    (∀ p, atTheClose c = .sent p → OnTheTick c p ∧ 0 < p ∧ 0 < c.qty ∧ (∃ n : Int, c.qty = n * c.lot) ∧
      c.qty * p ≤ c.most) ∧
    (∀ p, OnTheTick c p → 0 < p → 0 < c.qty → (∃ n : Int, c.qty = n * c.lot) → c.qty * p ≤ c.most →
      atTheClose c = .sent p)

end Limit
