/-! The model of the limits of a live account, line by line as in the Python code each definition names.

A quantity and a price are whole numbers of the smallest unit of one case, and an order value and a cap are whole numbers
of quantity units times price units. A time is a whole number of milliseconds since the start of a UTC day. -/
namespace Caps

inductive Side where
  | buy
  | sell
  deriving DecidableEq

inductive OrderType where
  | market
  | limit
  deriving DecidableEq

/-- What `Connector.quote` answers: `named` says that it is for the order's symbol. -/
structure Touch where
  named : Bool
  bid : Int
  ask : Int
  at_ : Int

/-- One line of the send journal: its time and its recorded value. -/
structure Send where
  at_ : Int
  value : Option Int

/-- One real submit of an account: the order, the touch, the clock, the caps and what was sent before. -/
structure Case where
  side : Side
  type : OrderType
  qty : Int
  limit : Option Int
  reference : Option Int
  touch : Option Touch
  now : Int
  maxOrder : Int
  maxCount : Option Int
  maxDay : Option Int
  sends : List Send
  /-- The id is one the journal holds already. -/
  again : Bool
  /-- The account is `LIVE`, and the connector says that it has no market data for the symbol. -/
  live : Bool
  gap : Bool

/-- Why an order is refused: the field its error names, and for `valuation` the reason. -/
inductive Why where
  | missing
  | symbol
  | inverted
  | stale
  | noMarketData
  | inexact
  | constraints
  | orderValue
  | ordersPerDay
  | noValue
  | notionalPerDay
  deriving DecidableEq

/-- `sent v` is a new id handed to the venue at the value `v`; `held` is a repeat, which is answered and never sent. -/
inductive Answer where
  | sent (value : Int)
  | held
  | refused (why : Why)
  deriving DecidableEq

/-! ## The trusted price: `valuation.py` -/

/-- `valuation.py:QUOTE_MAX_AGE`. -/
def maxAge : Int := 5000

/-- `valuation.py:EXACT`: a result of more than sixty digits would round, and is an error. -/
def fits (n : Int) : Bool := decide (n.natAbs < 10 ^ 60)

/-- `valuation.py:needs_touch`. -/
def needsTouch (c : Case) : Bool := decide (c.type = .market) || decide (c.side = .sell)

/-- `service.py:_submit_locked`: the connector is asked for a gap on `SANDBOX` only. -/
def noData (c : Case) : Bool := !c.live && c.gap

/-- `service.py:_submit_locked`: whether the touch is read. -/
def asks (c : Case) : Bool := needsTouch c && !noData c

/-- `valuation.py:touch_problem`. -/
def touchProblem (touch : Option Touch) (now : Int) : Option Why :=
  match touch with
  | none => some .missing
  | some t =>
    if t.named = false then some .symbol
    else if t.bid ≤ 0 ∨ t.ask ≤ 0 ∨ t.bid ≥ t.ask then some .inverted
    else if (now - t.at_).natAbs > maxAge then some .stale
    else none

/-- `valuation.py:trusted_price`: what may value the order, in the order of the code. -/
def candidates (c : Case) (touch : Option Touch) : List Int :=
  match c.type with
  | .limit => c.limit.toList ++ (if c.side = .sell then (touch.map (·.bid)).toList else [])
  | .market => (touch.map (fun t => if c.side = .buy then t.ask else t.bid)).toList ++ c.reference.toList

/-- `valuation.py:trusted_price`, the loop: the highest candidate. -/
def highest : Option Int → List Int → Option Int
  | best, [] => best
  | none, p :: rest => highest (some p) rest
  | some b, p :: rest => highest (some (if p > b then p else b)) rest

def trustedPrice (c : Case) (touch : Option Touch) : Option Int := highest none (candidates c touch)

/-! ## The guard: `service.py` -/

def dayLength : Int := 86400000

/-- `service.py:_sends_today`: every line of the UTC day of the clock. -/
def sendsToday (c : Case) : List Send := c.sends.filter fun s => decide (s.at_ / dayLength = c.now / dayLength)

/-- `valuation.py:exact_sum`: each partial sum must be exact. -/
def exactSum : Int → List Int → Option Int
  | total, [] => some total
  | total, v :: rest => if fits (total + v) then exactSum (total + v) rest else none

/-- `service.py:_check_caps`, the notional of the day. The difference is in the message, so it must be exact too. -/
def checkDay (c : Case) (value sentValue : Int) : Option Why :=
  match c.maxDay with
  | none => none
  | some cap =>
    if (sendsToday c).any (·.value.isNone) then some .noValue
    else
      let total := sentValue + (if c.again then 0 else value)
      if ¬ fits total ∨ ¬ fits (total - cap) then some .inexact
      else if total ≤ cap then none
      else some .notionalPerDay

/-- `service.py:_check_caps`: the first cap that refuses. -/
def checkCaps (c : Case) (value : Int) : Option Why :=
  if ¬ fits (value - c.maxOrder) then some .inexact
  else if ¬ value ≤ c.maxOrder then some .orderValue
  else match exactSum 0 ((sendsToday c).filterMap (·.value)) with
    | none => some .inexact
    | some sentValue =>
      let count : Int := (sendsToday c).length + (if c.again then 0 else 1)
      match c.maxCount with
      | none => checkDay c value sentValue
      | some most => if count ≤ most then checkDay c value sentValue else some .ordersPerDay

/-- `service.py:_submit_locked` from the touch to `_reserve`, for an account whose caps have the currency of the order. -/
def submit (c : Case) : Answer :=
  if c.type = .limit ∧ c.limit = none then .refused .constraints
  else if noData c = true ∧ c.type = .market then .refused .noMarketData
  else
    let touch := if asks c then c.touch else none
    match (if asks c then touchProblem c.touch c.now else none) with
    | some why => .refused why
    | none => match trustedPrice c touch with
      | none => .refused .missing
      | some price =>
        if ¬ fits (c.qty * price) then .refused .inexact
        else if c.qty ≤ 0 ∨ c.limit.any (· ≤ 0) ∨ (c.type = .market ∧ c.limit.isSome) then .refused .constraints
        else match checkCaps c (c.qty * price) with
          | some why => .refused why
          | none => if c.again then .held else .sent (c.qty * price)

/-! ## An order of a live run: `caller_limits.py`, `live_cut.py` and `live_orders.py` -/

/-- One order that a run hands over with its own cap. `next` is the touch at the second try. The quantity of the order is a
whole number of `step`: the instrument refuses any other, with or without a cap. -/
structure RunCase where
  order : Case
  own : Int
  step : Int
  next : Option Touch

/-- How one try with the cap of the run ends. `over price`: nothing but that cap refused the order. -/
inductive Tried where
  | over (price : Int)
  | ended (answer : Answer)
  deriving DecidableEq

/-- `sent q v`: the quantity `q` was handed to the venue at the value `v`. `rejected`: the cap of the run, or no whole step
that fits, is a row of the report and the other orders go on. `refused`: any other guard, which stops the run. -/
inductive RunAnswer where
  | sent (qty value : Int)
  | held
  | rejected
  | refused (why : Why)
  deriving DecidableEq

/-- `service.py:_submit_locked` with `limits`. `caller_limits.py:smaller_cap` picks the cap, the one of the run when both
are equal. A refusal by it waits in `_Attempt.over` until every other guard has looked at the order. -/
def tryOnce (c : Case) (own : Int) : Tried :=
  if own ≤ c.maxOrder then
    match submit { c with maxOrder := own } with
    | .refused .orderValue => match trustedPrice c (if asks c then c.touch else none) with
      | none => .ended (.refused .missing)
      | some price => match submit { c with maxOrder := c.qty * price } with
        | .refused why => .ended (.refused why)
        | _ => .over price
    | other => .ended other
  else .ended (submit c)

/-- `live_cut.py:cut_qty`. The result has no more digits than the value of the whole order, so it is exact. -/
def cut (own price step : Int) : Int := own / (price * step) * step

/-- What a try without another one becomes in the report. -/
def ends (qty : Int) : Tried → RunAnswer
  | .over _ => .rejected
  | .ended (.sent value) => .sent qty value
  | .ended .held => .held
  | .ended (.refused why) => .refused why

/-- `live_orders.py:hand_over`. A cut quantity of 0 is below the smallest order of every instrument. -/
def handOver (r : RunCase) : RunAnswer :=
  match r.order.type, tryOnce r.order r.own with
  | .market, .over price =>
    if cut r.own price r.step ≤ 0 then .rejected
    else ends (cut r.own price r.step) (tryOnce { r.order with qty := cut r.own price r.step, touch := r.next } r.own)
  | _, first => ends r.order.qty first

/-! ## An order of a run by an execution profile: `caller_limits.py` -/

/-- One order that a caller hands over with its own cap and its own age of a touch, either of them or none. An execution
profile reaches the service as these two values and in no other way. -/
structure TightCase where
  order : Case
  own : Option Int
  age : Option Int

/-- `caller_limits.py:quote_age`, for a touch that the service itself would take. -/
def tooOld (t : TightCase) : Bool :=
  match t.age, t.order.touch with
  | some age, some touch => decide ((t.order.now - touch.at_).natAbs > min age maxAge)
  | _, _ => false

/-- `caller_limits.py:smaller_cap`: without a cap of the caller it is the one of the account. -/
def capped (c : Case) : Option Int → Tried
  | none => .ended (submit c)
  | some own => tryOnce c own

/-- `service.py:_submit_locked` with both limits. A touch that is too old for the caller is refused where one that is too old
for the service is. -/
def submitWith (t : TightCase) : Tried :=
  if ¬(t.order.type = .limit ∧ t.order.limit = none) ∧ asks t.order = true ∧
      touchProblem t.order.touch t.order.now = none ∧ tooOld t = true then .ended (.refused .stale)
  else capped t.order t.own

end Caps
