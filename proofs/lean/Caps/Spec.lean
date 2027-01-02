import Logic.Rule
import Caps.Model
/-! What the limits of a live account promise: Spec 43 section 3.12, and Spec 33 decision D8 and section 5.6. Statements only.

A statement names the input and the answer, never a helper of the model: a mistake there would change the promise together
with the model, and nothing would notice. The definitions below are the words of the rules, written on their own. -/
namespace Caps

/-! ## Words of the rules -/

/-- Two times on one UTC day. -/
def SameDay (a b : Int) : Prop := ∃ day : Int, day * 86400000 ≤ a ∧ a < (day + 1) * 86400000 ∧
  day * 86400000 ≤ b ∧ b < (day + 1) * 86400000

/-- `n` sends of the list fall on the UTC day of `now`, whatever became of them. -/
inductive Counted (now : Int) : List Send → Nat → Prop where
  | nil : Counted now [] 0
  | today {s rest n} : SameDay s.at_ now → Counted now rest n → Counted now (s :: rest) (n + 1)
  | other {s rest n} : ¬SameDay s.at_ now → Counted now rest n → Counted now (s :: rest) n

/-- The sends of the UTC day of `now` all have a value, and the values add up to `total`. -/
inductive Worth (now : Int) : List Send → Int → Prop where
  | nil : Worth now [] 0
  | today {s rest v total} : SameDay s.at_ now → s.value = some v → Worth now rest total →
      Worth now (s :: rest) (v + total)
  | other {s rest total} : ¬SameDay s.at_ now → Worth now rest total → Worth now (s :: rest) total

/-- `p` is the larger one of `a` and, where there is one, `b`. -/
def Larger (p a : Int) (b : Option Int) : Prop :=
  a ≤ p ∧ (∀ x : Int, b = some x → x ≤ p) ∧ (p = a ∨ b = some p)

/-- The one exception of Spec 33 section 5.8: a `SANDBOX` account whose venue has no market data. -/
def NoData (c : Case) : Prop := c.live = false ∧ c.gap = true

/-- The trusted price of an order: BUY LIMIT its limit, SELL LIMIT max(limit, bid), BUY MARKET max(ask, reference), SELL
MARKET max(bid, reference). Without market data a LIMIT order of either side has its limit, and a MARKET order no price. -/
def Trusted (c : Case) (p : Int) : Prop :=
  (c.type = .limit ∧ (c.side = .buy ∨ NoData c) ∧ c.limit = some p) ∨
  (¬NoData c ∧ c.type = .limit ∧ c.side = .sell ∧ ∃ l t, c.limit = some l ∧ c.touch = some t ∧ Larger p l (some t.bid)) ∨
  (¬NoData c ∧ c.type = .market ∧ c.side = .buy ∧ ∃ t, c.touch = some t ∧ Larger p t.ask c.reference) ∨
  (¬NoData c ∧ c.type = .market ∧ c.side = .sell ∧ ∃ t, c.touch = some t ∧ Larger p t.bid c.reference)

/-- A usable touch: of the same symbol, positive with bid < ask, and at most 5 s from the clock either way. -/
def Usable (c : Case) : Prop :=
  ∃ t, c.touch = some t ∧ t.named = true ∧ 0 < t.bid ∧ 0 < t.ask ∧ t.bid < t.ask ∧
    c.now - t.at_ ≤ 5000 ∧ t.at_ - c.now ≤ 5000

/-- What `models.py:OrderRequest` and `order_value` let exist: a value the journal holds is never negative. -/
def Sound (c : Case) : Prop := ∀ s ∈ c.sends, ∀ v : Int, s.value = some v → 0 ≤ v

/-- An order at the trusted price `p` that is inside every limit, in at most sixty digits: `n` sends of the day, worth
`total`. -/
def Inside (c : Case) (p total : Int) (n : Nat) : Prop :=
  Trusted c p ∧ (¬(c.type = .limit ∧ (c.side = .buy ∨ NoData c)) → Usable c) ∧ c.again = false ∧
  Sound c ∧ 0 < c.qty ∧ (c.type = .limit → ∃ l, c.limit = some l ∧ 0 < l) ∧ (c.type = .market → c.limit = none) ∧
  c.qty * p ≤ c.maxOrder ∧ c.maxOrder < 10 ^ 60 ∧
  Counted c.now c.sends n ∧ (∀ most, c.maxCount = some most → (n : Int) + 1 ≤ most) ∧
  Worth c.now c.sends total ∧ total + c.qty * p < 10 ^ 60 ∧
  (∀ cap, c.maxDay = some cap → total + c.qty * p ≤ cap ∧ cap < 10 ^ 60)

/-! ## The rules -/

/-- CAP-R1: a new id is sent only when the sends of the day + 1 are within the cap, and the cap refuses nothing else; a
repeat counts 0 more. -/
def CAP_R1 : Rule Case where
  applies c := ∃ most, c.maxCount = some most
  holds c := ∀ (most : Int) (n : Nat), c.maxCount = some most → Counted c.now c.sends n →
    ((∃ v, submit c = .sent v) → (n : Int) + 1 ≤ most) ∧
    (submit c = .refused .ordersPerDay → most < n + (if c.again then 0 else 1))

/-- CAP-R2: an order is sent only when every send of the day has a value and the values of the day with its own are within
the cap, exactly: in at most sixty digits. The cap refuses nothing else. -/
def CAP_R2 : Rule Case where
  applies c := Sound c ∧ ∃ cap, c.maxDay = some cap
  holds c := ∀ cap : Int, c.maxDay = some cap →
    (∀ v, submit c = .sent v → ∃ total, Worth c.now c.sends total ∧ total + v ≤ cap ∧ total + v < 10 ^ 60) ∧
    (submit c = .refused .noValue → ¬∃ total, Worth c.now c.sends total) ∧
    (submit c = .refused .notionalPerDay → ∃ total p, Worth c.now c.sends total ∧ Trusted c p ∧
      cap < total + (if c.again then 0 else c.qty * p))

/-- CAP-R3: an order is sent at its quantity times the trusted price, and only when that is within `max_order_value`. The cap
refuses nothing else, and what the limits must do too: an order inside each of them is sent. -/
def CAP_R3 : Rule Case where
  applies _ := True
  holds c :=
    (∀ v, submit c = .sent v → v ≤ c.maxOrder ∧ ∃ p, Trusted c p ∧ v = c.qty * p) ∧
    (submit c = .refused .orderValue → ∃ p, Trusted c p ∧ c.maxOrder < c.qty * p) ∧
    (∀ p total n, Inside c p total n → submit c = .sent (c.qty * p))

/-- VAL-R1: every order but a BUY LIMIT is refused on its touch exactly when it has no usable one, on `LIVE` whatever the
connector says. Only a `SANDBOX` account without market data needs none, and there a MARKET order is refused. A LIMIT order
without its price never gets that far. -/
def VAL_R1 : Rule Case where
  applies c := ¬(c.type = .limit ∧ c.side = .buy) ∧ (c.type = .limit → c.limit ≠ none)
  holds c :=
    (¬NoData c ∧ ¬Usable c ↔ submit c = .refused .missing ∨ submit c = .refused .symbol ∨
      submit c = .refused .inverted ∨ submit c = .refused .stale) ∧
    (NoData c ∧ c.type = .market ↔ submit c = .refused .noMarketData)

/-- The order as it is at the second try: the quantity `q`, and the touch of that moment. -/
def Later (r : RunCase) (q : Int) : Case := { r.order with qty := q, touch := r.next }

/-- `q` is the largest whole number of `step` that is worth at most `own` at the price `p`. -/
def Largest (own p step q : Int) : Prop := (∃ k, q = k * step) ∧ q * p ≤ own ∧ own < (q + step) * p

/-- CAP-R5: an order of a run is sent only when its quantity times the trusted price of that moment is within the cap of the
run and the cap of the account. Only a MARKET order changes its quantity. The smaller cap is the one that refuses, the one of
the run when both are equal, and it refuses nothing else: an order inside both is sent as it is. -/
def CAP_R5 : Rule RunCase where
  applies r := 0 < r.step
  holds r :=
    (∀ q v, handOver r = .sent q v → v ≤ r.own ∧ v ≤ r.order.maxOrder ∧
      ((q = r.order.qty ∧ ∃ p, Trusted r.order p ∧ v = q * p) ∨
       (r.order.type = .market ∧ q ≠ r.order.qty ∧ ∃ p, Trusted (Later r q) p ∧ v = q * p))) ∧
    (handOver r = .rejected → r.own ≤ r.order.maxOrder ∧ ∃ p, Trusted r.order p ∧ r.own < r.order.qty * p) ∧
    (handOver r = .refused .orderValue →
      r.order.maxOrder < r.own ∧ ∃ p, Trusted r.order p ∧ r.order.maxOrder < r.order.qty * p) ∧
    (∀ p total n, Inside r.order p total n → r.order.qty * p ≤ r.own →
      handOver r = .sent r.order.qty (r.order.qty * p))

/-- CAP-R6: a MARKET order above the cap of the run is sent with the largest whole number of steps that this cap allows at the
price it was refused at, or not at all. When nothing but the cap of the run refuses the order, and the smaller one is inside
every limit at the price of its own try, that one is sent. It is rejected only when no step fits, or when it is above the cap
at the price of the second try. -/
def CAP_R6 : Rule RunCase where
  applies r := r.order.type = .market ∧ 0 < r.own ∧ 0 < r.step ∧ r.own ≤ r.order.maxOrder ∧
    ∃ p, Trusted r.order p ∧ r.own < r.order.qty * p
  holds r := ∀ p, Trusted r.order p → r.own < r.order.qty * p →
    (∀ q v, handOver r = .sent q v → 0 < q ∧ q < r.order.qty ∧ Largest r.own p r.step q) ∧
    (∀ q p' total total' n n', 0 < q → Largest r.own p r.step q →
      Inside { r.order with maxOrder := r.order.qty * p } p total n → Inside (Later r q) p' total' n' →
      q * p' ≤ r.own → handOver r = .sent q (q * p')) ∧
    (handOver r = .rejected → r.own < r.step * p ∨
      ∃ q p', 0 < q ∧ Largest r.own p r.step q ∧ Trusted (Later r q) p' ∧ r.own < q * p')

/-- A usable touch that is not older than the age of the caller either, one way or the other. -/
def Fresh (t : TightCase) : Prop :=
  Usable t.order ∧ ∀ age touch, t.age = some age → t.order.touch = some touch →
    t.order.now - touch.at_ ≤ age ∧ touch.at_ - t.order.now ≤ age

/-- EXP-R12: an order that goes out with the limits of a profile is within the cap of the account and the cap of the profile,
on a touch that is fresh for both. It goes out at the same value without the profile, but for an account cap so large that its
difference to the value has more than sixty digits, so a profile loosens nothing. The two limits refuse nothing else, and
without them the answer is that of the account alone. -/
def EXP_R12 : Rule TightCase where
  applies _ := True
  holds t :=
    (∀ v, submitWith t = .ended (.sent v) →
      v ≤ t.order.maxOrder ∧ (∀ own, t.own = some own → v ≤ own) ∧
      (¬(t.order.type = .limit ∧ (t.order.side = .buy ∨ NoData t.order)) → Fresh t) ∧
      (submit t.order = .sent v ∨ submit t.order = .refused .inexact)) ∧
    (∀ p total n, Inside t.order p total n → (∀ own, t.own = some own → t.order.qty * p ≤ own) →
      (¬(t.order.type = .limit ∧ (t.order.side = .buy ∨ NoData t.order)) → Fresh t) →
      submitWith t = .ended (.sent (t.order.qty * p))) ∧
    (t.own = none → t.age = none → submitWith t = .ended (submit t.order))

end Caps
