/-! The model of the price of a live session on a venue without MARKET orders, line by line as in
`vector_trading/services/live_orders.py`.

A quantity, a lot, a price and a tick are whole numbers of the smallest unit of one case, and a value and the limit
`--max-order-value` are whole numbers of quantity units times price units. -/
namespace Limit

inductive Side where
  | buy
  | sell
  deriving DecidableEq

/-- One intent of a bar: its side and quantity, the close of the bar, the tick and the lot of the instrument, and the
largest value of one order. -/
structure Case where
  side : Side
  qty : Int
  close : Int
  tick : Int
  lot : Int
  most : Int

/-- The first problem that the code names. -/
inductive Why where
  | qty
  | limitPrice
  | maxOrderValue
  deriving DecidableEq

/-- `sent p` is a LIMIT order at the price `p`. -/
inductive Answer where
  | sent (price : Int)
  | rejected (why : Why)
  deriving DecidableEq

/-- `live_orders.py:limit_price`. Python's `//` on a `Decimal` cuts toward zero. -/
def limitPrice (side : Side) (close tick : Int) : Int :=
  let whole := close.tdiv tick
  if side = .buy ∧ whole * tick < close then (whole + 1) * tick else whole * tick

/-- `live_orders.py:at_the_close`: the rules of `models.py:Constraints.ok` in their order, for an instrument with a lot and
a tick only, then the limit of the session. -/
def atTheClose (c : Case) : Answer :=
  let price := limitPrice c.side c.close c.tick
  if c.qty ≤ 0 ∨ c.qty.tmod c.lot ≠ 0 then .rejected .qty
  else if price ≤ 0 then .rejected .limitPrice
  else if c.qty * price > c.most then .rejected .maxOrderValue
  else .sent price

end Limit
