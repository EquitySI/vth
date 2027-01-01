/-! The model of the hard rules and of the due amounts of an execution profile, line by line as in
`vector_trading/services/execution/rules.py` and `trading_clock.py`.

A quantity, a price and a time are whole numbers of the smallest unit of one case; a share is a whole number of the
`scale` of its case, and a value of quantity units times price units. The hours are `always` here, so trading time is
clock time: the sessions and the pauses are held by the property tests of `EXP-R7`. -/
namespace Profile

/-- One order as `rules.py:WorkOrder` has it: its fills are pairs of a time and a quantity, and `filled` is all that is
known to be filled. An order that is not settled is open or has no known result; both count the same. -/
structure Order where
  qty : Int
  filled : Int
  fills : List (Int × Int)
  settled : Bool
  price : Option Int

/-- `WorkOrder.done`. -/
def done (o : Order) : Int := max o.filled (o.fills.map (·.2)).sum

/-- `WorkOrder.rest`. -/
def rest (o : Order) : Int := if o.settled then 0 else max 0 (o.qty - done o)

/-- `WorkOrder.counts_since`. -/
def countsSince (since : Int) (o : Order) : Int :=
  done o - ((o.fills.filter (fun f => decide (f.1 < since))).map (·.2)).sum + rest o

/-- A rule on the volume: its share, its time, and the bars as pairs of an end and a volume. -/
structure Volume where
  share : Int
  over : Int
  bars : List (Int × Int)

/-- One question: what may go out at `now`. `price` is the trusted price of the new order, `least` the smallest order of
the venue and `most` its largest one. -/
structure Case where
  now : Int
  start : Int
  pace : Int
  qty : Int
  step : Int
  price : Int
  scale : Int
  share : Int
  value : Option Int
  volume : Option Volume
  least : Int
  most : Option Int
  orders : List Order

inductive Why where
  | order
  | slice
  | volume
  | venue
  deriving DecidableEq

/-- `Schedule.interval`: the start of the interval of now. -/
def since (c : Case) : Int := c.start + (c.now - c.start) / c.pace * c.pace

/-- `rules.py:_order_room`, in whole steps. -/
def orderRoom (c : Case) : Int := (c.qty - (c.orders.map (fun o => done o + rest o)).sum) / c.step

/-- `rules.py:_slice_room`. -/
def sliceRoom (c : Case) : Int :=
  (c.share * c.qty - (c.orders.map (countsSince (since c))).sum * c.scale) / (c.scale * c.step)

/-- `rules.py:_value_room`, with `live_cut.py:cut_qty`. -/
def valueRoom (c : Case) (cap : Int) : Int :=
  if c.orders.any (fun o => decide (countsSince (since c) o ≠ 0) && o.price.isNone) then 0
  else
    let left := cap - (c.orders.map (fun o => countsSince (since c) o * o.price.getD 0)).sum
    if left ≤ 0 then 0 else left / (c.price * c.step)

/-- `rules.py:_volume`: the volume of the closed bars of a minute that lie whole in the time. -/
def volumeOf (c : Case) (v : Volume) : Int :=
  ((v.bars.filter (fun b => decide (c.now - v.over ≤ b.1 - 60 ∧ b.1 ≤ c.now))).map (·.2)).sum

/-- `rules.py:_volume_room`. -/
def volumeRoom (c : Case) (v : Volume) : Int :=
  (v.share * volumeOf c v - (c.orders.map (countsSince (c.now - v.over))).sum * c.scale) / (c.scale * c.step)

/-- The rooms of the rules that the profile sets, in their order. -/
def moreRooms (c : Case) : List (Int × Why) :=
  [(sliceRoom c, .slice)] ++ (c.value.map (fun cap => (valueRoom c cap, Why.slice))).toList ++
  (c.volume.map (fun v => (volumeRoom c v, Why.volume))).toList ++ (c.most.map (fun m => (m / c.step, Why.venue))).toList

/-- Python's `min` with a key: the first of the smallest. -/
def smallest : Int × Why → List (Int × Why) → Int × Why
  | m, [] => m
  | m, r :: rs => smallest (if r.1 < m.1 then r else m) rs

/-- `rules.py:largest`, with open hours and a quote that may be used. -/
def largest (c : Case) : Int × Why :=
  let m := smallest (orderRoom c, .order) (moreRooms c)
  let q := m.1 * c.step
  (if q ≤ 0 ∨ q < c.least then 0 else q, m.2)

/-- One run for the due amounts: its open pieces, its pace, its slices, the order and the step. -/
structure Run where
  pieces : List (Int × Int)
  pace : Int
  slices : Int
  qty : Int
  step : Int

/-- `Schedule.elapsed`. -/
def elapsed (r : Run) (at_ : Int) : Int :=
  ((r.pieces.filter (fun p => decide (p.1 < at_))).map (fun p => min p.2 at_ - p.1)).sum

/-- `Schedule.slice_at`. -/
def sliceAt (r : Run) (at_ : Int) : Int := min r.slices (elapsed r at_ / r.pace + 1)

/-- `trading_clock.py:due_qty`. -/
def dueAt (qty step slices k : Int) : Int := if k ≥ slices then qty else qty * k / (step * slices) * step

/-- What is due at a moment. -/
def due (r : Run) (at_ : Int) : Int := dueAt r.qty r.step r.slices (sliceAt r at_)

end Profile
